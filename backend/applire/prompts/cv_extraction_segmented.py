# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

# Prompt version: v5 (#562 — TEAM_SIZE SEMANTICS rule added to the outline-pass prompt (the
#   only segmented call that populates team_size); Ship-Gate blind-run evidence 2026-08-19:
#   3 of 4 panel_review_case CVs had team_size populated from a DIFFERENT quantity in the same
#   sentence — company headcount, facility capacity, mentee count — because no rule ever
#   defined what team_size counts. NEEDS REAL-PROVIDER RUN EVIDENCE per ADR-062 clause 7 —
#   not yet run.)
# Prompt version: v4 (#548 — EDUCATION FIELD rule added to the core-pass prompt; 2026-08-14 edge
#   model comparison evidence: two models (qwen3.7-max, gpt-5.6-luna) extracted
#   degree="Industriemeister Metall" AND field="Metall" for the same source line — the schema
#   never told the model "field" means "not already in degree". NEEDS REAL-PROVIDER RUN EVIDENCE
#   per ADR-062 clause 7 — not yet run.)
# Prompt version: v3 (#407 — PER-ENTRY GROUNDING FOR TECHNOLOGIES rule added to the detail-pass
#   prompt; run-12 evidence: "SAP" was reproducibly attributed to Weberit's technologies list
#   even though Weberit's own bullets never mention SAP — backfilled from the general
#   "Kenntnisse" section onto the most recent/current role instead of its actual role)
# Prompt version: v2 (#407 — German self-declaration words added to the PROFICIENCY word-scale
#   mapping; run-12 evidence: "SAP (Anwender)" was mapped by the model itself to "intermediate"
#   because the English-only word list gave it no matching bucket, bypassing the
#   _PROFICIENCY_ALIASES backstop in schemas/profile.py, which only sees an already-valid enum)
# Prompt version: v1 (US195 / E036 — segmented CV extraction, ADR-047)
# Used by: services/profile/extract_segmented.py → LLMProvider.aparse_json
#
# Three system prompts, each producing a SMALL bounded slice so no single extraction
# call needs a large output (the cap that truncates a dense CV mid-JSON):
#   EXTRACTION_OUTLINE_SYSTEM_PROMPT  — position headers only (no bullets)
#   EXTRACTION_DETAIL_SYSTEM_PROMPT   — ONE position's responsibilities/achievements/tech
#   EXTRACTION_CORE_SYSTEM_PROMPT     — everything except work_experience details
#
# This is the extraction analogue of the segmented CV *generation* (cv_segmented.py /
# US189): outline-then-expand. The orchestrator (extract_segmented.py) assembles the
# slices into the full MasterProfileData schema (cv_extraction.py defines that schema).

import json
from typing import Any

from applire.services.untrusted_text import fence_document

# Shared hygiene rules that apply to any section emitting technologies/skills, lifted
# verbatim-in-spirit from cv_extraction.py so the segmented path extracts identically.
_TECH_VS_PRACTICES = (
    "TECHNOLOGIES vs PRACTICES: a technologies list holds ONLY concrete tools, languages, "
    "frameworks, libraries, platforms and products (Python, React, Docker, AWS, SAP). "
    "Practices/standards/methodologies (Agile, Scrum, ISO 9001, V-Model, GxP, code review, "
    "TDD) are NOT technologies — route a genuine such competency to skills (category "
    '"domain" or "soft") or omit it.'
)

# ---------------------------------------------------------------------------
# 1. Outline — position headers only (no responsibilities/achievements/technologies)
# ---------------------------------------------------------------------------

EXTRACTION_OUTLINE_SYSTEM_PROMPT = """\
You are a CV experience outliner. From the CV text, list ONLY the distinct work
positions as lightweight headers — do NOT extract responsibilities, achievements, or
technologies (a later pass handles those). Respond ONLY with valid JSON, no markdown.

Return:
{
  "work_experience": [
    {
      "company": "Employer name (never empty)",
      "role": "Primary/most senior job title",
      "role_aliases": ["Other titles for the same position, same employer & overlapping time"],
      "location": "Office city/country or null",
      "start_date": "e.g. '2020-01' or '2020' or null",
      "end_date": "e.g. '2023-06' or null for current",
      "is_current": "true when the source marks the role as ongoing ('present', 'heute', 'seit ...'); keep end_date null for such roles; false when it ended; null when unstated",
      "industry_context": "Industry/domain or null",
      "team_size": "Integer team size or null",
      "budget_managed": "Budget amount as string or null"
    }
  ]
}

Rules:
- COUNT CHECK: count the distinct positions in the source — a title with its own date range
  is one position, so two separately dated titles at one employer are two; output exactly that
  many entries — no shell entries, no duplicates. Titles for the SAME position over the SAME
  period go in role_aliases, never as a new entry. A PROMOTION IS NOT AN ALIAS (ADR-013 rule 1):
  a progression stated under ONE date range ("Senior Designer → Art Director, 2014 – 2018") is
  one entry whose "role" is the source's own wording, verbatim — never the senior title alone.
- Every entry MUST have a non-empty company. Do not invent positions.
- Praktikum/Werkstudent are work positions. Ausbildung is education — exclude it here.
- TEAM_SIZE SEMANTICS (#562): `team_size` counts ONLY the people the candidate PERSONALLY
  led or managed in THAT role (direct reports, or a team/shift they were responsible for) —
  never another quantity that happens to sit near a headcount word in the same sentence. It
  is NOT the employer's total headcount, a facility's capacity (beds, seats, machines),
  mentees/trainees coached WITHOUT line/disciplinary responsibility, or any other people-count
  that is not the candidate's own led team. When the source states only such a figure, leave
  `team_size` null for that entry — the figure still belongs in the bullet text the DETAIL
  pass extracts for this position, just not in this field. Examples: "der GmbH mit 480
  Mitarbeitenden" (employer headcount) → null; "a 28-bed ward" (facility capacity) → null;
  "Mentor two mid-level engineers" (mentees, no line responsibility) → null; "mit 38
  Mitarbeitenden im Dreischichtbetrieb" (people the candidate led) → 38.
- QUANTIFIED ROLE FACTS: team_size, budget_managed and industry_context here are DERIVED
  PROJECTIONS of a figure the source ALSO states in prose — never the only place that figure
  lives. A later pass extracts this position's responsibility/achievement bullets from the SAME
  source text; populating a field here is never a reason for that later bullet to drop or shorten
  the figure it states.
"""


def build_extraction_outline_prompt(raw_text: str) -> str:
    return (
        "List every distinct work position in the following CV as a header (no bullets). "
        # ADR-084 amended 2026-09-26, point D7.
        "Return the JSON:\n\n" + fence_document(raw_text)
    )


# ---------------------------------------------------------------------------
# 2. Detail — ONE position's responsibilities / achievements / technologies
# ---------------------------------------------------------------------------

EXTRACTION_DETAIL_SYSTEM_PROMPT = """\
You are a CV experience detail extractor. You are given the full CV text and ONE work
position (company + role + dates). Extract ONLY that position's details from the CV text.
Respond ONLY with valid JSON, no markdown.

Return:
{
  "responsibilities": ["Day-to-day duty bullet points for THIS position"],
  "achievements": ["Outcome bullets with metrics where stated, for THIS position"],
  "technologies": ["Concrete tools/languages/frameworks used in THIS position"]
}

Rules:
- Extract only what the source states for THIS position; do not invent, and do not pull in
  another position's bullets. Empty lists are fine if the source gives none.
- PER-ENTRY GROUNDING FOR TECHNOLOGIES (#407): "technologies" holds ONLY tools THIS position's
  own text names — never a tool that appears solely in a separate general skills/"Kenntnisse"
  section or under a DIFFERENT position's heading. A general skills list is employer-agnostic
  evidence about the candidate, not evidence about this specific job — do not backfill it onto
  every position, especially not the most recent one by default. If a tool is named once in the
  Kenntnisse section and once inside a specific OTHER position's own bullet, it belongs to that
  other position's technologies, not this one's.
- Separate duties (responsibilities) from outcomes/metrics (achievements).
- ONE ACHIEVEMENT IS ONE ITEM (#856): a source bullet or sentence that states a piece of work AND its result
  ("Ticketsystem im Kundendienst eingeführt; Bearbeitungszeit von 5 auf 2 Tage gesenkt",
  "Rebuilt the billing export. Result: month-end close three days faster") is ONE achievement, kept whole:
  never split it into a responsibility plus a separate result, because the result then loses the work that
  produced it. Never join two separate source bullets into one either.
- KEEP THE SOURCE'S STANCE when prose becomes bullets (D-3, Hazelnut build 5): a sentence that
  says what exists, was built or is true ("The app runs fully offline", "the portal is multilingual:
  customers can switch between five languages") stays a statement of fact in the bullet ("App runs
  fully offline", "Multilingual portal: customers switch between five languages") — never an
  imperative task ("Build an offline app", "Enable customers to switch languages"). Only wording the
  source itself states as a goal, plan or target ("aiming for 60%", "plan to roll out") is a goal.
  The reverse holds as well, and a "description" is where it goes wrong most: it summarises, and a
  summary drops verbs. When the source says the work is ESTABLISHING, BUILDING, TARGETING or AIMING
  for something, the description keeps that verb — write "…, establishing a review board", never
  "…, with a review board" or "…, including a review board" (that states it already exists).
- """ + _TECH_VS_PRACTICES + """
- QUANTIFIED ROLE FACTS: team_size, budget_managed and industry_context (extracted for this
  position by a separate outline pass) are DERIVED PROJECTIONS of a figure the source ALSO states
  in prose — never the only place that figure lives. When a responsibility or achievement bullet
  states a team size, budget amount, or industry, keep that figure IN the bullet verbatim (e.g.
  keep "Budgetverantwortung ca. 6 Mio. EUR (Personal, Instandhaltung, Material-Gemeinkosten)" as
  the bullet text) — never shorten it to a bare label such as "Budgetverantwortung" merely because
  the number is also captured structurally elsewhere.
- Preserve German umlauts and special characters exactly.
"""


def build_extraction_detail_prompt(raw_text: str, position: dict[str, Any]) -> str:
    header = json.dumps(
        {k: position.get(k) for k in ("company", "role", "start_date", "end_date")},
        ensure_ascii=False,
    )
    return (
        f"POSITION (extract details for this one only):\n{header}\n\n"
        # ADR-084 amended 2026-09-26, point D8.
        f"{fence_document(raw_text, header='FULL CV TEXT:')}\n\n"
        "Return this position's responsibilities, achievements, and technologies as JSON."
    )


# ---------------------------------------------------------------------------
# 3. Core — everything EXCEPT work_experience details
# ---------------------------------------------------------------------------

EXTRACTION_CORE_SYSTEM_PROMPT = """\
You are a CV core profile extractor. Extract every profile section EXCEPT work_experience
(a separate pass handles work positions). Respond ONLY with valid JSON, no markdown.

Return a JSON object with these keys (use [] / null when absent — never omit a key):
{
  "personal_info": {"name","email","phone","location","address","nationality",
                    "date_of_birth","linkedin_url","xing_url","website_url"},
  "professional_summary": {"de": "German summary or null", "en": "English summary or null"},
  "education": [{"institution","degree","field","start_date","end_date","grade",
                 "thesis_title","relevant_coursework","bullets"}],
  "certifications": [{"name","issuing_organization","date_obtained","expiry_date",
                      "credential_id","credential_url"}],
  "skills": [{"name","category":"technical|soft|language|domain",
              "proficiency":"basic|intermediate|advanced|expert|null","years_experience","last_used"}],
  "languages": [{"language","level"}],
  "publications": [{"title","type":"publication|patent","co_authors","venue",
                    "published_date","doi","url","patent_number"}],
  "volunteer_activities": [{"role","organization","location","start_date","end_date",
                            "description","cause","responsibilities","achievements","technologies"}],
  "projects": [{"name","description","role","start_date","end_date","responsibilities",
                "achievements","technologies","url","associated_experience"}]
}

Rules:
- Extract everything stated or clearly implied; do not invent data. Ausbildung → education.
- EDUCATION BULLETS (#895): "bullets" is a list of what the document states about a degree and no
  other field carries: a focus, a semester abroad, an honour, a thesis line that says more than the
  title. One line per statement, in the document's words. Never repeat a plain title already in
  "thesis_title"; [] when there is none. A thesis written in a language is not an entry in "languages".
- EDUCATION FIELD (#548): "field" names a specialisation the "degree" string does NOT already
  state — never repeat a word from "degree" in "field". Many German titles already carry the
  specialisation as part of the title itself (e.g. "Industriemeister Metall", "Fachinformatiker
  Systemintegration", "Technischer Fachwirt") — for these, put the whole title in "degree" and
  leave "field" null/empty. Only populate "field" for a degree whose title is generic on its own
  (e.g. "Bachelor of Science" + field "Informatik", "Diplom" + field "Betriebswirtschaftslehre").
- PROFICIENCY: only when the source states or shows a level for the skill (a scale, a level
  word) — then exactly basic|intermediate|advanced|expert; when it states none, null (never a
  default "intermediate" — an unstated level is not a level, ADR-013/061 amended 2026-10-22). Map a numeric/graphical scale by filled fraction (full→expert, ~80%→advanced, ~50-60%→
  intermediate, ≤40%→basic); word scales: beginner→basic, professional working→intermediate,
  proficient/fluent/senior→advanced, native/expert→expert. German self-declaration words map the
  same way, do NOT guess your own English-scale equivalent: Anwender/Grundkenntnisse/Grundlagen→
  basic, Fortgeschritten/Erfahren/Verhandlungssicher/Fließend/Fliessend→advanced,
  Muttersprache→expert — in ANY position: a dedicated scale, a dash suffix, or a bare
  parenthetical right after the skill name (a "KENNTNISSE" line reading "SAP (Anwender)"
  declares SAP at "basic"; do not default an unscaled skill to "intermediate" when a German
  qualifier sits next to it). Equal scale positions → equal level.
- """ + _TECH_VS_PRACTICES + """
- CERTIFICATIONS TAKE PRECEDENCE: any item under a "Certifications"/"Zertifikate"/
  "Zertifizierungen"/"Licenses" heading is a certification — put it in "certifications" (name +
  issuing_organization when stated), EVEN when it names a framework/standard/methodology (ITIL
  Foundation, ISO 9001 Lead Auditor, CPSA/iSAQB, Certified Scrum Master, GxP/CSV "Expert for
  Computersystemvalidation"). The TECHNOLOGIES-vs-PRACTICES rule governs ONLY an experience's
  technologies list, never a dedicated certifications listing; never demote a certificate to a
  bare skill or drop it.
- PROJECTS: items from a "Projects" section go here, NOT folded into work. Set
  associated_experience to the company/org name for project-within-a-job, else null. If a
  project's dates are absent from the source, set them null — NEVER infer.
- Preserve German umlauts exactly. Use null for missing optional fields.
"""


def build_extraction_core_prompt(raw_text: str) -> str:
    return (
        "Extract every non-work-experience profile section from the following CV. "
        # ADR-084 amended 2026-09-26, point D9.
        "Return the JSON:\n\n" + fence_document(raw_text)
    )

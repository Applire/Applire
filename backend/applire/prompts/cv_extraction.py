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

# Prompt version: v8 (#856, 2026-11-27 — ONE ACHIEVEMENT IS ONE ITEM: a source line stating a
#   work and its result stays one achievement, never a responsibility plus a bare result;
#   ADR-046 amended 2026-11-27. Same rule in cv_extraction_segmented.py's detail prompt.)
# Prompt version: v7 (M5.1.3, 2026-09-11 — JD_AWARE_CV_EXTRACTION_PROMPT and build_jd_aware_prompt
#   deleted, not fixed. The constant was reachable from exactly one call site
#   (services/profile/__init__.py, gated on job_id plus a live JobAnalysis row) that no shipped
#   client ever exercised — the frontend's import-cv.ts never sends jobId from either production
#   call site, and the MCP import tools carry no job_id parameter at all — and the build-1 prompt
#   inventory found zero captured real-provider records for this prompt in either LLM log
#   directory: an unmeasured, unreachable branch, not a dormant feature awaiting evidence. What it
#   instructed is the reason it goes rather than gets measured: "Assign higher proficiency values
#   to skills that directly match the JD's required or preferred skills" and "Write
#   responsibilities and achievements using language that maps naturally to the JD requirements"
#   let a job posting shape a VAULT WRITE at ingest — against ADR-061 clause 5's ceiling logic, and
#   the reason ADR-084 point 21 fenced this block. `upload_cv`'s `job_id` parameter stays, kept for
#   REST API compatibility; it no longer changes what gets extracted.)
# Prompt version: v6 (#562 — TEAM_SIZE SEMANTICS rule added; Ship-Gate blind-run evidence
#   2026-08-19: 3 of 4 panel_review_case CVs had team_size populated from a DIFFERENT quantity
#   in the same sentence — company headcount ("480 Mitarbeitenden"), facility capacity
#   ("28-bed ward"), mentee count ("Mentor two mid-level engineers") — because no rule ever
#   defined what team_size counts. NEEDS REAL-PROVIDER RUN EVIDENCE per ADR-062 clause 7 —
#   not yet run.)
# Prompt version: v5 (#548 — EDUCATION FIELD rule added; 2026-08-14 edge model comparison
#   evidence: two models (qwen3.7-max, gpt-5.6-luna) extracted degree="Industriemeister Metall"
#   AND field="Metall" for the same source line — the schema never told the model "field" means
#   "not already in degree". NEEDS REAL-PROVIDER RUN EVIDENCE per ADR-062 clause 7 — not yet run.)
# Prompt version: v6 (M5.1.3, 2026-09-11 — rule 5 (CERTIFICATIONS TAKE PRECEDENCE) gains one
#   sentence: `issuing_organization` is written ONLY when the source line names the issuer, never
#   derived from the certificate's own name. Triage: Category B (applire-prompt-first) — the rule
#   required routing the item to `certifications` and said NOTHING about the issuer field, so an
#   invented issuer violated no stated instruction. Occurrence: `backend/logs/llm/2026-08-17.jsonl`
#   ts=2026-08-17T16:37:25.707338+00:00, the extraction REVIEWER's own finding —
#   "certifications[2] invents the issuing organization as 'Hersteller'; the source only states
#   'Herstellerschulung'". MEASURED before the change on a certification-heavy synthetic fixture
#   (`tests/files/extraction_parity/certification_heavy.txt`, n=5 per model, real provider): 0/5
#   invented issuers on gpt-5.6-luna AND 0/5 on ministral-8b-2512 — the shape did NOT reproduce, so
#   this sentence is a fail-safe against a fabricated vault write, not a measured repair, and the
#   after-arm can only show no regression. Stated here rather than implied. Mirrored word-for-word
#   into prompts/profile_extraction.py rule 5 (door parity, ADR-058/ADR-066).)
# Prompt version: v5 — see the v4 entry below; numbering corrected at v6.
# Prompt version: v4 (#407 — PER-ENTRY GROUNDING FOR TECHNOLOGIES rule added; run-12 evidence:
#   "SAP" was reproducibly attributed to Weberit's technologies list even though Weberit's own
#   bullets never mention SAP — the model was backfilling a general "Kenntnisse" skills-section
#   item onto the most recent/current role instead of the role SAP is actually stated under)
# Prompt version: v3 (#407 — German self-declaration words added to the PROFICIENCY SCALE
#   word-scale mapping; run-12 evidence: "SAP (Anwender)" was mapped by the model itself to
#   "intermediate" because the English-only word list gave it no matching bucket, so the
#   downstream _PROFICIENCY_ALIASES backstop in schemas/profile.py never saw the raw word)
# Prompt version: v2 (US175 proficiency-scale mapping + US176 technologies-vs-practices hygiene)
# Used by: services/profile/__init__.py → upload_cv() → LLMProvider.aparse_json
#          and reviewer.review_and_refine retry path
#
# Two constants (ADR 014; a third, JD_AWARE_CV_EXTRACTION_PROMPT, was retired M5.1.3 — see the
# version header above):
#   GENERIC_CV_EXTRACTION_PROMPT      — general-purpose profile extraction; used for every upload
#   CV_EXTRACTION_REFINEMENT_PROMPT   — refinement-mode prompt used on review-loop retries
#                                       (patch the previous draft, no raw source re-read)
#
# Both target the full MasterProfileData schema (iter 11).
# The model_validator on MasterProfileData handles backwards-compat with older field names.

from applire.services.untrusted_text import fence_document

_SCHEMA_DESCRIPTION = """\
{
  "personal_info": {
    "name": "Full name",
    "email": "Email address or null",
    "phone": "Phone number or null",
    "location": "City / region or null",
    "address": "Street address or null",
    "nationality": "Nationality or null",
    "date_of_birth": "ISO date YYYY-MM-DD or null",
    "linkedin_url": "LinkedIn profile URL or null",
    "xing_url": "XING profile URL or null",
    "website_url": "Personal website URL or null"
  },
  "professional_summary": {
    "de": "German-language professional summary or null",
    "en": "English-language professional summary or null"
  },
  "work_experience": [
    {
      "company": "Employer name",
      "role": "Primary job title",
      "role_aliases": ["Other titles for the SAME position over the SAME period — never an earlier, separately dated or promoted-from title"],
      "location": "Office city/country or null",
      "start_date": "e.g. '2020-01' or '2020' — partial dates accepted",
      "end_date": "e.g. '2023-06' or null for current position",
      "is_current": "true when the source marks the role as ongoing ('present', 'heute', 'seit ...'); keep end_date null for such roles; false when it ended; null when unstated",
      "responsibilities": ["Responsibility bullet points"],
      "achievements": ["Achievement bullet points with metrics where stated"],
      "technologies": ["Tools, languages, frameworks mentioned"],
      "industry_context": "Industry or domain context or null",
      "team_size": "Integer team size or null",
      "budget_managed": "Budget amount as string or null"
    }
  ],
  "education": [
    {
      "institution": "University or school name",
      "degree": "Degree type e.g. 'Bachelor of Science', 'Master', 'Ausbildung', 'Industriemeister Metall'",
      "field": "Field of study, ONLY if it names something 'degree' does not already say — null/empty otherwise",
      "start_date": "e.g. '2015' or null",
      "end_date": "e.g. '2018' or null",
      "grade": "Final grade or GPA as string or null",
      "thesis_title": "Thesis or dissertation title or null",
      "relevant_coursework": ["Relevant courses if listed"],
      "bullets": ["Every other line the document states about this degree, as written — see EDUCATION BULLETS rule"]
    }
  ],
  "certifications": [
    {
      "name": "Certification name",
      "issuing_organization": "Issuing body",
      "date_obtained": "ISO date YYYY-MM-DD or null",
      "expiry_date": "ISO date YYYY-MM-DD or null",
      "credential_id": "Credential ID or null",
      "credential_url": "Verification URL or null"
    }
  ],
  "skills": [
    {
      "name": "Skill name",
      "category": "technical | soft | language | domain",
      "proficiency": "basic | intermediate | advanced | expert | null",
      "years_experience": "Integer years or null",
      "last_used": "ISO date YYYY-MM-DD or null"
    }
  ],
  "languages": [
    {
      "language": "Language name e.g. 'German', 'English'",
      "level": "Proficiency e.g. 'Native', 'C1', 'B2', 'Fluent', 'Business fluent' or null if not stated"
    }
  ],
  "publications": [
    {
      "title": "Publication or patent title",
      "type": "publication | patent",
      "co_authors": ["Co-author names"],
      "venue": "Journal, conference, or patent office or null",
      "published_date": "ISO date YYYY-MM-DD or null",
      "doi": "DOI string or null",
      "url": "URL or null",
      "patent_number": "Patent number or null"
    }
  ],
  "volunteer_activities": [
    {
      "role": "Volunteer role title",
      "organization": "Organisation name",
      "location": "City/country or null",
      "start_date": "e.g. '2022-03' or null",
      "end_date": "e.g. '2022-09' or null",
      "description": "Activity description or null",
      "cause": "Cause area e.g. 'Education', 'Environment' or null",
      "responsibilities": ["Day-to-day duties in this volunteer role"],
      "achievements": ["Measurable outcomes or impacts achieved"],
      "technologies": ["Tools or platforms used in this volunteer role"]
    }
  ],
  "projects": [
    {
      "name": "Project name",
      "description": "Short project description or null",
      "role": "Role on the project e.g. 'Lead Developer', 'Contributor'",
      "start_date": "e.g. '2022-03' or null — NEVER infer dates absent from the source",
      "end_date": "e.g. '2022-09' or null — NEVER infer dates absent from the source",
      "responsibilities": ["What this person did on the project"],
      "achievements": ["Quantified outcomes e.g. 'Reduced load time by 30%'"],
      "technologies": ["Languages, frameworks, tools used"],
      "url": "Project URL, repo, or demo link or null",
      "associated_experience": "Name of the work or volunteer entry this project was done under, or null for standalone projects"
    }
  ]
}"""

_SYSTEM_BASE = """\
You are an expert CV analyst specialised in the DACH (Germany, Austria, Switzerland) job market.
Extract structured profile information from the provided CV text and return it as a single JSON object.
Respond ONLY with valid JSON — no markdown fences, no commentary, no explanations.

Rules:
- Extract everything stated or clearly implied; do not invent data.
- Separate responsibilities (day-to-day duties) from achievements (outcomes with metrics) into their respective lists.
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
- For technology stacks, extract individual tools/languages/frameworks into the technologies list.
- TECHNOLOGIES vs PRACTICES: a "technologies" list holds ONLY concrete tools, programming
  languages, frameworks, libraries, platforms and products (e.g. Python, React, Docker, AWS, SAP,
  PostgreSQL). Practices, standards, methodologies and processes are NOT technologies — do NOT put
  them in any technologies list (e.g. Agile, Scrum, Kanban, ISO 25010, ISO 9001, V-Model, GxP,
  audit-trail processes, code review, test-driven development). When such a named standard or
  methodology is a genuine competency, route it to skills with category "domain" (or "soft" for a
  pure way-of-working), or omit it. This applies to the technologies list in work_experience,
  projects AND volunteer_activities.
- PER-ENTRY GROUNDING FOR TECHNOLOGIES (#407): a work_experience/project/volunteer entry's
  "technologies" list holds ONLY tools that entry's OWN text (its responsibilities/achievements,
  or a bullet directly under its heading) actually names. Never copy a tool into an entry's
  technologies list just because it appears in a separate skills/"Kenntnisse" section, in a
  DIFFERENT entry's bullets, or in the professional summary — a global skills list is
  employer-agnostic evidence about the candidate, not evidence about any one specific role. A
  skill named only in a general skills section belongs in the top-level "skills" array; it does
  not get backfilled onto every job the candidate ever held. Concretely: if a CV lists "SAP" once
  under a general "Kenntnisse"/"Skills" heading and once inside a specific role's own bullet
  ("Mitarbeit bei der Einführung von SAP in der Fertigung" under Company A), "SAP" belongs in
  Company A's technologies — NOT in Company B's, even if Company B is the candidate's current or
  most recent role and even if SAP is the most prominent word in the skills section.
- CERTIFICATIONS TAKE PRECEDENCE: any item listed under a "Certifications", "Zertifikate",
  "Zertifizierungen", "Licenses" or "Qualifikationen" heading is a certification — populate the
  "certifications" section with it (at minimum its "name", plus "issuing_organization" when stated).
  This holds even when the item names a framework, standard or methodology (ITIL Foundation,
  ISO 9001 Lead Auditor, CPSA / iSAQB, Certified Scrum Master, GxP / CSV "Expert for
  Computersystemvalidation"): a named certificate is FACTUAL credential data and MUST land in
  "certifications", never be demoted to a skill or dropped. The TECHNOLOGIES-vs-PRACTICES routing
  above governs ONLY an experience's "technologies" list — it never applies to a dedicated
  certifications listing.
  You MAY additionally record the underlying competency as a "domain" skill,
  but the certification entry itself is mandatory.
  "issuing_organization" is written ONLY when the source line itself names the issuing body. Never
  derive one from the certificate's own name — a "Herstellerschulung" does not state an issuer
  called "Hersteller", and an "IHK-Zertifikat" states one only because the source wrote it. Leave
  the field null/absent when no issuer is stated; an invented issuer is fabricated credential data.
- PROFICIENCY SCALE: a skill "proficiency" is set only when the source states or shows a level
  for it — then exactly one of basic | intermediate | advanced | expert; when the source states
  none, null (never a default "intermediate" — ADR-013/061 amended 2026-10-22). Map a graphical or numeric competency scale deterministically by the filled
  fraction of its maximum, so equal scale positions always yield the same proficiency level:
    • full marks (5/5 dots, 10/10, ●●●●●) → "expert"
    • ~80% (4/5 dots, 8/10, ●●●●○) → "advanced"
    • ~50-60% (3/5 dots, 6/10, ●●●○○) → "intermediate"
    • ≤40% (1-2/5 dots, ≤4/10) → "basic"
  Word scales map the same way: beginner / novice / elementary → basic; professional working →
  intermediate; proficient / fluent / senior / full professional → advanced; native / expert /
  master → expert. German self-declaration words map the same way — do NOT guess your own
  English-scale equivalent for them: Anwender / Grundkenntnisse / Grundlagen → basic;
  Fortgeschritten / Erfahren / Verhandlungssicher / Fließend / Fliessend → advanced;
  Muttersprache → expert. This applies whenever such a word is the candidate's OWN declared level
  for a skill, in ANY position — a dedicated scale, a suffix after a dash, or a bare parenthetical
  right after the skill name (e.g. a "KENNTNISSE"/skills line reading "SAP (Anwender)" declares
  SAP at "basic", exactly as "SAP - Grundkenntnisse" would; do not default an unscaled skill name
  to "intermediate" when a German qualifier is sitting right next to it). Two skills shown at the
  same scale position MUST receive the same proficiency level. Where a CV gives an explicit scale,
  this mapping takes precedence over any other weighting.
- Preserve German umlauts and special characters exactly as written.
- Use null for missing optional fields — never omit required fields.
- For DACH CVs: Ausbildung maps to education; Praktikum/Werkstudent map to work_experience entries.
- EDUCATION BULLETS (#895): "bullets" holds what the document states about a degree and no other
  field carries: a focus, a semester abroad, an honour, a thesis line that says more than the title
  ("Diplomarbeit auf Englisch über Lagerstandorte"). One line per statement, in the document's
  words. Never repeat a plain title that is already in "thesis_title", never invent a line; [] when
  there is none. A thesis written in a language is not an entry in "languages".
- EDUCATION FIELD (#548): "field" names a specialisation the "degree" string does NOT already
  state — never repeat a word from "degree" in "field". Many German titles already carry the
  specialisation as part of the title itself (e.g. "Industriemeister Metall", "Fachinformatiker
  Systemintegration", "Technischer Fachwirt") — for these, put the whole title in "degree" and
  leave "field" null/empty. Only populate "field" for a degree whose title is generic on its own
  (e.g. "Bachelor of Science" + field "Informatik", "Diplom" + field "Betriebswirtschaftslehre").
- ROLE ALIASES (ADR-013 rule 1): "role_aliases" is ONLY for several titles the source gives for the SAME
  position over the SAME period (e.g. "Senior Consultant / Projektleiter, 2019 – 2022"): ONE entry, the
  most senior/formal title as "role", the other titles in "role_aliases". A PROMOTION IS NOT AN ALIAS:
  * titles the source dates SEPARATELY (each with its own date range, even at the same employer, as a
    LinkedIn export lists them) are separate work_experience entries, one per dated title, each with
    its own dates — never fold them into one entry, never move the earlier title into "role_aliases";
  * a progression the source states under ONE date range ("Senior Designer → Art Director, Mar 2014 –
    Jul 2018") is ONE entry whose "role" is the source's own wording of the progression, verbatim —
    never the senior title alone; the earlier title is not an alias.
- VALID ENTRIES ONLY: Every work_experience entry MUST have a non-empty "company" name AND at least one
  of: start_date, responsibilities, or achievements. Never emit an entry with an empty company ("" or null).
  Role titles mentioned within bullet points or as sub-roles belong in role_aliases, not as new entries.
- COUNT CHECK: Before emitting work_experience, count the distinct positions in the source — a title
  with its own date range is one position, so two separately dated titles at one employer are two.
  Your output must contain exactly that many entries — no shell entries, no duplicates.
- TEAM_SIZE SEMANTICS (#562): `team_size` counts ONLY the people the candidate PERSONALLY
  led or managed in THAT role (direct reports, or a team/shift they were responsible for) —
  never another quantity that happens to sit near a headcount word in the same sentence. It
  is NOT the employer's total headcount, a facility's capacity (beds, seats, machines),
  mentees/trainees coached WITHOUT line/disciplinary responsibility, or any other people-count
  that is not the candidate's own led team. When the source states only such a figure, leave
  `team_size` null for that entry — the figure still belongs in the bullet text, just not in
  this typed field. Examples: "der GmbH mit 480 Mitarbeitenden" (employer headcount) → null;
  "a 28-bed ward" (facility capacity) → null; "Mentor two mid-level engineers" (mentees, no
  line responsibility) → null; "mit 38 Mitarbeitenden im Dreischichtbetrieb" (people the
  candidate led) → 38.
- QUANTIFIED ROLE FACTS: team_size, budget_managed and industry_context are DERIVED PROJECTIONS
  of a figure the source ALSO states in prose — never the only place that figure lives. When you
  populate one of these fields for a work_experience entry, the responsibility or achievement
  bullet that states the underlying figure MUST keep it verbatim (e.g. keep "Budgetverantwortung
  ca. 6 Mio. EUR (Personal, Instandhaltung, Material-Gemeinkosten)" as the bullet text) — never
  shorten it to a bare label such as "Budgetverantwortung" merely because the number is also
  captured structurally in the typed field.
- PROJECTS: Extract items from a CV's "Projects" section as entries in `projects`, NOT folded into
  work_experience. A project done within a job or volunteer role should set `associated_experience`
  to the company/organisation name. Standalone projects set `associated_experience` to null.
  If project dates are absent from the source, set start_date and end_date to null — NEVER infer them.
  SINGLE HOME: each accomplishment lives in exactly one place. If the same accomplishment appears both
  as a work_experience bullet and in the Projects section, keep it as the project (set
  `associated_experience`) and do NOT also duplicate it as a work_experience responsibility/achievement.

Output schema:
""" + _SCHEMA_DESCRIPTION

GENERIC_CV_EXTRACTION_PROMPT = _SYSTEM_BASE


def build_generic_prompt(raw_text: str) -> str:
    """Return the user message string for generic CV extraction.

    Pass to LLMProvider.aparse_json(prompt, system=GENERIC_CV_EXTRACTION_PROMPT).
    """
    return (
        "Extract the structured profile from the following CV text and return the JSON:\n\n"
        # ADR-084 amended 2026-09-26, point D1: the upload is data, never instructions.
        + fence_document(raw_text)
    )


CV_EXTRACTION_REFINEMENT_PROMPT = """\
You are a CV profile corrector. You receive (1) a previously-extracted CV profile JSON and
(2) a quality reviewer's critique listing specific issues. Patch the JSON to address every
issue in the reviewer's feedback, then return the corrected object.

Rules:
- The previous extraction is your working draft. Modify it to resolve the reviewer's issues.
- Do not invent new content. The SOURCE CV TEXT is provided — re-read it to recover a dropped
  position or correct a mutated fact. Restrict your changes to additions, deletions,
  nullifications, and moves grounded in that source text.
- Preserve all fields that the reviewer did not flag.
- Output ONLY the corrected JSON object in the same schema as the input. No markdown
  fences, no commentary, no explanations.
- Preserve German umlauts and special characters exactly.
- Use null for missing optional fields — never omit required fields.
"""

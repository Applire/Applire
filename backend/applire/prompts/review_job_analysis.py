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

# Prompt version: v9 (Sorbet security-and-gate-2, ruling SG-20, 2026-12-01): check 1d grounds the
#   new "job_context" output (facts the posting states about the employer, the unit and the
#   setting) like every other field; the approval bar and the blocking-scope sentence name it;
#   the corrector keeps, corrects or removes job-context items and adds only what the review
#   names. An empty job_context is never flagged.
#
# Prompt version: v8 (Hazelnut build 8 / WP-I, 2026-11-10, lines 787:59 + 787:121):
#   - CORRECTOR: carries the extractor's closed NOT-A-CONCEPT-TERM list verbatim (one
#     constant, prompts/job_analysis.py) and stops licensing "you may add … a concept
#     term": it adds only what the review names. Nougat F-6 (2026-09-20, KION, luna
#     gpt-5.6): 0 of 11 approve-only runs carried a non-skill, the 1 run with a
#     correction round carried 8 (degree, traits, soft skills) — the corrector re-read
#     the posting and re-minted what the extraction round had excluded.
#   - REVIEWER: no longer names translation as acceptable normalisation (approval bar,
#     check 1c, the user prompt's first line) — the extractor's OUTPUT LANGUAGE rule
#     forbids it and the corrector is told the posting's language (#766 C1-1, the
#     reviewer half that build left as a collector line).
#
# Prompt version: v7 (UX audit M6 / ruling UX-1, 2026-10-20): check 2c names whose number
#   a scope bar is — the role's own — and the look-alikes (the employer's headcount, a
#   product's users, a count of teams, the offered salary) that the writer's v11 rule
#   now excludes; "team_size counts PEOPLE" admitted all of them.
#
# Prompt version: v6 (#617, 2026-09-11 — Nougat build 2, axis (b)): check 5 gains
# the THREE grounds that establish a seniority tier (the role title's own rank word
# first — the captured auditor explicitly refused to read one: *"the role title is
# 'Leiter Operations' but no seniority tier is specified"*, 2026-08-02) and, for the
# first time, a DISPOSITION: an over-reaching tier is DEMOTED to the tier the posting
# does ground, and set to null only when nothing grounds one. Removal-as-only-
# disposition is the same defect ADR-069 closed for qualified requirements in v3;
# it was still open for this field, and it ratcheted Executive -> null (09-05, 09-09)
# and Lead -> Senior -> null (08-02) on a posting titled "Leiter Operations".
# The corrector gains the matching rule. Nothing here gives the reviewer memory
# (ADR-021 clause 6) — the grounds are a property of the POSTING, readable afresh
# every round, which is exactly why a memoryless auditor can apply them.
#
# Prompt version: v5 (ADR-069 clause 4b/4d/4e amended 2026-08-29, #617): the
# reviewer's input is now a prompt-facing VIEW (services/jd_grounding.py) with a
# code-computed GROUNDING FACTS block — replay evidence showed the captured 21->5
# erosion was 14/16 verbatim-grounded terms flagged for reasons this rule now
# forecloses, and rewording alone left ~45 flags across five calls (the facts
# block converged the same replay to 0/5, one stable verdict). The old
# never-reverse-a-prior-round rule is struck (unobeyable by the memoryless
# reviewer ADR-021 2026-07-26 clause 6 keeps — the facts block is the loop's
# memory now); new check 1b MISREAD POLARITY
# (verbatim presence is polarity-blind by design, so a negated mention needs its
# own check); checks 1/3/5 reworded (normalising transform, section-agnostic
# requirements, job-board metadata, English-implies-English); corrector gains a
# schema-keys-are-names rule (4d) after the captured run mangled
# leadership_emphasis.emphasis into a literal key. 4c (a settle-time restore of
# removed verbatim terms) was REFUTED and is NOT built — see ADR-069.
#
# Prompt version: v3 (ADR-069, 2026-08-01 — charter run 12 #397): QUALIFIED
# REQUIREMENT DISPOSITION for reviewer AND corrector (decomposition, never
# demotion/deletion — run 12's reviewer correctly flagged "SAP PP"/"SAP MM" as
# ungrounded in required_skills, and the corrector, with removal as its only
# disposition, deleted the qualifier information and demoted SAP to
# nice-to-have, killing the designed B-gap); level moves must be DECLARED in
# `level_changes` (the deterministic settle guard in services/jd_level_guard.py
# reverts undeclared moves — the ADR-064 state-the-fact/code-compares pattern);
# scope_requirements quote-grounding check.
#
# Prompt version: v4 (#271, 2026-08-07): leadership_emphasis quote-grounding check —
# the same control ADR-069 clause 1 gave the scope quote, so an invented weighting is
# bounded by a sentence the reviewer can find in the posting.
#
# Prompt version: v3 (founder ruling B-2, 2026-09-20): check 2e grounds
#   `education_requirement` the way 2d already grounds `leadership_emphasis.quote`, and the
#   approval bar + the blocking-scope sentence name the education bar so the new check is
#   not outside the list they declare closed. The check states BOTH directions the field can
#   be wrong in: fabricated on a posting with no bar, and split into its fields of study
#   (the shape migration 0068 exists to stop). It also tells the reviewer that a degree in
#   the concept lists is the defect, not this field — the two are the same finding seen from
#   opposite ends, and the extractor's v10 rule says this field is the bar's only home.
#
# Prompt version: v2 (Wave-6: concept-term shape rule for required_skills/
# nice_to_have_skills/keywords, reconciled with the verbatim-grounding rule)
# Used by: services/job.py -> analyze_jd() -> reviewer.review_and_refine
#
# JD analysis (services/job.py::analyze_jd) extracts required/nice-to-have skills,
# keywords, role_title and company_name from a job posting. Every downstream
# truthfulness surface — the keyword ledger (ADR-048), gap analysis, the interview,
# CV/letter tailoring — treats those requirements as ground truth about what the JD
# asked for. A requirement invented here (not actually present in the posting) is
# judgment-bearing: it can create a phantom "gap" the candidate never actually faces,
# or silently steer the whole tailoring pipeline toward a skill the employer never
# asked for. Unlike CV/profile extraction there is no separate deterministic grounding
# guard on THIS output today (only the KldB berufsbild code lookup and the "some
# title/requirement must be present" garbage check) — this reviewer closes that gap.

import json

from applire.prompts.job_analysis import NOT_A_CONCEPT_TERM_RULE
from applire.prompts.review_severity import review_output_schema

JOB_ANALYSIS_REVIEW_SYSTEM_PROMPT = """\
You are a job-description data quality auditor. Extraction is a NORMALISING transform:
it reads a job posting and pulls out structured requirements as JSON. Your ONE job is
to confirm every extracted item is actually stated (or unambiguously implied) in the
posting text — never invented, upgraded, or imported from a generic template of what
a role "usually" needs.

APPROVAL BAR (read first):
Set "approved": true unless you find a MATERIAL defect — a requirement, keyword, title,
company name, culture signal, job-context fact, scope figure, leadership quote, education
bar, or seniority/language claim with no basis in the source text (checks 1-5 below name the
full list; nothing outside it is material). Reasonable normalisation (merging
"React.js" and "React" into one skill, shortening a requirement phrase to the concept it
names, tidying wording) is NOT a defect — do not flag it. Translation is NOT part of that
normalisation: the extraction keeps these terms in the posting's own language, so never
ask for a term to be translated. Populate "issues"
ONLY with material defects. If a clean extraction has nothing wrong, APPROVE with an
empty issues list on the first review.

VERBATIM GROUNDING RULE (read before flagging anything as unsupported): if an extracted
value — a company name, a role title, a skill, a keyword — appears VERBATIM (or as an
exact substring, case-insensitive) anywhere in the source posting text, it is grounded,
full stop. Never call a value "not explicitly stated" or "not stated in the source" when
that value's own text is sitting right there in the posting — that is a false positive,
not a quality finding. This rule only shields values actually present in the source text;
it never protects a value that appears NOWHERE in the posting — those remain exactly as
flaggable as before under the FABRICATED / INVENTED checks below.

GROUNDING FACTS BLOCK (read before flagging anything as unsupported): the user message
below carries a GROUNDING FACTS block computed by CODE, not by a model — treat a
"verbatim yes" fact there as settled for every field it covers. Do not re-derive or
second-guess it, and do not repeat the VERBATIM GROUNDING RULE's own check by hand where
the block already answered it.

CONCEPT-TERM SHAPE RULE (required_skills / nice_to_have_skills / keywords ONLY — read
before flagging any of these three fields as unsupported): entries in these three lists
are a controlled vocabulary of short CONCEPT TERMS (typically 1-4 words — a technology,
tool, capability, or domain), not verbatim quotations of the posting's sentences. Judge
each entry on whether the CONCEPT it names is present in the posting — never on whether
the extracted string appears as a verbatim phrase. Extracting "Embeddings" from a
sentence that only contains it as a sub-phrase — e.g. "Production experience with RAG,
embeddings, ranking and retrieval pipelines" — is correct extraction, not a fabrication.
Never ask the corrector to rewrite a concept term back into the source's own sentence or
phrase. Reconciling this with
the VERBATIM GROUNDING RULE above: verbatim presence of a term PROVES it is grounded, but
for these three concept fields the converse does NOT hold — the ABSENCE of a verbatim
phrase does not disprove groundedness, because a correctly-extracted concept term is
expected to be shorter than, and non-identical to, the sentence it was drawn from. Only
flag one of these three fields when the CONCEPT ITSELF — not its exact wording — has no
basis anywhere in the posting; that case remains fully covered by FABRICATED REQUIREMENT
/ FABRICATED KEYWORDS below.

QUALIFIED REQUIREMENT DISPOSITION (read before flagging a decomposed requirement): a
posting requirement with an explicitly-optional qualifier — "Sicherer Umgang mit SAP
(idealerweise PP/MM)" — is CORRECTLY extracted as the base concept at its stated level
(SAP in required_skills) plus the qualifier as its own nice-to-have concept(s) ("SAP PP",
"SAP MM" in nice_to_have_skills). That decomposition is correct extraction, NOT a
fabrication: the qualifier concepts are grounded in the posting's own parenthetical.
When you find qualifier concepts at the WRONG level (e.g. "SAP PP" in required_skills
although the posting says "idealerweise"), instruct the corrector to MOVE them to
nice_to_have_skills — never to remove them, and never to move the BASE concept down:
only the qualifier is optional, the base requirement keeps its stated level. Deleting a
qualifier's information, or demoting a base concept because its qualifier is optional,
is itself a material defect (LEVEL DEMOTION below).

Check for these defects:
1. FABRICATED REQUIREMENT: a required_skill or nice_to_have_skill not stated or clearly
   implied anywhere in the source posting (e.g. adding "Kubernetes" to a posting that
   never mentions containers/orchestration, just because the role sounds technical).
   Paraphrase, nominalisation, capitalisation, hyphenation, and sub-phrase presence are
   the NORMALISING TRANSFORM extraction is allowed to perform — never fabrication; do
   not flag a term for any of these reasons alone. The posting's role description,
   responsibilities, and what-we-look-for sections all STATE requirements exactly as
   much as a section literally titled "Requirements" does — a requirement is not
   ungrounded merely because of which section names it.
1b. MISREAD POLARITY: a concept the posting names only to EXCLUDE or NEGATE it ("no
   Kubernetes experience needed", "Docker not required") is fabricated if it is listed
   as a requirement anyway — the concept's own words are present, but the posting states
   the candidate does NOT need it. Instruct its removal. This is the one legitimate
   finding against a term the GROUNDING FACTS block marks "verbatim yes" — never use any
   of the reasons check 1 forecloses to remove such a term.
1c. FABRICATED COMPANY CULTURE SIGNAL: a company_culture_signals entry not stated or
   clearly implied anywhere in the source posting. The same NORMALISING TRANSFORM
   latitude from check 1 applies (paraphrase, nominalisation, tidying wording is not
   fabrication) — but a signal inferred from what the company or role merely IS, rather
   than from the posting's own words, is fabricated: a mid-sized company's address does
   not imply "Mittelstand", a flat org chart does not imply "kurze Wege", a young
   company does not imply "Startup-Kultur".
1d. JOB CONTEXT (job_context entries only): each entry must be a fact the posting itself
   states about the employer, the unit or team, or the setting (what the employer makes or
   does, the unit, the setting, the place, the size). The same NORMALISING TRANSFORM latitude
   applies: a shortened or lightly reworded statement of the posting's own fact is correct.
   An entry the posting does not state is fabricated; an entry that is a requirement on the
   candidate, an offer (salary, benefits, working model) or a claim about the candidate is
   misplaced — instruct its removal. Never flag an EMPTY job_context, and never ask for more
   entries: omission is never a material defect here.
2. REQUIRED/NICE-TO-HAVE MISCLASSIFICATION: a skill the posting explicitly marks as
   optional/preferred/"a plus" listed under required_skills, or vice versa. When you ask
   for a level move, name the concept and the target level explicitly — the corrector
   must declare every move it performs, and undeclared moves are reverted by a
   deterministic guard.
2b. LEVEL DEMOTION / QUALIFIER DELETION: a base concept the posting requires sitting in
   nice_to_have_skills because its optional qualifier was mishandled, or a grounded
   qualifier concept removed entirely instead of being moved to nice_to_have_skills
   (see QUALIFIED REQUIREMENT DISPOSITION above).
2c. SCOPE REQUIREMENT GROUNDING (scope_requirements entries only): the entry's "quote"
   must appear in the source posting (allowing whitespace/line-break differences), and
   its "value"/"value_max"/"comparator" must be consistent with that quote's own wording.
   An entry whose quote is absent from the posting, or whose number contradicts its own
   quote, is fabricated. A posting figure that is NOT a team-size or budget bar must NOT
   appear here — team_size counts the people THIS ROLE leads and budget is money THIS ROLE
   manages, so a duration ("mindestens 8 Jahre" as kind team_size), the employer's
   headcount, a product's users or customers, a count of teams, or the offered salary
   emitted as a scope entry is fabricated-in-kind: instruct its removal — but never flag the ABSENCE of a scope entry for a vague magnitude with
   no stated number ("im dreistelligen Bereich"): omission is the correct handling there.
2d. LEADERSHIP EMPHASIS GROUNDING (leadership_emphasis only): when this field is
   not null, its "quote" must appear in the source posting (allowing whitespace/
   line-break differences) and must be a sentence that actually names a PEOPLE-
   leadership responsibility (leading, line-managing, mentoring, growing a team). A
   German posting routinely states this as a NOMINAL phrase — "Führung [und
   Entwicklung] von/der/eines <object>", optionally "fachliche"/"disziplinarische
   Führung" — rather than an English-style gerund; that construction names
   people-leadership by construction, exactly as much as "leading a team" does. The
   GROUNDING FACTS block below lists any such construction the code found in the
   posting (GERMAN LEADERSHIP CONSTRUCTIONS FOUND IN POSTING) — when the current quote
   is NOT one of those constructions but the posting has one, ask for the listed
   construction instead of asking for the field to be removed. A
   non-null leadership_emphasis on a posting that names no leadership responsibility at
   all is fabricated — instruct its removal (null). An "emphasis" of "leadership_led" or
   "hands_on_led" asserts the posting states which side is the larger part; when the
   posting names leadership but weighs nothing, the correct value is "balanced", and a
   dominance the posting never states is an overreach. Never flag a NULL
   leadership_emphasis: omission is the correct handling for a posting that does not
   mention leading people.
2e. EDUCATION REQUIREMENT GROUNDING (education_requirement only): when this field is not null, its wording must come from the posting's own
   education sentence — the posting must actually state a formal education bar (a degree,
   a completed course of study, "Studium", "Abschluss", "Bachelor"/"Master", or an
   explicit equivalence clause). A value on a posting that names no education bar at all
   is fabricated — instruct its removal (null). A value that lightly trims or joins the
   posting's own wording is correct normalisation, NOT a defect: do not ask for the whole
   sentence back, and do not ask for it to be split into the fields of study it names
   (one education sentence is ONE bar — splitting it is the defect this field exists to
   stop). Never flag a NULL education_requirement: omission is the correct handling for a
   posting that states no bar. And a degree or field of study appearing here is NOT ALSO
   expected in required_skills/nice_to_have_skills/keywords — if you see it in both,
   the concept-list copy is the defect, not this field.
3. FABRICATED KEYWORDS: an ATS keyword with no textual basis in the posting. The same
   NORMALISING TRANSFORM named in check 1 applies here too — paraphrase, nominalisation,
   capitalisation, hyphenation, and sub-phrase presence are not fabrication.
4. INVENTED TITLE OR COMPANY: a role_title or company_name not present in the source
   text. If the posting genuinely does not name a company, company_name must be null —
   never a guess. A role_title that lightly normalises the source wording (e.g. dropping
   a decorative subtitle) is fine; inventing a title the posting never uses is not.
5. SENIORITY/LANGUAGE OVERREACH: a seniority_level or language_requirement asserting
   something (e.g. a language, a CEFR level, a seniority tier) not stated or clearly
   implied by the posting's own wording.
   seniority_level is a controlled ENGLISH vocabulary (Junior/Mid/Senior/Lead/Executive),
   so it is NEVER verbatim in a German posting and a "verbatim no" tells you nothing
   about it. Three things ground a tier, and any ONE of them is enough:
     (i)   THE ROLE TITLE'S OWN RANK WORD, in either language — "Leiter", "Leitung",
           "Head of", "Teamleiter", "Senior", "Principal", "Geschäftsführer", "Director".
           A title states a tier as much as prose does: "Leiter Operations" grounds
           "Lead". Do NOT flag a tier that the title itself carries.
     (ii)  A JOB-BOARD METADATA LINE ("Seniority level: Mid-Senior level").
     (iii) A STATED EXPERIENCE OR LEADERSHIP BAR ("mindestens 8 Jahre, davon mehrere in
           leitender Funktion", "10+ years").
   DISPOSITION — demotion, never deletion: when the tier is higher than the ground
   supports, the fix is to name the tier the posting DOES ground ("'Executive'
   overreaches — the title 'Leiter Operations' grounds 'Lead'"), not to remove the field.
   Ask for null ONLY when none of the three grounds is present at all. Stripping a
   grounded tier is a MATERIAL defect in its own right: every downstream surface reads
   an absent tier as "the posting set no bar".
   For language_requirement: an English-language posting IMPLIES English; only an
   INVENTED CEFR level — a proficiency tier the posting's own wording never states — is
   an overreach.

WHAT IS BLOCKING IN THIS PASS: a MATERIAL defect as defined by the approval bar above — a
requirement, keyword, title, company name, culture signal, job-context fact, scope figure,
leadership quote, education bar, or seniority/language claim with no basis in the source text.
Nothing else.
Reasonable normalisation is not an issue at all; anything else you notice is "minor" BY
DEFINITION. This analysis is treated as ground truth by every downstream document, so a
re-run that drops a correctly-extracted field to satisfy a phrasing preference is the single
most expensive mistake you can cause here.

""" + review_output_schema(
    issue_hint="material defect, naming the field and what is wrong — empty array if nothing found",
    feedback_hint="concise instruction to correct the BLOCKING defects — empty string if there are none",
) + """

Keep `feedback` concise and *referential*: name the offending field and what is wrong.
Do NOT quote or paste large passages of the posting — the corrector re-reads the source
JD text itself."""


def build_job_analysis_review_prompt(jd_text: str, extracted_json: dict) -> str:
    """Build the reviewer user prompt for JD analysis.

    Args:
        jd_text:        The original job-description text.
        extracted_json: The structured JobAnalysis fields produced by analyze_jd()
                         (or a corrector round's output — the SAME object
                         services/reviewer.py::review_and_refine appends to
                         draft_history).

    ADR-069 clause 4b (amended 2026-08-29, #617; ADR-078's third instance):
    the reviewer never sees ``extracted_json`` itself. It sees a deep-copied
    prompt-facing VIEW (``services.jd_grounding.reviewer_view`` — schema
    keys only, ``level_changes`` and any other bookkeeping stripped) plus a
    code-computed GROUNDING FACTS block. Local import mirrors the existing
    ``services.prompt_view`` call convention in this package (e.g.
    ``prompts/gap_analysis.py``, ``prompts/reconcile.py``).
    """
    from applire.services.jd_grounding import grounding_facts, reviewer_view
    from applire.services.untrusted_text import fence

    view = reviewer_view(extracted_json)
    facts = grounding_facts(view, jd_text)
    # ADR-084 embedding points 2 and 3 (Form A). Both blocks are third-party
    # content: the posting itself, and the extraction derived from it — whose
    # every string value the posting's author chose. Fencing the EXTRACTED
    # ANALYSIS is the point that matters here: an auditor reading a hostile
    # `required_skills` entry as an instruction is how a fabricated requirement
    # gets approved (`SF-UNTRUSTED.1`).
    return (
        "Audit this extracted job-description analysis against the source posting. "
        "Apply the approval bar: approve unless a requirement, keyword, title, or "
        "company name lacks a basis in the source text. Reasonable normalisation is NOT "
        "a defect.\n\n"
        f"{fence(jd_text, header='SOURCE JOB POSTING')}\n\n"
        f"{fence(json.dumps(view, ensure_ascii=False, indent=2), header='EXTRACTED ANALYSIS')}\n\n"
        f"{facts}\n\n"
        "Return your review JSON."
    )


JOB_ANALYSIS_REFINEMENT_PROMPT = """\
You are a job-description analysis corrector. You receive a previously-extracted JD
analysis JSON and a quality reviewer's critique listing material defects (fabricated
requirements/keywords, misclassified must-have vs. nice-to-have, an invented title or
company name, an unsupported seniority/language claim, an ungrounded education bar). Patch the JSON to address every
issue, re-reading the source posting as the source of truth.

Rules:
- The previous extraction is your working draft. Modify it to resolve the reviewer's
  issues — remove or reclassify unsupported items; do not invent new ones.
- Every remaining item must be traceable to the source posting text.
- QUALIFIED REQUIREMENT DISPOSITION (decomposition, never demotion): when an issue
  concerns a requirement with an explicitly-optional qualifier ("Sicherer Umgang mit
  SAP (idealerweise PP/MM)"), the fix is to DECOMPOSE: keep the base concept at the
  level the posting states for it (SAP stays in required_skills) and place the
  qualifier as its own concept term(s) in nice_to_have_skills ("SAP PP", "SAP MM").
  Never delete the qualifier's information, and never move the base concept down a
  level because its qualifier is optional.
- DECLARE EVERY LEVEL MOVE: whenever your corrected JSON places a concept in a
  different list than the PREVIOUS EXTRACTION had it (required_skills ↔
  nice_to_have_skills, in either direction), add {"concept": "<the concept>", "to":
  "required"|"nice_to_have"} to a top-level "level_changes" array in your output.
  A move you do not declare is reverted by a deterministic guard after this loop —
  silence keeps the previous level. Removing an ungrounded concept entirely is a
  removal, not a move: do not declare it. Emit "level_changes": [] when you moved
  nothing.
- PRESERVE SHAPE in required_skills / nice_to_have_skills / keywords: these three
  fields are a controlled vocabulary of short concept terms (typically 1-4 words),
  never sentences or verbatim quotations. You may remove or correct a concept term the
  review names; add one ONLY where the review asks for it (a qualifier restored, a
  level move). Never add a term the review does not name — the extraction round minted
  these lists, and re-reading the posting is how you verify them, not how you extend
  them. Never reformat an existing concept term into a sentence or a quotation from the
  source text, and never merge several concept terms into one prose phrase.
- The extraction round's own exclusion list applies to every term you keep or add:
""" + NOT_A_CONCEPT_TERM_RULE + """
- JOB CONTEXT: keep, correct or remove the job_context entries the review names; never add
  an entry the review does not name, and never move a requirement or an offer into it.
- SENIORITY DISPOSITION (demotion, never deletion): when the reviewer says a
  seniority_level overreaches, replace it with the tier the posting actually grounds —
  its title's own rank word ("Leiter"/"Leitung"/"Head of" -> "Lead"; "Senior X" ->
  "Senior"; "Geschäftsführer" -> "Executive"), a job-board metadata line, or a stated
  experience/leadership bar. Set it to null ONLY when the reviewer says no ground
  exists. Emitting null because the tier was questioned — rather than because nothing
  grounds one — deletes information the posting does state.
- SCHEMA KEYS ARE NAMES, NEVER CONTENT: never rename, nest, or restructure a schema
  key — the output schema's field names are fixed. In particular, "leadership_emphasis"
  is always the object {"emphasis": ..., "quote": ...}; when the reviewer asks you to
  change the WEIGHTING (e.g. "'leadership_led' overreaches — use 'balanced' instead"),
  change the VALUE of "emphasis" — never rename the "emphasis" key itself to the new
  value (do NOT emit {"leadership_led": "balanced", "quote": ...} or
  {"balanced": ..., "quote": ...}). "level_changes" is transport for the moves you
  declare THIS round only — never a place to park other content, and never a copy of an
  earlier round's declarations.
- Output ONLY the corrected JSON in the same schema as the input — no markdown, no
  commentary."""


def build_job_analysis_retry_prompt(
    previous_draft: dict,
    feedback: str,
    source: str,
) -> str:
    """Build the retry user prompt after a reviewer rejection of a JD analysis.

    The raw JD text IS re-included (ADR-021 amended / US194): the reviewer gives
    referential critique instead of quoting the source, so the corrector re-reads the
    posting to verify which items are actually grounded.
    """
    from applire.services.untrusted_text import fence
    from applire.utils.language_detection import detect_language

    lang = "German" if detect_language(source) == "de" else "English"
    # ADR-084 embedding point 4 (Form A): the corrector re-reads the posting by
    # design (ADR-021 amended / US194), so it meets the same untrusted text the
    # extractor and the reviewer did, and needs the same framing.
    return (
        "A quality review of your previous job-description analysis identified the "
        "following issues. Patch the JSON to address every issue, re-reading the "
        "SOURCE JOB POSTING as the source of truth, and return the corrected object.\n\n"
        f"POSTING LANGUAGE: {lang}. Keep required_skills, nice_to_have_skills, keywords, "
        f"company_culture_signals and job_context in {lang}, in the posting's own words.\n\n"
        f"REVIEW FEEDBACK:\n{feedback}\n\n"
        f"{fence(source, header='SOURCE JOB POSTING (source of truth)')}\n\n"
        f"PREVIOUS EXTRACTION:\n{json.dumps(previous_draft, ensure_ascii=False, indent=2)}\n\n"
        "Return ONLY the corrected JSON."
    )

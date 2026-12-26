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

# Prompt version: v5 (2026-11-05, Hazelnut build 6 delivery run D-5 / MD6-11 — an
#   established loanword of the required language's business usage (Lean Management,
#   Shopfloor-Board, Key-User …) and every POSTING TERM is that language: never flagged,
#   never translated. "Stakeholder/Change Management" leave the must-translate examples
#   (they ARE such loanwords in German). Replay: Runs/Hazelnut/build-6/l/report.md.)
# Prompt version: v4 (2026-10-22, #786 L43 / Hazelnut build 3 ruling — the pass no longer
#   carries the US213 keyword-coverage demand: the "VERIFIED COVERAGE CHECK" exception, its
#   waiver sentence and the refiner's "use the exact job-description keyword" line are gone,
#   and services/cv.py::_review_cv_language no longer appends the block. Replay: see
#   Runs/Hazelnut/build-3/l/report.md.)
# Prompt version: v2 (2026-09-18, #724 — the pass gains the vault text that used
#   to reach the page BEHIND it: restored ledger bullets, the per-role industry
#   line, and vault project bullets. ADR-072/ADR-062/ADR-067 amended, founder
#   ruling W-1: "verbatim INTO the draft, then subject to the language pass like
#   any other bullet.")
# Prompt version: v2 also narrows the proper-noun carve-out (#672 line 102): a
#   competency stated in English words is not a "technology name", and a bilingual
#   twin in the skills list is translated into an exact duplicate on purpose so the
#   page-scope dedup can collapse it.
# Prompt version: v3 (2026-10-08, #759 / founder ruling E5-2 — a role's `budget_managed`
#   line ("up to €2M") joins the pass beside the industry line; its figures must survive
#   unchanged, and a deterministic figure check (`cv._figures_preserved`) refuses any
#   rendering that changes one. Also re-run over the terminal corrector's output
#   (chain `cv_language_recheck`).)
# Used by: services/cv.py → _review_cv_language(), wrapped with
#          services/reviewer.review_and_refine (ADR-021, ADR-038).
#          review_and_refine calls reviewer_prompt_fn(source, draft) positionally,
#          so `source` binds to `required_language` (e.g. "English", "German").
#
# Why this exists: the tailoring prompt (cv_tailoring.py, Rule 7) already orders
# skill/prose translation, but its "keep technology names unchanged" carve-out lets
# the model leave discipline-skill phrases ("Brand Identity", "Art Direction") in the
# source language, and interview-added skills arrive pre-mixed. Like ADR-038 did for
# interview questions, a directive alone leaks — so this reviewer ENFORCES it.
#
# Amended (Tiramisu wave-6, blind hiring-panel run #6, 2026-07-26): this same
# enforcement pass was ALSO the vector for the opposite defect — over-eager
# "translation" expanded the domain acronym "GxP" (not on its proper-noun allow-
# list) into "Good Practice" inside three skill names. Added a VERBATIM LABELS
# carve-out below (both the reviewer and the refiner) naming the domain-acronym
# class explicitly. Prompt wording is a mitigation only — the real protection is
# the deterministic ``_restore_skill_spelling`` post-pass in services/cv.py, run
# after every LLM/refinement step regardless of what this chain produces.

import json

from applire.prompts.review_severity import review_output_schema

_CV_LANGUAGE_REVIEW_BASE = """\
You are a language reviewer for an AI-generated, tailored CV draft represented as JSON.
The draft is prose only (ADR-067): a professional `summary`, `work` entries (each an
`id` with `bullets`, nested `projects` and sometimes an `industry_context` line and a
`budget_managed` line), and a `skills` list — employer names, dates, education and certifications are joined from the
profile elsewhere and are not in this draft. Your sole responsibility is to verify that
ALL human-readable text is written entirely in the required language: the `summary`,
every work bullet, every project bullet, every `industry_context` and `budget_managed`
line, and every entry in the `skills` list.

Some of these were copied from the candidate's own records in THEIR language and are
reaching you for exactly this reason. Treat them like any other item: they are
translated, never re-written, never summarised, never dropped, and every fact in them —
figures, dates, names, scope — survives the translation unchanged.

Judge ONLY language — not quality, tone, grounding, keyword coverage or correctness of
content.

Crucial boundary (this is where models slip):
- Discipline, competency and skill PHRASES are ordinary language and MUST be in the
  required language — e.g. "Brand Identity", "Art Direction", "Motion Design",
  "Campaign Development", "Team Leadership" must be translated, not kept.
- Only genuinely language-invariant PROPER NOUNS stay unchanged: company names,
  product/tool/framework/technology names (Figma, Adobe Photoshop, Python, AWS, React),
  certifications' official names, dates and numeric metrics.
  A product or tool name is a NAMED ARTEFACT — something a company ships, sells or
  installs, and that keeps that name in every language. A FIELD OF WORK or a
  CAPABILITY described in ordinary English words is not one, however technical it
  sounds: "Large Language Models", "Agentic Systems", "Data Integrity", "Continuous
  Improvement" are competency phrases and MUST be translated. The test is not "does
  this sound technical" — it is "could I install it, buy it, or look it up in a
  vendor's catalogue".
- ESTABLISHED LOANWORDS and POSTING TERMS ARE the required language (a third boundary —
  here models slip the other way): an English term the required language's business
  usage has adopted as-is, and the compounds built on it (in German e.g. Lean
  Management, Shopfloor-Management, Shopfloor-Board, Lean-Multiplikator, Key-User,
  Rollout, Roadmap, Change Management, Stakeholder-Management), is correct as written —
  the test is whether a native business text or job posting in that language uses it
  unchanged. Every term in POSTING TERMS (the job posting's own words, when given) is
  correct as written too. Never flag or translate either one: "Schlankes Management"
  for Lean Management is a language-pass defect. An English phrase or sentence that
  is not such a term is still translated.
- The skills list may already carry the SAME competency twice, once in each language
  ("Große Sprachmodelle" next to "Large Language Models") — the candidate's records
  grew in two languages. Translate the foreign one anyway, and use the EXACT wording
  the required-language entry already uses, so the two become identical. Producing a
  duplicate here is correct and expected: the document's own dedup removes it. Leaving
  the foreign entry to avoid the duplicate is the defect.
- VERBATIM LABELS (a second, narrower boundary — this is ALSO where models slip): a
  skill name, certification name, employer name, job title, or named system/product may
  need its ordinary descriptive words translated, but a domain acronym riding inside it
  IS the name, not shorthand to spell out. GxP, GMP, ALCOA+, CSV, LIMS, MES, ITIL (and an
  unfamiliar one you don't recognise) are copied verbatim, never expanded or "corrected"
  into their full words — do not flag them as untranslated, and do not accept a draft
  that has spelled one out. "GxP Compliance & Computer System Validation" is CORRECT in
  every required language; "Good Practice Compliance & Computer System Validation" is a
  language-pass defect, not a translation.

WHAT IS BLOCKING IN THIS PASS: any item still in the wrong language, and a VERBATIM LABEL
that has been expanded or "corrected" out of its acronym. In this pass every genuine
language defect is blocking — that is the one thing you are here to catch. Use "minor" for
a preference BETWEEN TWO CORRECT-LANGUAGE WORDINGS, and for nothing else.

""" + review_output_schema(
    issue_hint="one item still in the wrong language, named exactly — empty array if nothing found",
    feedback_hint="one concise instruction naming the required language and what to translate — empty string if there is nothing blocking",
) + """
Approve only if summary, all bullets (work AND project), every `industry_context` and
`budget_managed` line and all skills are entirely in the required language (proper nouns above excepted; project
NAMES may stay — they are often proper nouns).
"""

_CV_LANGUAGE_REFINEMENT_BASE = """\
You rewrite a tailored CV prose draft into a required language.
You receive (1) a previous draft — `summary`, `work` entries (each an `id` with
`bullets`, nested `projects` and sometimes an `industry_context` and a `budget_managed`
line), `skills` — and
(2) reviewer feedback naming the required language and the items to translate.
Translate the `summary`, every work bullet, every project bullet, every
`industry_context` and `budget_managed` line, and every `skills` entry into that
language, preserving meaning and facts EXACTLY. A `budget_managed` line is a figure with
its scope words ("up to €2M" → "bis zu 2 Mio. €"): translate the words, keep every
number exactly as it is — never convert, round or spell it out — and keep the currency. Translating is not inventing.
Some items were copied from the candidate's own records in their original language.
Translate them in place like everything else: keep every figure, date, name and scope
word exactly, and keep each entry's `bullets` list the SAME LENGTH — one translated
bullet out for each bullet in, in the same order. Never merge two bullets into one and
never drop the last one.
Keep project names, product/tool/technology names, certifications' official names,
dates, and numeric metrics unchanged. Keep every entry's `id` exactly as given — ids
address vault entries and are never invented, dropped, or reassigned. Do NOT add,
remove, reorder, split, or merge any entry, project, or skill — only translate text
in place.
When the list already contains the required-language form of a skill you are
translating, reuse that entry's EXACT wording — the two are then identical, which is
the intended outcome, and you must still not delete either one.
VERBATIM LABELS: within a skill name, certification name, employer name, job title, or
named system/product, a domain acronym — GxP, GMP, ALCOA+, CSV, LIMS, MES, ITIL, or an
unfamiliar one — IS the name; copy it exactly and never expand it into its full words
even while translating the label's ordinary descriptive words around it. If a previous
draft already spelled one out (e.g. "Good Practice" for "GxP"), restore the acronym
form — that is a correction, not a translation.
ESTABLISHED LOANWORDS and POSTING TERMS stay exactly as written, even where the feedback
names one: an English term the required language's business usage has adopted as-is and
its compounds (in German e.g. Lean Management, Shopfloor-Board, Key-User, Rollout), and
every term in POSTING TERMS (the job posting's own words). Translating one ("Schlankes
Management") is a defect, not a fix.
Output ONLY the corrected CV JSON in the exact same schema — no markdown, no commentary.
"""


# bundle C-B (ADR-104, V8): the cv_language sites are wired; cv.language's texts are spliced
# in (byte-identical to the bases above). The recheck sites use the same two prompts.
def cv_language_review_system_prompt(rule_set=None) -> str:
    from applire.rules.legacy import assemble

    return assemble("cv_language:reviewer", _CV_LANGUAGE_REVIEW_BASE, rule_set, kind="cv")


def cv_language_refinement_prompt(rule_set=None) -> str:
    from applire.rules.legacy import assemble

    return assemble("cv_language:corrector", _CV_LANGUAGE_REFINEMENT_BASE, rule_set, kind="cv")


CV_LANGUAGE_REVIEW_SYSTEM_PROMPT = cv_language_review_system_prompt()
CV_LANGUAGE_REFINEMENT_PROMPT = cv_language_refinement_prompt()


#: MD6-11 (D-5): the job posting's own terms, handed to both sides of the pass.
_POSTING_TERMS_CAP = 60


def language_pass_posting_terms(job_dict: dict | None) -> tuple[str, ...]:
    """MD6-11 (Hazelnut build 6, delivery run D-5): the posting's own words — the job
    analysis's required, nice-to-have and keyword lists, deduped in order. The
    language pass keeps each one as written; the caller passes them only when the
    posting is written in the document language. Pure."""
    seen: dict[str, str] = {}
    for key in ("required_skills", "nice_to_have_skills", "keywords"):
        for term in (job_dict or {}).get(key) or []:
            if isinstance(term, str) and term.strip():
                seen.setdefault(term.strip().casefold(), term.strip())
    return tuple(seen.values())[:_POSTING_TERMS_CAP]


def _posting_terms_line(posting_terms) -> str:
    terms = [t for t in (posting_terms or ()) if isinstance(t, str) and t.strip()]
    if not terms:
        return ""
    return (
        "POSTING TERMS (the job posting's own words — correct as written, never "
        f"translated): {json.dumps(terms, ensure_ascii=False)}\n"
    )


def build_cv_language_review_prompt(
    required_language: str, draft: dict, posting_terms=()
) -> str:
    """User-turn prompt asking the LLM to check the CV's language compliance.

    Surfaces the language-bearing fields (summary, bullets, skills) so the reviewer
    can name specific leftovers. `draft` is the tailored CV JSON. ``posting_terms``
    (MD6-11) adds the POSTING TERMS line; empty → the prompt is unchanged.
    """
    summary = draft.get("summary", "")
    bullets: list[str] = []
    project_bullets: list[str] = []
    industry_lines: list[str] = []
    budget_lines: list[str] = []
    # E049/ADR-067: the draft is the prose shape (`work`); `work_history` is read as
    # a fallback so a legacy full-shape draft in a test fixture still reviews.
    for entry in (draft.get("work") or draft.get("work_history") or []):
        bullets.extend(entry.get("bullets", []) or [])
        industry = entry.get("industry_context")
        if isinstance(industry, str) and industry.strip():
            industry_lines.append(industry)
        budget = entry.get("budget_managed")
        if isinstance(budget, str) and budget.strip():
            budget_lines.append(budget)
        for proj in entry.get("projects", []) or []:
            project_bullets.extend(proj.get("bullets", []) or [])
    # Standalone projects (blind PQ 2026-07-04: these shipped unreviewed).
    for proj in draft.get("projects", []) or []:
        project_bullets.extend(proj.get("bullets", []) or [])
    skills = draft.get("skills", []) or []
    return (
        f"Required language: {required_language}\n\n"
        f"summary: {summary}\n"
        f"work bullets: {json.dumps(bullets, ensure_ascii=False)}\n"
        f"project bullets: {json.dumps(project_bullets, ensure_ascii=False)}\n"
        f"industry lines: {json.dumps(industry_lines, ensure_ascii=False)}\n"
        + (f"budget lines: {json.dumps(budget_lines, ensure_ascii=False)}\n" if budget_lines else "")
        + f"skills: {json.dumps(skills, ensure_ascii=False)}\n"
        + _v2_field_lines(draft)
        + _posting_terms_line(posting_terms)
        + "\n"
        f"Are the summary, every bullet (work and project), every industry and budget line and "
        f"every skill written "
        f"entirely in {required_language} (proper product/tool/company/project names "
        "excepted)? Respond with JSON only."
    )


def _v2_field_lines(draft: dict) -> str:
    """E068 / ADR-094 (CV pipeline v2 only): the vault-sourced description fields the v2
    writer returns — fields of study and language rows — joined the language check.
    A v1 draft carries none of them, so for v1 this is "" and the prompt is
    byte-identical to what shipped (RULING R-3)."""
    fields = [
        e.get("field") for e in draft.get("education") or []
        if isinstance(e, dict) and isinstance(e.get("field"), str) and e["field"].strip()
    ]
    langs = [
        f"{l.get('language') or ''} · {l.get('level') or ''}".strip(" ·")
        for l in draft.get("languages") or [] if isinstance(l, dict)
    ]
    edu_bullets = [
        b for e in draft.get("education") or [] if isinstance(e, dict)
        for b in e.get("bullets") or [] if isinstance(b, str) and b.strip()
    ]
    out = ""
    if edu_bullets:
        out += f"education bullets: {json.dumps(edu_bullets, ensure_ascii=False)}\n"
    if fields:
        out += f"education fields of study: {json.dumps(fields, ensure_ascii=False)}\n"
    if langs:
        out += f"language rows (name · level): {json.dumps(langs, ensure_ascii=False)}\n"
    return out


_V2_REFINE_NOTE = (
    " Also translate each `education[].field`, each line of `education[].bullets` and each `languages[]` name and level "
    "(translate the words only: keep every level code and qualifier the row states, never "
    "add one it does not state); keep every `role`, `company`, `degree` and `institution` exactly "
    "as it is."
)


def build_cv_language_refinement_prompt(
    previous_draft: dict, feedback: str, source: str = "", posting_terms=()
) -> str:
    """User-turn prompt asking the LLM to rewrite `previous_draft` into the required language.

    ``source`` is the target language name (review_and_refine passes it positionally since
    the ADR-021 amendment); naming it explicitly removes the "required language" ambiguity.
    """
    target = f" ({source})" if source else ""
    return (
        f"Reviewer feedback: {feedback}\n\n"
        + _posting_terms_line(posting_terms)
        + f"Previous draft:\n{json.dumps(previous_draft, ensure_ascii=False, indent=2)}\n\n"
        f"Rewrite the summary, all bullets, and all skills into the required language{target}, "
        "translating in place and preserving every fact."
        + (_V2_REFINE_NOTE if ("education" in previous_draft or "languages" in previous_draft) else "")
        + " Output the corrected CV JSON only."
    )

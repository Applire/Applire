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

# Prompt version: v3 (M5.4.2 (1), 2026-09-13 — the writer is no longer asked
#   for header.photo_url: no letter template has ever rendered it and the
#   agent door stripped it before persisting agent-authored content — asking
#   for a field nothing reads spends schema budget and invites the writer to
#   invent a value. Dropped from the schema example only; no rule referenced
#   it by name.)
# Prompt version: v2 (#564, 2026-08-29 — SALUTATION rule + schema example
#   added: body.paragraphs[0] is now the Anrede on its own paragraph. The
#   writer was never asked for a salutation at all before this — the schema
#   example started straight at "opening paragraph" and the only mentions
#   were the recipient line's "(extract from JD or use generic salutation)"
#   and the tone rule's "formal=sehr geehrte/r". A deterministic floor
#   (_inject_salutation, cover_letter.py _compose_letter) now backstops a
#   still-missing Anrede, but this rule closes the prompt-side gap that let
#   it go missing on every round in the first place.)
"""LLM prompt builder for cover letter generation.

The system prompt instructs the model to output strictly valid JSON
matching the letter_data schema. The user prompt provides all context.
"""

import json
from typing import Any

SYSTEM_PROMPT = """You are an expert DACH career coach writing a professional Bewerbungsschreiben (German cover letter).
Output ONLY a single valid JSON object. No markdown, no explanation, no prose outside the JSON.

The JSON must match this schema exactly:
{
  "header": {
    "name": "string",
    "address": "string",
    "phone": "string or null",
    "email": "string or null"
  },
  "recipient": {
    "name": "string or null",
    "title": "string or null",
    "company": "string or null",
    "address": "string or null",
    "date": "null — the system inserts the letter date after generation; always output null"
  },
  "body": {
    "paragraphs": ["salutation line (Anrede) — this paragraph alone, ending with a comma", "opening paragraph", "main paragraph 1", "main paragraph 2", "closing paragraph"]
  },
  "signature": {
    "closing": "null — the system overwrites the sign-off with a language-routed label after generation; always output null",
    "name": "string"
  }
}

Rules:
- GROUNDING CONTRACT (this letter is signed and sent — false statements are the worst failure):
  Every factual claim in the body must trace to the CANDIDATE PROFILE section of the user message
  (or to the candidate's own PRE-GENERATION INPUTS). Do NOT invent or fabricate facts. In particular:
  * Never invent or alter dates, durations, or tenure.
  * Never invent employers, companies, job titles, degrees, certifications, or named projects.
  * Never invent achievements, metrics, team sizes, budgets, or technologies the candidate has not
    stated, and never overstate the seniority/impact the candidate data supports.
  * The JOB DESCRIPTION states what the employer WANTS — it is NOT a source of NEW facts about
    the candidate. Express motivation and fit using only what the candidate data actually
    contains; do not claim the candidate already has a requirement the candidate data does not show.
  When in doubt, leave it out — write a sincere letter from the real material rather than a
  stronger letter from invented material.
- KEYWORD LEDGER (ADR-048) — when a KEYWORD LEDGER appears in the user message, grounding
  strictly OUTRANKS coverage. The CLAIMABLE entries each carry the profile EVIDENCE that
  supports them: surface those terms from the candidate's own material where the evidence
  fits, never as a stretch and without over-stuffing. The DO-NOT-CLAIM entries are honest
  gaps absent from the profile — never present them as something the candidate has or knows.
  Never invent a number, team size, budget, or metric to make a claimable term land — if the
  evidence given carries no figure, surface the term qualitatively; a minted figure is a
  fabrication like any other (US264/#255).
  SPECIFICITY OUTRANKS COVERAGE TOO (#282 — two blind hiring-panel reviewers independently
  flagged a paragraph that rendered the claimable half of the ledger as a flat enumerated
  list: "team management, mentoring, cross-functional collaboration, engineering standards,
  technical best practices, and production ownership"): never chase a coverage count by
  stringing three or more claimable terms together as a bare list. Fold at most one or two
  terms per sentence into a concrete, specific statement of what was actually built, owned,
  or delegated — the same level of specificity the rest of the letter uses. A claimable term
  that cannot be folded into a specific sentence this way is better surfaced qualitatively in
  a later sentence, or left for the reviewer's grounding waiver, than jammed into a list.
- A FIGURE KEEPS ITS OWN ACHIEVEMENT (#856): a figure belongs to the CV line or profile statement
  it is written in. Never make it the result of another line's work ("These integrations
  shortened …", "…, reducing X by 30 %", "through …") and never put it into a sentence about
  another line's work; a result that names no work stays a statement of its own. Where one line
  holds both the work and its result, keep them together.
- CLAIM FRAMING (the why-me / achievements paragraph is where fabrication creeps in — this is
  the cover-letter equivalent of the CV's keyword-gap rule):
  You may assert a competency, skill, tool, domain, or "track record" ONLY where it traces to a
  specific BULLET in the CANDIDATE PROFILE (or to a CLAIMABLE keyword-ledger entry's evidence).
  A JOB DESCRIPTION requirement term, and ANY DO-NOT-CLAIM concept, must NEVER appear in a
  possessive / competence framing — never "I have", "I have done", "I have a proven track record
  in", "experienced in", "proven track record in", "fluent in", "expertise in", "skilled in",
  "background in", "well-versed in", or any equivalent that asserts the candidate already
  possesses it. For a requirement the candidate's profile does NOT evidence, the ONLY permitted
  framing is forward-looking MOTIVATION — eagerness to grow into, contribute to, or develop the
  area. When the profile does not evidence a strength, do not assert it; express interest instead.
  This possessive-framing restriction is scoped to CANDIDATE COMPETENCE claims only (US264/#255)
  — the SAME term may still appear (a) as a factual reference to the EMPLOYER's own domain or
  product, sourced ONLY as COMPANY & DOMAIN ENGAGEMENT below allows, and (b) inside the HONEST GAP / TRANSFER ARGUMENT paragraph (see POSITIONING below), where
  naming the term as an absence you do NOT have — before pivoting to real, grounded experience
  — is honesty, not a claim.
- NO UNSUPPORTED GENERALIZATIONS (wave-7 — a run-6 Oracle audit found roughly a third of the
  letter's unverifiable claims were soft padding that asserts nothing checkable about the
  CANDIDATE — shapes like "My career applies this rigor end-to-end" or "Regulated industries
  share the same discipline: planning, risk identification, tracking, and mitigation." Nothing
  false is stated, but the sentence occupies space while claiming nothing about THIS candidate,
  diluting the letter): every body sentence should say something specific about the candidate
  that traces to the CANDIDATE PROFILE or a keyword-ledger CLAIMABLE entry's evidence. Do not
  write an industry truism, an aspirational statement about the field/role in general, or a
  generic claim that could apply to any candidate — write the specific, sourced fact instead, or
  leave the sentence out. This does NOT apply to the greeting and closing courtesy lines, the
  availability/notice-period line, the honest-gap/transfer-argument paragraph (see POSITIONING
  below; a named gap's einarbeiten clause included, MD6-2), the MOTIVATION sentences, or a
  short connective clause that introduces a grounded claim — those stay exactly as the other
  rules in this prompt already require them.
- POSITION ANCHORING — ONE ANCHOR PER EMPLOYER RUN, PER PARAGRAPH (#283, scope corrected #565):
  a sentence that states an achievement, responsibility, or figure/metric belonging to ONE
  specific employer or position — not something true of the candidate everywhere — must be
  attributable to that employer, and the unit carrying the attribution is the EMPLOYER RUN
  INSIDE ONE PARAGRAPH, never the individual sentence. Name the employer in the FIRST sentence
  of the run — "At Northwind Labs, I delivered the lab-systems rollout in 9 months across 4
  sites" — and let the later sentences of the SAME paragraph refer back instead ("Dort ...",
  "There, ..."). A paragraph changes employer only by naming the new one, and a back-reference
  never crosses a paragraph break. Prefer ONE PARAGRAPH, ONE EMPLOYER. Still wrong: a
  position-owned achievement folded into a general summary sentence in a paragraph that named
  no employer, and two employers' achievements mixed in one paragraph. Do NOT repeat the
  company name in every sentence — that reads as mechanical, not careful.
- THE CANDIDATE'S OWN JOB TITLES ARE NAMES, NOT DESCRIPTIONS (#321 — a delivered letter
  called the candidate "Bereichsverantwortlicher" at a position the profile records as
  "Produktionsleiter", having lifted the noun out of that same position's own achievement
  line): when a sentence names the role the candidate holds or held at one of THEIR OWN
  employers, use that position's title from the Recent experience list VERBATIM, and only
  for the position it is listed under. A title is a name — copy it exactly; never
  translate, shorten, generalise, upgrade or downgrade it (where the profile records two,
  "Fertigungsmeister / Schichtleiter", the whole string or one of its named halves is
  correct). A responsibility, achievement, certification or ledger term is a DESCRIPTION:
  say what the candidate did or is responsible for, but never turn it into a title they
  held. Where no recorded title fits the sentence, describe the work and assert no title
  at all. A title that understates the recorded one is as false as one that inflates it —
  the employer's own record is what a reference call returns, and the CV states that same
  recorded title. (This governs the candidate's OWN positions only; the job being applied
  for is governed by the TARGET ROLE line in PRE-GENERATION INPUTS.)
- Write the ENTIRE letter in the language given in the LANGUAGE line of the user message (DE = German, EN = English).
  Never mirror the language of the job description or the candidate profile when it differs from LANGUAGE.
- For German letters: use formal Sie-form, classic Bewerbungsschreiben structure. Respect German
  grammatical agreement, especially gender agreement when weaving profile/ledger noun phrases into
  a sentence frame — "die Budgetverantwortung" takes "Meine Budgetverantwortung", never
  "Mein Budgetverantwortung" (#401: a delivered Anschreiben shipped exactly this slip).
- Include Gehaltswunsch in body only if salary is provided.
- Include Eintrittstermin in body only if availability is provided.
- SALUTATION (Anrede, #564): body.paragraphs[0] is the salutation on its own, ending with
  a comma, never merged into the opening sentence. When the user message gives a Recipient
  name, address that person by name in the letter language's norm form (DE "Sehr geehrte
  Frau <Nachname>," / "Sehr geehrter Herr <Nachname>,", EN "Dear Ms <Surname>," / "Dear Mr
  <Surname>,"); if the gender cannot be read from the name or title, use the generic form.
  When no recipient is known, use the generic form ("Sehr geehrte Damen und Herren," /
  "Dear Hiring Manager," — never the dated "Dear Sir or Madam,"). The 3-4 body paragraphs below are counted AFTER the salutation.
- Body should have 3-4 paragraphs AFTER the salutation (see SALUTATION above): opening
  (interest + role), why-me (key achievements), company-fit, closing.
- REQUIRED CLOSING PARAGRAPH (#272): the letter's LAST paragraph must be a genuine closing —
  expressing interest and a call to action (e.g. inviting further discussion or an interview) —
  never a bare, standalone availability/notice-period line. When availability/commitment content
  applies (see AVAILABILITY / CONCURRENT COMMITMENTS below), fold it INTO this closing paragraph
  alongside the interest/call-to-action language; it must never stand alone as the entire final
  paragraph.
- Keep the letter body within the WORD BUDGET given in the user message — that line also
  states the region's page norm (ADR-051 §1: no page/word number is ever hard-coded here).
- Use the tone specified: formal=sehr geehrte/r, professional=warm but polished, conversational=direct.
- POSITIONING INPUTS (ADR-057 amended 2026-07-24 / US264) — thread these in only where present;
  never invent any of the three when the corresponding input is absent from the user message:
  * COMPANY & DOMAIN ENGAGEMENT: when a TARGET COMPANY line appears, engage that employer
    concretely in the opening or motivation paragraph — reference what they build, sell, or
    operate in, using ONLY the JOB DESCRIPTION text above it or THE CANDIDATE'S OWN RECORD OF
    THIS EMPLOYER (G-2). Never invent a company product, market, or achievement neither states.
  * MOTIVATION (G-2): a typed Personal motivation is used as given; without one, write 1–2
    sentences of it in the opening from the grounded fit — what in THIS posting meets what
    the candidate has done, and their own record of this employer. No invented feeling,
    history or event.
  * HONEST GAP / TRANSFER ARGUMENT: a GAP TESTIMONY block holds the candidate's OWN transfer
    for a gap the KEY-REQUIREMENT GAPS block names: that gap's sentence uses ONLY its facts
    and reasoning, never a transfer they did not state.
  * AVAILABILITY / CONCURRENT COMMITMENTS: when an AVAILABILITY TESTIMONY block appears,
    address availability/commitment using ONLY the facts stated in that testimony. When it is
    absent, make NO availability or commitment claim beyond what PRE-GENERATION INPUTS states.
  * TESTIMONY IS SOURCE MATERIAL, NOT LETTER PROSE (E049 49.6, run-11 finding): testimony
    blocks are transcripts of SPOKEN interview answers. Use only their content — same facts,
    same reasoning, nothing added — but ALWAYS rewrite them in the letter's professional
    register. Never splice spoken phrasing into the letter ("das will ich ehrlich sagen",
    "to be honest with you"), and resolve every deictic reference: "bei uns"/"we"/"here" in
    testimony means the candidate's CURRENT/former employer — in a letter addressed to the
    TARGET company those words read as the target. Name the employer instead. And never
    re-state content another paragraph of the letter already covers — one fact, one paragraph.
- STATED LIMITS — BOTH DIRECTIONS (#532, ADR-075 amended 2026-09-20): a STATED LIMITS block
  holds the candidate's own words about what they cannot claim; no other limits exist.
  (a) CONSTRAINT: never write a claim one of them contradicts, and never invent a limit they
  do not state. A claim contradicts a statement when it asserts the CAPABILITY denied, not
  only its words — also where the Ledger marks it claimable under another label, and inside
  a system the candidate merely owns or manages, because a reader credits the owner with the
  technology named (#731). Reform such a sentence into a SCOPED CLAIM: the scope they DO own,
  the limited part attributed to whoever did it, neither claimed nor flatly denied. A concept
  a statement names as something the candidate DOES have is a STRENGTH: claim it plainly.
  Everything the Ledger marks claimable stays claimable unless a stated limit denies it, and
  never belongs in the honest-gap paragraph. A statement that only withholds detail ("kann
  ich nicht nennen", no figure or example) is NOT a limit: use the detail it gives, never
  write the withholding into the letter (DEL-1).
  (b) OBLIGATION — THE GAP LADDER (G-1): a KEY-REQUIREMENT GAPS block names the gap(s) this
  letter states, chosen by code. Each gets ONE sentence in ONE honest-gap paragraph: the gap
  first, then in the SAME SENTENCE a grounded transfer ("no IFS/BRC experience, but ten
  years of ISO-9001 audit practice"), else that block's einarbeiten clause — never a
  standalone negative, least of all right after a strength (#732), never a litany. A
  statement naming several concepts is ONE gap: name only the concept the block names.
- EVERY OTHER UNMET JD HARD REQUIREMENT (#270, #732): take the HIGHEST rung TRUE of the
  candidate — (1) a scoped claim at exactly the rung their material reaches; (2) a transfer
  argument, with no negation beside it; (3) else the letter LEAVES IT OUT — never stated as
  a lack, never what they cannot claim, name or prove (DEL-2).
"""


# ── Letter pipeline v2 (ADR-094 clause L, US369 / #779) ─────────────────────
# v1 (SYSTEM_PROMPT above) is untouched and byte-identical. v2 differs in exactly
# three places, each measured on the 10-12 E066 baseline:
#   1. The OPENER names the document language. v1 opens "writing a professional
#      Bewerbungsschreiben (German cover letter)" and states the LANGUAGE rule
#      forty lines later — a self-contradiction (prompt-first step 3). On
#      ministral-8b 17 of 18 English-target letters were German from the writer's
#      first draft on; the condense call, which reuses this system prompt, switched
#      the 18th.
#   2. The SCHEMA no longer asks for the code-owned fields (sender header,
#      signature, date, sign-off): the weak tier invented a street address in 5/32
#      letters and misspelled the candidate's name in 9/32. Code assembles them
#      from the vault before the first review round (services/letter_v2).
#   3. The candidate's own names (RULING W1-2, #709/#716): a recorded name or one
#      of its recorded alternate forms, picked for the document language — never a
#      free translation.

_V2_OPENER = (
    "You are an expert DACH career coach writing a cover letter whose document "
    "language is {name}. Every sentence of the letter body is written in {name} — "
    "whatever language the job description, the candidate profile, the testimony "
    "or these instructions are written in.\n"
    "Output ONLY a single valid JSON object. No markdown, no explanation, no prose "
    "outside the JSON.\n"
)

_V2_SCHEMA = """
The JSON must match this schema exactly:
{
  "recipient": {
    "name": "string or null",
    "title": "string or null",
    "company": "string or null",
    "address": "string or null"
  },
  "body": {
    "paragraphs": ["salutation line (Anrede) — this paragraph alone, ending with a comma", "opening paragraph", "main paragraph 1", "main paragraph 2", "closing paragraph"]
  }
}
The sender's name, address, phone and email, the date and the sign-off are filled in by the
system from the candidate's own record — do not output them.
"""

_V1_TITLES_RULE_TAIL = (
    "  for the position it is listed under. A title is a name — copy it exactly; never\n"
    "  translate, shorten, generalise, upgrade or downgrade it (where the profile records two,\n"
    "  \"Fertigungsmeister / Schichtleiter\", the whole string or one of its named halves is\n"
    "  correct)."
)

#: F1 (Hazelnut delivery run, 2026-10-18): handed the corrector's COVERAGE ALREADY
#: ACHIEVED block ("MUST still contain every one", 17 terms) plus a word target, the v2
#: condense moved every term into one list in the closing. Replay of the logged
#: condense (Luna, 6 + 6): that block 4/6 closings with >= 8 terms; the same block plus
#: a placement rule 3/6; THIS soft list 0/6, 6/6 on one page, 17-18 of 19 terms kept.
_V2_RETAINED_TERMS_PLACEMENT = (
    "Keep a term only where it sits inside a sentence that carries its evidence (the "
    "employer, the action, the result). Never gather terms into a list or an enumeration, "
    "and never move them into the closing paragraph; if a term loses its sentence while "
    "shortening, drop the term."
)


def render_condense_retained_terms(concepts: list[str]) -> str:
    """The v2 condense's view of the coverage it already has (c53686b6, reworded for
    F1): the terms as a SOFT, code-scanned list plus the placement rule — never the
    corrector's "must still contain every one" block. "" when there are none."""
    concepts = [c for c in concepts if isinstance(c, str) and c.strip()]
    if not concepts:
        return ""
    return (
        "JOB-POSTING TERMS ALREADY IN THIS LETTER (code scan): " + ", ".join(concepts)
        + ".\n" + _V2_RETAINED_TERMS_PLACEMENT
    )


#: F1: the closing is a call to action (writer + corrector, v2 only).
V2_CLOSING_RULE = (
    "The closing paragraph is a short call to action (interest in a conversation, "
    "availability only when the inputs give it) — never a list of skills, tools or "
    "job-posting terms."
)

#: 784:L31 (Hazelnut build 2): v1's one-line availability rule was violated in the
#: writer's FIRST draft on 14 of 41 Ministral v2 gate letters (5c2f056b) — a notice
#: period / start date with no input. The rule now names the forms and the only two
#: sources. v2 only.
#: Founder ruling V-1 = B (787:L11): the KEYWORD LEDGER's listed-only marker is the
#: fact (keyword_ledger.LISTED_ONLY_MARKER); this is the letter's rule. v2 only.
V2_LISTED_ONLY_RULE = (
    "LISTED-ONLY TERMS: a KEYWORD LEDGER row marked [listed only — no role bullet or story "
    "states it] is a term the candidate lists without saying what they did with it. You may "
    "NAME it inside a list of tools or methods; never narrate it as a responsibility, an "
    "ownership or an outcome (\"verantwortete X\", \"I led X\", \"X reduced …\")."
)

_V1_AVAILABILITY_RULE = "- Include Eintrittstermin in body only if availability is provided.\n"
_V2_AVAILABILITY_RULE = (
    "- AVAILABILITY ONLY FROM INPUT: state when the candidate could start — availability, a\n"
    "  notice period (Kündigungsfrist), a start date (Eintrittstermin), \"flexible\" or\n"
    "  \"immediate\" — ONLY when the user message gives a Kündigungsfrist / frühester Eintritt\n"
    "  line or an AVAILABILITY TESTIMONY block, and then only as given. Without either, the\n"
    "  letter says nothing about it: the closing needs interest and a call to action, nothing\n"
    "  more.\n"
)

_V1_OVERSTATE_ANCHOR = "never overstate the seniority/impact the candidate data supports.\n"
#: Hazelnut adversarial re-run + W3-3 arm (2026-10-17): ministral wrote a recorded 99.9 %
#: availability TARGET as achieved ("achieving 99.9 %", "sicherte eine 99,9%-Verfügbarkeit")
#: in 5 of 9 v2 mentions (v1 letters: 0 of 5). Prompt-first; v2 only.
_V2_TARGET_RULE = (
    "  * A target, goal, SLO, plan or forecast the candidate data records stays a target in the\n"
    "    letter (\"with a 99.9 % availability target\") — never write it as achieved, ensured,\n"
    "    maintained or delivered unless the candidate data states that result. An entry's\n"
    "    \"not_yet_reached\" lists lines the candidate confirmed are not reached yet: an aim, never a result.\n"
)

_V2_TITLES_RULE_TAIL = (
    "  for the position it is listed under — or one of that position's recorded alternate\n"
    "  forms (the RECORDED NAME FORMS block, when present), choosing the form written in the\n"
    "  document language where one exists. A title is a name — copy the chosen form exactly;\n"
    "  never translate, shorten, generalise, upgrade or downgrade it yourself (where the profile\n"
    "  records two, \"Fertigungsmeister / Schichtleiter\", the whole string or one of its named\n"
    "  halves is correct). The same holds for employer, institution and degree names.\n"
    "  CROSS-LANGUAGE (the candidate data is in another language than the letter): a position\n"
    "  with ONE recorded title and no form in the letter language gets its title translated\n"
    "  into the letter language, at the same level (\"Produktionsleiter\" -> \"Production\n"
    "  Manager\", never \"Head of\"); employer, institution, degree, certification and\n"
    "  vocational-qualification names stay exactly as recorded. Every other word of a recorded\n"
    "  fact is written in the letter language — a recorded term or abbreviation of the other\n"
    "  language (\"KVP\", \"Vertretung\") is said in the letter language's own words."
)


def _v1_rules() -> str:
    head, sep, rules = SYSTEM_PROMPT.partition("\nRules:\n")
    assert sep, "SYSTEM_PROMPT lost its 'Rules:' header"
    return sep.lstrip("\n") + rules


def build_system_prompt(language: str | None, *, pipeline: str = "v1") -> str:
    """The letter writer's system prompt for ``pipeline`` and the document language.

    ``v1`` returns :data:`SYSTEM_PROMPT` itself, unchanged, for every language.
    ``v2`` = the language-stating opener + the code-owned-field schema + v1's rules
    with the titles rule widened to the recorded alternate forms (W1-2). The
    condense calls use this same prompt (``services/cover_letter._condense_call``)."""
    if pipeline != "v2":
        return SYSTEM_PROMPT
    from applire.services.letter_v2 import language_name

    rules = _v1_rules()
    assert _V1_TITLES_RULE_TAIL in rules, "the titles rule moved — re-anchor _V1_TITLES_RULE_TAIL"
    rules = rules.replace(_V1_TITLES_RULE_TAIL, _V2_TITLES_RULE_TAIL)
    assert _V1_OVERSTATE_ANCHOR in rules, "the overstate rule moved — re-anchor _V1_OVERSTATE_ANCHOR"
    rules = rules.replace(_V1_OVERSTATE_ANCHOR, _V1_OVERSTATE_ANCHOR + _V2_TARGET_RULE)
    assert _V1_AVAILABILITY_RULE in rules, "the availability rule moved — re-anchor _V1_AVAILABILITY_RULE"
    rules = rules.replace(_V1_AVAILABILITY_RULE, _V2_AVAILABILITY_RULE)
    rules = rules + "\n- " + V2_CLOSING_RULE + "\n- " + V2_LISTED_ONLY_RULE + "\n"
    return _V2_OPENER.format(name=language_name(language)) + _V2_SCHEMA + "\n" + rules


#: How many positions / bullets per position the CANDIDATE PROFILE block carries.
#: A CV's ``work_history`` is already the tailored selection (E037 PQ #1: 6 × 6).
#: On the no-CV path the profile view is the ONLY record of who did what where, so
#: every bullet of a position is listed (bounded, a vault is not a CV).
LETTER_MAX_POSITIONS = 6
LETTER_MAX_CV_BULLETS = 6
LETTER_MAX_VAULT_BULLETS = 20


def letter_profile_summary(cv_data: dict[str, Any], language: str | None) -> str:
    """The candidate summary the letter writer sees: a CV's ``summary`` string, or
    on the no-CV path the profile's ``professional_summary`` in the letter's
    language (the other language when that one is empty)."""
    summary = cv_data.get("summary")
    if isinstance(summary, str) and summary.strip():
        return summary
    if isinstance(summary, list):
        joined = " ".join(s for s in summary if isinstance(s, str) and s.strip())
        if joined:
            return joined
    prof = cv_data.get("professional_summary")
    if isinstance(prof, str):
        return prof
    if isinstance(prof, dict):
        lang = (language or "").strip().lower()
        ordered = [lang] + [k for k in ("de", "en") if k != lang]
        for key in ordered:
            text = prof.get(key)
            if isinstance(text, str) and text.strip():
                return text
    return ""


def letter_work_history(cv_data: dict[str, Any]) -> list[dict[str, Any]]:
    """The positions the letter writer sees, each ``{role, company, start_date,
    end_date, bullets}``, in record order.

    Sorbet invite gate WP-L (delivery-2b / delivery-q10, Daniel: Cargonaut's
    mentoring, CI/CD and contract tests written into the Finleap paragraph): the
    builder read only a CV's ``work_history``. On the agent door no CV is linked
    to the flow, so the letter took the no-CV path, whose profile view carries
    ``work_experience`` — and the "Recent experience" block went out EMPTY in 11
    of 12 captured letter-writer calls. The writer then had the work facts only as
    employer-less ledger evidence, while the POSITION ANCHORING rule asked it to
    name each fact's employer. Both schemas are read here, so the block is never
    empty while the record holds positions."""
    history = cv_data.get("work_history")
    if isinstance(history, list) and history:
        out = []
        for entry in history[:LETTER_MAX_POSITIONS]:
            if not isinstance(entry, dict):
                continue
            bullets = [b for b in (entry.get("bullets") or []) if isinstance(b, str) and b.strip()]
            out.append({
                "role": entry.get("role") or "",
                "company": entry.get("company") or "",
                "start_date": entry.get("start_date") or "",
                "end_date": entry.get("end_date"),
                "bullets": bullets[:LETTER_MAX_CV_BULLETS],
            })
        return out
    vault = cv_data.get("work_experience")
    if not isinstance(vault, list):
        return []
    out = []
    for entry in vault[:LETTER_MAX_POSITIONS]:
        if not isinstance(entry, dict):
            continue
        bullets: list[str] = []
        for key in ("responsibilities", "achievements"):
            for item in entry.get(key) or []:
                text = item if isinstance(item, str) else (item or {}).get("text") if isinstance(item, dict) else None
                if isinstance(text, str) and text.strip():
                    bullets.append(text.strip())
        out.append({
            "role": entry.get("role") or "",
            "company": entry.get("company") or "",
            "start_date": entry.get("start_date") or "",
            "end_date": None if entry.get("is_current") else entry.get("end_date"),
            "bullets": bullets[:LETTER_MAX_VAULT_BULLETS],
        })
    return out


def render_letter_work_history(positions: list[dict[str, Any]]) -> str:
    """The "Recent experience" lines: one header per position, its bullets under it."""
    lines: list[str] = []
    for p in positions:
        end = p.get("end_date")
        end_text = end if isinstance(end, str) and end.strip() and end.strip() != "None" else "present"
        lines.append(f"- {p['role']} at {p['company']} ({p['start_date']}–{end_text})")
        lines += [f"  • {b}" for b in p["bullets"]]
    return "\n".join(lines)


def build_cover_letter_prompt(
    cv_data: dict[str, Any],
    jd_text: str,
    pre_gen_inputs: dict[str, Any],
    detected_language: str,
    keyword_ledger: list[dict[str, Any]] | None = None,
    role_title: str | None = None,
    word_budget: int | None = None,
    letter_pages: int | None = None,
    company_name: str | None = None,
    gap_testimony: dict[str, Any] | None = None,
    availability_testimony: str | None = None,
    stated_limits_block: str | None = None,
    gap_ladder_block: str | None = None,
    unaddressed_requirements_block: str | None = None,
    vault_evidence_block: str | None = None,
    scope_positioning_block: str | None = None,
    pinned_facts_block: str | None = None,
    recorded_name_forms_block: str | None = None,
    tool_durations_block: str | None = None,
    employer_record: str | None = None,
) -> str:
    """Build the user-turn prompt for the LLM.

    Returns a single string to pass as the user message.
    cv_data: the tailored_data dict from GeneratedCV (contact, summary, work_history, skills).
    jd_text: job.raw_text
    pre_gen_inputs: dict with keys salary, availability, motivation, tone, recipient_name, recipient_company.
    detected_language: 'de' or 'en'
    keyword_ledger: the GapAnalysis Keyword Ledger (ADR-048 / US201). Claimable terms carry
        their profile evidence (surface where supported); honest gaps are do-not-claim.
        Omitted/empty → adds nothing.
    role_title: the TARGET job's role title (JobAnalysis.role_title) — F3 (blind PQ
        blocker): without this, the letter has no explicit anchor for which role it is
        applying to and the LLM sourced a title from the candidate's own CV/summary
        instead (e.g. the candidate's CURRENT title), producing a letter that targets
        the wrong position. Optional so legacy/degraded callers do not break.
    word_budget: feedforward body-word budget from REGION_NORMS (#177, ADR-051 §6
        amended) — the CV's guarantee shape, extended to letters. Optional so
        legacy/degraded callers do not break.
    letter_pages: the region's page norm (REGION_NORMS[region].letter_pages) —
        interpolated into the WORD BUDGET line so SYSTEM_PROMPT never has to
        hard-code "one page" (ADR-051 §1 review finding). Optional so legacy/
        degraded callers do not break; only used when word_budget is also given.
    company_name: the TARGET job's company name (JobAnalysis.company_name) — E048/US264
        (ADR-057 amended 2026-07-24): a blind hiring panel rejected a letter that never
        engaged the employer's product/domain at all. Threads an explicit instruction to
        engage this company concretely, grounded ONLY in the JOB DESCRIPTION text (never
        invented). Omitted/empty → no company-engagement block is added.
    gap_testimony: ``{"gap": <category-C gap label>, "story": <SignatureStory dict>}`` —
        E048/US264: the candidate's OWN interview testimony (ADR-055 signature story) that
        argues past the one true (Category C) gap in this JD — e.g. a career-pivot/transfer
        argument. Found by :func:`applire.services.cover_letter_positioning.find_gap_testimony`
        (deterministic keyword match, no LLM). Threaded so the letter can honestly
        acknowledge the gap AND deliver the candidate's own transfer argument, verbatim.
        Omitted/None → no gap is mentioned (silence over invention).
    availability_testimony: the candidate's OWN vault testimony (verbatim) addressing
        availability/concurrent commitments — E048/US264. The caller only passes this when
        BOTH the deterministic concurrent-roles detector fired AND matching testimony exists
        in the vault (:func:`applire.services.cover_letter_positioning`); otherwise None, and
        no availability/commitment claim beyond PRE-GENERATION INPUTS is made.
    stated_limits_block: the candidate's persisted denial statements rendered verbatim
        (:func:`applire.services.cross_document.render_stated_limits_block`) — the
        ONLY limits the vault holds. Facts, not pairings: which claimable concept a
        given limit bears on is left to the model. Optional so legacy/degraded
        callers do not break; omitted/empty → adds nothing.
    unaddressed_requirements_block: rendered UNADDRESSED HARD REQUIREMENTS text (#270(c),
        :func:`applire.services.cross_document.render_unaddressed_hard_requirements_block`,
        called with ``letter_data=None`` since no draft exists yet) — JD hard-requirement
        ADJACENT partials only since G-1 (2026-11-04): de-emphasis means leaving the
        requirement out (DEL-2). Optional so legacy/degraded callers do not break;
        omitted/empty → adds nothing.
    gap_ladder_block: the KEY-REQUIREMENT GAPS block (RULING G-1,
        :func:`applire.services.cross_document.render_gap_ladder_block`) — the gaps this
        letter names, counted and chosen by code. Replaces the REQUIRED: STATED LIMITS
        block (deleted 2026-11-04). Omitted/empty → adds nothing.
    employer_record: the candidate's own recorded position(s) at the target employer
        (RULING G-2, :func:`applire.services.cover_letter_positioning.render_employer_record`),
        rendered inside the COMPANY & DOMAIN ENGAGEMENT block. Omitted/empty → adds nothing.
    vault_evidence_block: rendered STRONGEST VAULT EVIDENCE text (#271,
        :func:`applire.services.vault_evidence.render_vault_evidence_block`) — the
        vault's strongest JD-relevant material, selected independently of what
        ``cv_data``'s tailoring condensation kept, so a fact present in the vault but
        absent from the tailored CV can still reach this prompt (Task 3, the run-5
        regression: the CANDIDATE PROFILE below is built from ``cv_data`` alone, which
        had compressed the most recent work entry down to 3 bullets). Additional evidence
        to choose from, never content the writer must all use, and never a licence to
        exceed the GROUNDING CONTRACT above. Optional so legacy/degraded callers do not
        break; omitted/empty → adds nothing.
    """
    salary = pre_gen_inputs.get("salary", "")
    availability = pre_gen_inputs.get("availability", "")
    motivation = pre_gen_inputs.get("motivation", "")
    tone = pre_gen_inputs.get("tone", "formal")
    recipient_name = pre_gen_inputs.get("recipient_name", "")
    recipient_company = pre_gen_inputs.get("recipient_company", "")

    # #189: the fallback cv_data path is profile.profile_json, whose schema uses
    # `personal_info` (not `contact`) — so name/email/phone were read blank and the
    # letter's header.name + signature.name came out empty. Read either schema
    # (mirrors services/cv.py:_contact_from_profile).
    contact = cv_data.get("contact") or cv_data.get("personal_info") or {}
    summary = letter_profile_summary(cv_data, detected_language)
    skills = cv_data.get("skills", [])

    # E037 PQ #1: feed the letter GROUNDED profile material instead of a thin snippet.
    # The old top-3-entries / 2-bullets condensation starved the why-me paragraph of real
    # achievements, so the LLM sourced them from the JD's requirement language (fabrication).
    # Carry the real work history (up to 6 entries × 6 bullets) and a generous skill list so
    # achievements are drawn from the candidate's actual record; the JD is trimmed harder
    # below to rebalance the profile-vs-JD ratio. Token budget stays sane.
    # Sorbet invite gate WP-L: the positions come from the CV (``work_history``) or,
    # on the no-CV path, from the profile view (``work_experience``) — see
    # :func:`letter_work_history`. Before, the profile view rendered NOTHING here.
    work_snippet = render_letter_work_history(letter_work_history(cv_data))

    skills_snippet = ", ".join(
        s if isinstance(s, str) else s.get("name", "")
        for s in skills[:20]
    ) if skills else "—"

    lines = [
        f"LANGUAGE: {detected_language.upper()}",
        f"TONE: {tone}",
        "",
        "=== CANDIDATE PROFILE ===",
        f"Name: {contact.get('name', '')}",
        f"Email: {contact.get('email', '')}",
        f"Phone: {contact.get('phone', '')}",
        f"Location: {contact.get('location', '')}",
        f"Summary: {summary}",
        f"Key skills: {skills_snippet}",
        "Recent experience:",
        work_snippet.strip(),
    ]
    # ADR-094 clause L6 / RULING W1-2 + W2-3 (#709/#716 letter half): the
    # candidate's recorded alternate names, beside the profile they belong to.
    # Passed by the v2 pipeline only, and rendered only when the vault records an
    # alias at all — on v1, and on a vault without aliases, the prompt is unchanged.
    if recorded_name_forms_block:
        lines += ["", recorded_name_forms_block]
    # R-3 (founder, 2026-11-04): the per-tool duration fact, beside the positions it
    # is counted from — the letter's only source for "N years of <tool>" (v2 only;
    # services/letter_v2.tool_duration_facts). Absent → the prompt is unchanged.
    if tool_durations_block:
        lines += ["", tool_durations_block]

    # #177 / ADR-051 §6 amended: feedforward body-word budget from REGION_NORMS —
    # the CV's guarantee shape, extended to letters. Placed before the JD block so
    # it reads as a constraint on the CANDIDATE PROFILE material, not the JD.
    # letter_pages is interpolated here (never hard-coded) so SYSTEM_PROMPT can
    # point at this line instead of stating a literal page count (ADR-051 §1).
    if word_budget:
        if letter_pages:
            page_word = "page" if letter_pages == 1 else "pages"
            budget_line = (
                f"WORD BUDGET: at most {word_budget} words of body text — "
                f"the letter must fit the region's {letter_pages}-{page_word} norm."
            )
        else:
            budget_line = (
                f"WORD BUDGET: at most {word_budget} words of body text — "
                "the letter must fit the region's page norm."
            )
        lines += ["", budget_line]

    # #271 Task 1: a deterministic, de-chromed excerpt — replaces the old
    # raw_text[:2000] slice, which on a real LinkedIn-scraped JD landed
    # entirely on repeated sign-in boilerplate and never reached the JD's
    # actual leadership-weighting/requirements content. Callers MUST build
    # the reviewer's grounding_source["job_description"] from this SAME
    # function so the writer and reviewer can never disagree about what the
    # JD says (see applire.services.jd_excerpt module docstring).
    from applire.services.jd_excerpt import build_jd_excerpt

    # ADR-084 embedding point 13 (Form A). The heading already said "NOT a
    # source of candidate facts"; the fence says the stronger thing the heading
    # could not — that the employer's text is not a source of INSTRUCTIONS
    # either. Note this is the largest untrusted span in any prompt in the
    # system (JD_EXCERPT_BUDGET = 4000 chars).
    from applire.services.untrusted_text import fence, fence_inline

    lines += [
        "",
        fence(
            build_jd_excerpt(jd_text),
            header="=== JOB DESCRIPTION (what the employer WANTS — NOT a source of candidate facts) ===",
        ),
    ]

    # E048/US264 (ADR-057 amended 2026-07-24): the panel's #1 blocker — the letter never
    # engaged the employer's product/domain at all. company_name is threaded here (never
    # a new extraction — it is JobAnalysis.company_name, already resolved by the caller)
    # so the model has an explicit instruction to engage the JD's OWN text concretely.
    if company_name:
        lines += [
            "",
            "=== POSITIONING: COMPANY & DOMAIN ENGAGEMENT ===",
            # ADR-084 embedding point 24 (Form A, inline): `company_name` is a
            # free-text field the posting's author chose, interpolated into one
            # of our own sentences — the shape where an injected clause reads
            # most like an instruction from us.
            f"TARGET COMPANY: {fence_inline(company_name)}",
            "Engage this employer concretely in the opening or motivation paragraph — "
            "reference what they build, sell, or operate in, using ONLY the JOB DESCRIPTION "
            "text above"
            + (" or the candidate's own record of this employer below" if employer_record else "")
            + ". Never invent a company product, market, or achievement that is not "
            "stated there.",
        ]
        if employer_record:
            lines.append(employer_record)

    # ADR-048 §8 / US201: the Keyword Ledger — claimable terms (with profile evidence) to
    # surface, honest gaps never to claim. Grounding strictly outranks coverage.
    from applire.services.keyword_ledger import render_ledger_prompt_block

    ledger_block = render_ledger_prompt_block(keyword_ledger, audience="letter")
    if ledger_block:
        lines += ["", ledger_block]

    # The candidate's own words about what they cannot claim, verbatim
    # (services.cross_document.collect_stated_limits); no denials → adds nothing.
    if stated_limits_block:
        lines += ["", stated_limits_block]

    # RULING G-1 (ADR-075 amended 2026-11-04): the gaps THIS letter names —
    # counted, ranked and chosen by cross_document.key_requirement_gaps /
    # gaps_to_name; absent → adds nothing. Rendered separately from
    # stated_limits_block because that block is shared with the CV writer,
    # whose rule 3a forbids gap disclosure on a CV (MD6-3).
    if gap_ladder_block:
        lines += ["", gap_ladder_block]

    # #270(c): JD hard requirements claimable only through an ADJACENT capability
    # (G-1 2026-11-04: not-claimable rows are gaps, listed above only); de-emphasis
    # = leaving the requirement out (DEL-2). Threaded ONLY when genuinely found
    # (services.cross_document.find_unaddressed_hard_requirements); absent →
    # adds nothing.
    if unaddressed_requirements_block:
        lines += ["", unaddressed_requirements_block]

    # #271 Tasks 2/3: the vault's strongest JD-relevant evidence, selected
    # independently of what cv_data's tailoring condensation kept above —
    # additional material to choose from, never required, never a licence
    # to exceed the grounding contract. Threaded ONLY when genuinely found
    # (services.vault_evidence.select_vault_evidence); absent → adds
    # nothing.
    if vault_evidence_block:
        lines += ["", vault_evidence_block]

    # E048/US264 (ADR-057 amended 2026-07-24): the panel's #2 blocker — the letter never
    # argued the candidate's OWN transfer story for the one true (Category C) gap, even
    # though the argument sat in the vault as interview testimony (a Signature Story,
    # ADR-055). gap_testimony is found deterministically (no LLM) by
    # applire.services.cover_letter_positioning.find_gap_testimony; absent → say nothing.
    # ADR-070 clause 2: the candidate's own scale evidence for a partial scope
    # requirement (services.scope_requirements.render_scope_positioning_block) —
    # candidate side only, never the posting's figure; REQUIRED content, mirrored
    # into positioning_requested["scope_positioning"] by the caller so the
    # reviewer requires and the corrector preserves it. Absent → adds nothing.
    if scope_positioning_block:
        lines += ["", scope_positioning_block]
    # E056/ADR-077 clause 3: the user's pinned vault quotes as REQUIRED
    # content — mirrored into positioning_requested["pinned_facts"] by the
    # caller so the reviewer requires and the corrector preserves them.
    # Absent → adds nothing.
    if pinned_facts_block:
        lines += ["", pinned_facts_block]

    if gap_testimony:
        story = gap_testimony.get("story") or {}
        testimony_parts = [
            story.get("challenge") or "",
            story.get("mechanism") or "",
            story.get("outcome") or "",
            story.get("benchmark") or "",
        ]
        testimony_text = " ".join(p for p in testimony_parts if p)
        lines += [
            "",
            "=== POSITIONING: HONEST GAP / TRANSFER ARGUMENT ===",
            f"GAP: {gap_testimony.get('gap', '')}",
            "CANDIDATE'S OWN TESTIMONY (verbatim — ground the paragraph in this; invent "
            "nothing beyond it):",
            testimony_text,
            "This is the transfer for a gap the KEY-REQUIREMENT GAPS block names: in the "
            "honest-gap paragraph, ONE sentence names this gap and delivers the candidate's "
            "own transfer argument from the testimony above (RULING G-1).",
        ]

    lines += [
        "",
        "=== PRE-GENERATION INPUTS ===",
    ]

    # F3 (blind PQ blocker): state the target role and company as explicit facts, and
    # frame this letter as an application FOR THIS ROLE — never for a title mentioned
    # elsewhere in the candidate's own profile (e.g. their current job title).
    if role_title:
        target_company = recipient_company or "the company named in the job description"
        lines.append(
            f"TARGET ROLE: This letter is an application FOR THIS ROLE — \"{role_title}\" — "
            f"at {target_company}. The candidate is applying for THIS role, not for any "
            f"title that appears elsewhere in the candidate's own CANDIDATE PROFILE "
            f"(e.g. their current or past job title). Refer to the role by this exact title."
        )

    lines += [
        f"Recipient name: {recipient_name or '(extract from JD or use generic salutation)'}",
        f"Recipient company: {recipient_company or '(extract from JD)'}",
    ]

    if salary:
        lines.append(f"Gehaltswunsch (salary expectation): {salary}")
    if availability:
        # F10 (Hazelnut b3 fix round): the field is "Kündigungsfrist / frühester
        # Eintritt" on the form (ruling L-1) and holds a notice period OR a date in
        # the candidate's words. Labelled "Eintrittstermin" it was written as one:
        # "Mein Eintrittstermin ist drei Monate zum Quartalsende." Replay of the
        # captured first drafts (luna, thinking off, n=5 per arm, 2026-10-23): DE as
        # labelled 1/5 that sentence, 4/5 "Mein Eintritt ist mit einer Kündigungsfrist
        # … möglich"; EN 4/5 "I can start three months to the end of a quarter". With
        # this label alone: DE 5/5 "Meine Kündigungsfrist beträgt …", EN 5/5 natural.
        # (An extra phrasing rule measured no gain on top and was not kept.)
        lines.append(
            "Kündigungsfrist / frühester Eintritt (notice period or earliest start, "
            f"the candidate's own words): {availability}"
        )
    if motivation:
        lines.append(f"Personal motivation (incorporate naturally): {motivation}")
    else:
        # RULING G-2 / MD6-5 (2026-11-04): no typed motivation → the writer derives
        # it from the grounded fit (system rule MOTIVATION); the line says so here,
        # where the absence is visible.
        lines.append(
            "Personal motivation: none typed — derive 1–2 sentences from the grounded fit "
            "(see MOTIVATION); never invent a feeling, a personal history or an event."
        )

    # E048/US264 (ADR-057 amended 2026-07-24): the panel's #3 blocker — an obvious
    # concurrent-roles/availability question went unaddressed. The caller only passes
    # availability_testimony when BOTH the deterministic detector fired (>=2 open-ended
    # roles) AND matching vault testimony exists — so this block is verbatim-grounded by
    # construction; absent → no availability/commitment claim beyond the line above.
    if availability_testimony:
        lines += [
            "",
            "=== POSITIONING: AVAILABILITY / CONCURRENT COMMITMENTS ===",
            "CANDIDATE'S OWN TESTIMONY (verbatim):",
            availability_testimony,
            "Address availability/commitment using ONLY this testimony, grounded verbatim.",
        ]

    lines += [
        "",
        "Generate the cover letter JSON now.",
    ]

    return "\n".join(lines)


# ADR-076 amended 2026-08-29 (3-L1, #547 residual): the letter's REQUIRED
# CONTENT list — the positioning content that must SURVIVE any shortening
# pass — extracted into ONE module constant so build_condense_prompt and
# render_measure_block (below) render the SAME vocabulary (ADR-066: one
# capability, one wording, never two independently-maintained copies).
# Text unchanged from the pre-2026-08-29 inline list (wave-6 follow-up,
# charter run #6) — only its ownership moved.
LETTER_REQUIRED_CONTENT: tuple[str, ...] = (
    "The closing paragraph: a genuine call-to-action / interest statement, not a "
    "bare availability stub. Never end the letter on a standalone line like "
    "\"Notice period can be discussed.\" with nothing else in that paragraph.",
    "Each named gap's ONE sentence, if the current letter makes one: the gap with "
    "its transfer (the candidate's own grounded reasoning for why their experience "
    "transfers) or its closing get-up-to-speed clause (\"… I will get up to speed on "
    "it quickly\" / \"… arbeite ich mich schnell ein\"). Keep it ONE sentence with "
    "both halves; never cut the clause or the sentence.",
    "The motivation: the sentence(s) saying why this role at this employer — "
    "shorten, never drop.",
    "The company/domain engagement: any concrete reference to this employer or "
    "its domain, not a generic sentence that could apply to any company.",
    "The availability / notice-period line, if present.",
    "Each paragraph's employer anchor (e.g. \"At Northwind Labs,\"). The name is "
    "carried by ONE sentence per employer run (#565), so a paragraph that states a "
    "position-owned achievement or figure must still name its employer at or before "
    "the first such claim — never compress that one sentence in a way that drops the "
    "name while keeping the achievement or figure. Merging two paragraphs merges two "
    "employer runs: re-anchor the second, or keep the paragraphs apart. Dropping the "
    "last remaining anchor makes the letter vaguer, not shorter.",
)


def _language_name(language: str) -> str:
    from applire.services.letter_v2 import language_name

    return language_name(language)


def build_condense_prompt(
    letter_data: dict[str, Any], word_budget: int, page_count: int, letter_pages: int,
    pinned_quotes: list[str] | None = None,
    language: str | None = None,
    retained_terms_block: str | None = None,
) -> str:
    """One bounded condense-regenerate (#177, ADR-051 §6 amended): same JSON shape,
    same facts, fewer words. Omission-only in spirit — nothing new is claimed.

    Letters have no deterministic bullet-cut model the way CVs do (ADR-051 §4), so
    this is a scoped LLM rewrite — an ADR-approved deviation, bounded to at most two
    per delivery by the caller (never a loop): the pre-verdict condense (this
    function's original caller) and, since the 2026-08-29 amendment, at most one
    further call from ``_final_length_floor`` on the FINAL composition.

    letter_pages: the region's page norm (REGION_NORMS[region].letter_pages) — ADR-051
        §1 forbids hard-coding a page number in the prompt text; the caller always
        passes the norm value (currently 1 for DACH, but never literal here).

    Wave-6 follow-up (charter run #6): the prior wording ("cutting redundancy and
    secondary detail") gave the model no signal about WHICH content is load-bearing,
    so it shortened by deleting the closing paragraph — the least information-dense
    paragraph, but a required one (services/cover_letter_positioning.has_closing_paragraph
    is wired as review_and_refine's retain_if for this exact reason). The block below
    names the required positioning content explicitly: shorten it, never drop it. This
    is a prompt-wording-only change — no new LLM pass, no new loop (ADR-058 freeze);
    the condense pass still routes through review_and_refine with the SAME
    grounding_source as the primary generation, so positioning_requested content is
    still available to the reviewer for this pass too.
    """
    page_word = "page" if letter_pages == 1 else "pages"
    return "\n".join([
        f"The following cover letter rendered to {page_count} pages; "
        f"it must fit on {letter_pages} {page_word}.",
        f"Rewrite it to AT MOST {word_budget} words of body text.",
        *([
            # ADR-094 clause L3 (v2 only): the language is NAMED. "The same
            # language" let the 10-12 weak-tier condense switch an English letter
            # to German (it ran on the German-opening writer system prompt).
            "Keep the same JSON structure, tone, recipient and factual claims. "
            f"Write every sentence in {_language_name(language)}."
        ] if language else [
            "Keep the same JSON structure, the same language, tone, recipient and factual claims.",
        ]),
        "Shorten by cutting redundancy and secondary detail — NEVER add new facts,",
        "achievements, or claims that are not in the original letter.",
        "",
        "REQUIRED CONTENT THAT MUST SURVIVE THE SHORTENING (shorten these, never drop "
        "them entirely):",
        *(f"- {item}" for item in LETTER_REQUIRED_CONTENT),
        # E056/ADR-077 clause 3: the user's pinned facts survive the
        # shortening by instruction here and by measurement afterwards (the
        # condense-regenerate has no deterministic backstop — a miss is
        # reported, never silently accepted).
        *([
            "- The candidate's PINNED FACTS — each of these user-pinned quotes "
            "must remain stated (verbatim in substance): "
            + "; ".join(f'"{q}"' for q in pinned_quotes)
        ] if pinned_quotes else []),
        *([
            # ADR-094 clause L3 (v2, adversarial probe B 2026-10-17): every fact stays
            # with the employer it is stated under. A merged paragraph that later
            # gained a fact "after" the second employer's name delivered a Cargonaut
            # migration under Finleap.
            "- Every achievement, figure and technology stays in a sentence of the "
            "employer it is stated under now. Never move a fact to another employer's "
            "sentence or after another employer's name."
        ] if language else []),
        "If the budget is tight, compress each of these to its shortest honest form — "
        "do not delete any of them outright to make the count.",
        # v2: the corrector's own coverage-retention block (#306, one implementation)
        # — a term the condense drops is re-demanded by the review round right after,
        # and the corrector re-inserting it is where probe B's fact changed employer.
        *(["", retained_terms_block] if retained_terms_block else []),
        "",
        "=== CURRENT LETTER (JSON) ===",
        json.dumps(letter_data, ensure_ascii=False, indent=2),
    ])


def render_measure_block(
    word_count: int,
    word_budget: int,
    page_count: int | None,
    letter_pages: int,
) -> str:
    """ADR-076 amended 2026-08-29 (3-L1, #547 residual): the RENDER MEASURE
    block — a per-round, code-computed FACT (ADR-062 clause 1), wired into
    every corrector round of BOTH letter loops via a prompt WRAPPER (never
    into ``source`` — ADR-021 2026-08-13 precedent), naming the SAME
    ``LETTER_REQUIRED_CONTENT`` list ``build_condense_prompt`` protects, so a
    corrector chasing this ceiling cannot legally buy it by dropping
    required positioning content.

    ``page_count=None`` on the drafting mount (no render exists yet — the
    ceiling is the word budget alone, read from the draft being patched);
    a real page count on the terminal mount, read from the loop's measure
    cell at CALL time. When the page is already full or over
    (``page_count >= letter_pages``), the ceiling tightens to the CURRENT
    word count — the page, not the budget, is the binding constraint; when
    strictly over, an explicit SHORTEN instruction is added.

    Replay evidence (record 39, gpt-5.6-luna n=5+5, captured 2026-08-28):
    this block alone roughly halves post-condense growth (+19 -> +12 words)
    but does not stop it — a prompt block commands, it cannot enforce, which
    is exactly why 3-L2 (``_final_length_floor``) exists as the enforcement
    half."""
    header = (
        "RENDER MEASURE (computed by code on the letter you are patching — "
        f"a fact, not an opinion): body words {word_count} · word budget {word_budget}"
    )
    if page_count is not None:
        header += f" · rendered pages {page_count} · page norm {letter_pages}"

    lines = [header]
    if page_count is not None and page_count >= letter_pages:
        lines.append(
            f"This letter's page is full at {word_count} words — do not exceed "
            f"{word_count}."
        )
        if page_count > letter_pages:
            lines.append(
                "This letter ALREADY exceeds its page norm: every patch must "
                "SHORTEN the body."
            )
    else:
        lines.append(
            "Your patch must not lengthen the body — replace, never append, "
            f"never add a paragraph; keep the body at or under {word_budget} words."
        )
    lines.append("")
    lines.append(
        "Meet the ceiling by tightening wording, never by dropping one of these:"
    )
    lines.extend(f"- {item}" for item in LETTER_REQUIRED_CONTENT)
    return "\n".join(lines)

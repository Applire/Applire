# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The removal rewrite behind *Take it out for me* (ADR-090 cl. 3, WP-B).

One single-turn call per passage — a CV section, or one cover-letter paragraph —
that removes the flagged wording and changes nothing else. Called only from
``services/review_rewrite.py``.

**Why this is its own prompt and not ``rewrite_section``'s** (``prompts/cv_assist.py``,
US089), decided under ``applire-prompt-first`` (2026-09-23):

* *Step 1 — does any rule ask for it?* ``ASSIST_REWRITE_SYSTEM_PROMPT`` asks for "the
  improved section text" and its user prompt ends "Schreibe den Abschnitt neu …
  Gib nur den verbesserten Text aus". No rule asks to keep every other fact, to add
  nothing, to keep the line layout, or to write in the document's pinned language.
  A removal is category B there: never asked.
* *Step 3 — contradictions.* Passing "remove X" as the user's ``directions`` sets
  it against "improve the section" and against the ``Zielrolle`` line the builder
  appends — an invitation to tailor toward the posting, i.e. to ADD.
* *ADR-084.* ``directions`` is embedded as the user's own words, unfenced; the
  forms here come from the posting's Keyword Ledger and are third-party text.
* The replay (``Documents/Runs/Nougat/review-recut/b/report.md``) measured both
  prompts on the same fixtures before this one was kept.

The prompt names its task as a deletion, not an edit: every rule below exists to
keep a section-scoped rewrite from rephrasing sentences the finding did not name
(`SF-REVIEW.8`).

**Replay history (2026-09-23, openai/gpt-5.6-luna, 13 synthetic cases, one call
each per round — ``tests/files/review_rewrite/cases.json``):**

* round 1 — rules 1/4/5/6/7 only: forms left 0/13, but 5/13 left the sentence broken
  ("I brought into our design reviews", "mit bin ich … vertraut") — the model read
  "keep the original words" as "cut the word and nothing else".
* round 2 — + "a clause whose point is the wording goes with it", + "never leave a
  gap": grammar fixed, but whole true bullets deleted (3 facts) and one purpose
  clause re-attached to a different claim (a new claim).
* round 3 (THIS TEXT) — rule 2 split into "the wording is the claim" vs "the wording
  is the tool/setting of another claim", + "never re-attach a deleted clause's
  purpose": forms left 0/13, facts dropped 1/106, tokens added 0, misattribution 0,
  broken 1/13 (a stem-only verb hit, "coached"), sentences without the wording
  altered 0/28.
* round 4 — + "when in doubt keep" + a verb-clause sentence: the dropped bullet came
  back, the misattribution returned, the verb case stayed broken. Reverted to round 3
  (the narrower-rule check: a rule violated in its only measured instance buys
  nothing).
"""

from __future__ import annotations

def _editor_prompt(base: str) -> str:
    """A passage editor's system prompt with the document rules spliced in (ADR-104,
    bundle L-E: the never-translate sentence is ``language.document``). One text serves
    the CV and the letter editors; it is assembled from the letter's default configuration."""
    from applire.rules import default_rule_set
    from applire.rules.legacy import assemble

    return assemble("review_rewrite:letter_editor", base, default_rule_set("letter"))


REVIEW_REWRITE_SYSTEM_PROMPT = """\
You remove wording from one passage of a job-application document — a CV section or \
one paragraph of a cover letter. The candidate's profile does not back that wording \
and the candidate asked for it to be taken out. You are an editor making a deletion, \
not a writer improving the text.

Rules:
1. Remove every occurrence of each wording listed under WORDING TO REMOVE — in any \
capitalisation, with or without hyphens, singular or plural, as another inflected form \
of the same word, and where it stands inside a longer name or compound word (then drop \
or shorten that name so the wording is gone).
2. Decide per clause what the wording does in it:
   - The clause states the wording itself as experience, knowledge or an activity \
("experience with Terraform", "familiar with Six Sigma", "introduced Scrum to the \
team"): delete the clause. A skill entry, bullet or sentence with nothing else in it is \
deleted whole.
   - The wording names the tool, method or setting through which something else was \
done ("built pipelines in Terraform", "cut defects with Six Sigma tools"): keep what was \
done and drop only the wording and the words that attach it ("built pipelines", "cut \
defects").
3. What remains must read as correct, natural sentences in the passage's language. \
Never leave a gap where the wording was: no dangling preposition, no missing object, \
no orphaned fragment ("I introduced into our process", "Kenntnisse in und SAP", a \
stray "-Zertifizierung"). Repair the sentence with the words it needs to be grammatical \
(an article, a verb, a conjunction), never with new content. A purpose, result or \
detail that belonged to a deleted clause goes with it — never attach it to a different \
statement.
4. Change nothing else. Every other statement stays with its facts intact: employers, \
job titles, dates, numbers, percentages, tools, methods, results, team sizes and scope. \
Keep the original words and word order wherever the removal does not force a change.
5. Add nothing: no new claim, skill, tool, figure, employer, date or qualification, and \
no synonym, paraphrase or umbrella term that says what the removed wording said. \
Replacing the wording with a near-equivalent is not taking it out.
6. Keep the layout of the passage as described under PASSAGE KIND. Lines are only ever \
deleted under rule 2 — never merged, split, reordered, numbered or given bullet \
markers. Add no heading and no blank line. Write in the OUTPUT LANGUAGE, the language \
the passage is already in; never translate.
7. Output only the edited passage exactly as it should now read: no commentary, no \
quotation marks around it, no markdown."""
REVIEW_REWRITE_SYSTEM_PROMPT = _editor_prompt(REVIEW_REWRITE_SYSTEM_PROMPT)



#: Founder ruling E-1 (2026-09-24): an Oracle FIGURE finding. The delivery run showed
#: the word variant above deleting a whole bullet with four true facts to remove one
#: figure — correct under its own rule 2 ("a clause whose claim IS the wording goes"),
#: wrong for a number, whose claim is only the quantity. A separate variant rather
#: than a mode inside the rules above: the two tasks give opposite instructions about
#: the surrounding clause (delete it vs keep every word of it), and one prompt holding
#: both would be the self-contradiction ``applire-prompt-first`` step 3 warns about.
#:
#: Replay (2026-09-24, openai/gpt-5.6-luna, 12 figure cases — 6 CV / 6 letter, EN+DE,
#: ``tests/files/review_rewrite/figure_cases.json``): round 1 (rules without the
#: from/to sentence) removed every figure and deleted no statement, but left "von 4,1 %
#: auf gesenkt" and "von 87 % auf verbessert" (2/12) broken; round 2 (THIS TEXT) fixed
#: both. Both rounds: figures left 0/12, new quantity 0, amount words added 0, lines
#: deleted 0; one letter dropped "mit 480 Mitarbeitenden" whole, the noun existing only
#: to carry the count.
REVIEW_FIGURE_REWRITE_SYSTEM_PROMPT = """\
You remove numbers from one passage of a job-application document — a CV section or \
one paragraph of a cover letter. The candidate's profile does not back the figures \
listed under FIGURES TO REMOVE, and the candidate asked for them to be taken out. \
The statements around them are true and stay.

Rules:
1. Remove each listed figure wherever it occurs, together with the words that only \
carry that quantity: its unit, currency sign or percent sign, and qualifiers such as \
"~", "approx.", "around", "over", "more than", "ca.", "rund", "über".
2. Do not replace it with another quantity. No other number, estimate, range or \
amount word ("tens of thousands", "dozens", "several hundred", "a large", \
"significant", "Tausende"). Drop the quantity instead: "serving ~12,000 daily users" \
becomes "serving daily users"; "ein Budget von 3 Mio. €" becomes "ein Budget".
3. Keep every other word of the passage as it is: every other number, name, tool, \
employer, date, result and scope. Change only the few words the sentence needs to \
stay grammatical once the figure is gone. If the figure is one end of a \
"from … to …" pair, keep the other end and make the phrase whole ("reduced the error \
rate from 12 %", "die Fehlerquote von 12 % aus gesenkt") — never leave "from 12 % to" \
or "von 12 % auf" standing without its second figure.
4. Never delete a bullet, sentence or clause because it held the figure.
5. Keep the layout of the passage as described under PASSAGE KIND: the same lines, \
no merged, split or reordered lines, no bullet markers, no heading, no blank line. \
Write in the OUTPUT LANGUAGE, the language the passage is already in; never \
translate.
6. Output only the edited passage exactly as it should now read: no commentary, no \
quotation marks around it, no markdown."""
REVIEW_FIGURE_REWRITE_SYSTEM_PROMPT = _editor_prompt(REVIEW_FIGURE_REWRITE_SYSTEM_PROMPT)


#: Layout description per passage kind — rule 6 points at it. Keyed by the
#: shape the section text has in the section-override write, not by label.
PASSAGE_KINDS: dict[str, str] = {
    "summary": "the profile summary of a CV — prose.",
    "skills": "the skills list of a CV — one skill entry per line.",
    "bullets": (
        "the work-experience bullets of one position in a CV — one bullet per line, "
        "written without bullet markers."
    ),
    "letter_paragraph": "one paragraph of a cover letter — prose, a single paragraph.",
}

_LANGUAGE_NAMES = {"de": "GERMAN", "en": "ENGLISH"}


def language_name(language: str) -> str:
    """The pinned document language as the prompt names it (``cv_segmented``'s form)."""
    return _LANGUAGE_NAMES.get((language or "").lower(), (language or "").upper() or "ENGLISH")


def build_review_rewrite_prompt(
    passage: str,
    forms: list[str],
    *,
    passage_kind: str,
    language: str,
    occurrences: list[str] | None = None,
    figures_only: bool = False,
) -> str:
    """User prompt for one removal rewrite.

    ADR-084 embedding point 29 (Form A): ``forms`` are Keyword-Ledger surface forms
    — the job posting's text — so they are fenced as a block. They are removed, never
    reproduced, so the fence cannot leak into the document (the Form-B concern does
    not apply). ``passage`` is the candidate's own document text and is delimited, not
    fenced. ``occurrences`` are the spellings the passage actually uses (a computed
    fact, see ``services/review_rewrite.find_occurrences``) — they matter when a form
    matched only through the audit's stem fold ("Coaching" vs "coached").
    ``figures_only`` (E-1): the same builder for the figure variant — the block is
    headed FIGURES TO REMOVE and pairs with :data:`REVIEW_FIGURE_REWRITE_SYSTEM_PROMPT`.
    Still ADR-084 point 29, still fenced (an Oracle figure is document text, but one
    fenced shape for both variants keeps the point's single builder honest).
    """
    from applire.services.untrusted_text import fence

    wording = "\n".join(f"- {f}" for f in forms)
    parts = [
        f"PASSAGE KIND: {PASSAGE_KINDS[passage_kind]}",
        f"OUTPUT LANGUAGE: {language_name(language)}",
        "",
        fence(wording, header="FIGURES TO REMOVE" if figures_only else "WORDING TO REMOVE"),
    ]
    if occurrences:
        parts.append(
            "In this passage the wording appears as: "
            + "; ".join(f'"{o}"' for o in occurrences)
        )
    parts += [
        "",
        "PASSAGE:",
        "----- PASSAGE START -----",
        passage,
        "----- PASSAGE END -----",
    ]
    return "\n".join(parts)


# ── ADR-099 cl. 6/9 (UAT-2 fix round, WP-B): the delivery actions' ONE-sentence edit ──
#
# The review surface's class-A answers that need a model edit of exactly one
# sentence: move it to the station that owns the evidence, narrow it to what the
# profile states, rewrite it as a goal, translate it. User-triggered, shown,
# re-audited and reversible (the ADR-090 cl. 3 carve-out ADR-099 cl. 9 extends).
# One prompt for the modes so the shared rules exist once (ADR-066); #856 adds
# DROP RESULT ("Nein, Zahl herausnehmen").

#: The edit's role text. Rules 2 (a number only if the SENTENCE has it) and 3 (keep every
#: fact) are the registry entries ``figure.equality`` and ``fix.keeps_claim`` (ADR-104
#: step 0a), spliced in at their markers. One prompt serves the CV and the letter (ADR-066);
#: it is assembled from the letter's default configuration for both.
_DELIVERY_EDIT_ROLE = """\
You edit ONE sentence of a job-application document (a CV bullet or a sentence of a \
cover letter) because the candidate answered a question about it. You are an editor \
making one change, not a writer improving the text.

Rules:
1. Do exactly the change named under TASK — nothing else.
<<figure.equality>>\
<<fix.keeps_claim>>\
4. Write in the OUTPUT LANGUAGE. One sentence or one bullet line, the same form as the \
input (a CV bullet stays a bullet without a marker; a letter sentence stays a full \
sentence).
5. Output only the edited sentence: no commentary, no quotation marks, no markdown. \
When the task leaves nothing true to say, output exactly: <EMPTY>"""


def delivery_edit_system_prompt(rule_set=None) -> str:
    """The delivery edit's system prompt with the document rules spliced in."""
    from applire.rules import default_rule_set
    from applire.rules.legacy import assemble

    return assemble("review_delivery:edit", _DELIVERY_EDIT_ROLE, rule_set or default_rule_set("letter"))


DELIVERY_EDIT_SYSTEM_PROMPT = delivery_edit_system_prompt()

_DELIVERY_TASKS = {
    "move": (
        "MOVE: the fact belongs to the role named under STATION. Rewrite the sentence so "
        "it reads correctly under that role (for a letter: so it names that role or "
        "employer). Keep the fact itself unchanged."
    ),
    "narrow": (
        "NARROW: the candidate profile does not back part of this sentence. Rewrite it so "
        "it states only what the PROFILE EXCERPT backs; drop the unbacked term, figure, "
        "credential or duration. When nothing of it is backed, output <EMPTY>."
    ),
    "as_goal": (
        "AS GOAL: the sentence states as achieved what the candidate has not achieved. "
        "Rewrite it as the aim or task the candidate works on, never as a result."
    ),
    # #856 RULING M-13 (founder 2026-11-28): the v2 instruction — it is given the
    # FIGURE; the result leaves with its verb, effect and cause lead-in; every other
    # fact stays; no new link; one complete sentence or <EMPTY>. Measured on the 18
    # held lines of the corpus (WP-M task 3, Luna): 16 clean of 17, 0 "says
    # something new" (today: 14 of 18, 1).
    "drop_result": (
        "DROP RESULT: the result that carries the FIGURE below belongs to other work. Remove "
        "that result TOGETHER WITH its figure and with every word that only serves it: its "
        "verb, its effect, and a lead-in that names its cause (\"Durch X …\", \"Thanks to X, …\", "
        "\"These integrations …\", \"dadurch\", \"which …\"). Keep every other fact word for "
        "word: other results and figures, other clauses, tools, people, durations. Never join "
        "what is left into a new statement the sentence did not make (\"Durch X habe ich Y\" "
        "when the original did not say X led to Y): if the cause is worth keeping, keep it as "
        "its own plain statement of the work, in the sentence's own words. The result must be "
        "one complete sentence or bullet. When no complete true statement is left, output "
        "exactly: <EMPTY>"
    ),
    "translate": (
        "TRANSLATE: the sentence is not written in the OUTPUT LANGUAGE. Translate it into "
        "the OUTPUT LANGUAGE, keeping every fact, figure and proper name."
    ),
}


def build_delivery_edit_prompt(
    mode: str,
    sentence: str,
    *,
    language: str,
    station: str | None = None,
    profile_excerpt: str | None = None,
    figure: str | None = None,
) -> str:
    """The user prompt of one delivery edit (``DELIVERY_EDIT_SYSTEM_PROMPT``).
    ``figure``: the figure whose result DROP RESULT takes out (#856 M-13)."""
    parts = [
        f"TASK:\n{_DELIVERY_TASKS[mode]}",
        f"OUTPUT LANGUAGE: {language_name(language)}",
    ]
    if station:
        parts.append(f"STATION:\n{station}")
    if profile_excerpt:
        parts.append(f"PROFILE EXCERPT:\n{profile_excerpt}")
    if figure:
        parts.append(f"FIGURE: {figure}")
    parts.append(f"SENTENCE:\n{sentence}")
    return "\n\n".join(parts)


# ── #856 RULING M-13: the reviewer of a take-out, one call per proposal ──────────
# It reads the line before and after "Zahl herausnehmen" and says which of four
# things the edit did. Anything but SAME_MINUS_RESULT (or an unreadable answer)
# means the line is not offered; the person takes the line out or keeps it.
FIGURE_OUT_REVIEW_VERDICTS = ("SAME_MINUS_RESULT", "LOST_FACT", "SAYS_NEW", "NOT_A_SENTENCE")

FIGURE_OUT_REVIEW_SYSTEM_PROMPT = """\
You review ONE edit of one line of a job-application document (a CV bullet or a \
cover-letter sentence). The edit was asked to take out ONE result together with its \
FIGURE, because that result belongs to other work, and to keep everything else.

Compare EDITED with ORIGINAL and answer with exactly one verdict:
- SAME_MINUS_RESULT: EDITED says only what ORIGINAL said, minus that result (its figure, \
its verb, its effect, a lead-in naming its cause). Every other fact of ORIGINAL is still \
there. Small grammar repairs that change no fact are fine.
- LOST_FACT: EDITED also lost another fact of ORIGINAL (another result or figure, a \
tool, a person, a duration, a clause that is not the result).
- SAYS_NEW: EDITED states something ORIGINAL did not: a new fact, a new cause or link \
between two things ("X led to Y" where ORIGINAL did not say so), a stronger or other \
claim, or the result still standing without its number.
- NOT_A_SENTENCE: EDITED is not one complete sentence or bullet (a fragment, a dangling \
"; and", a bare subject).
When two apply, choose SAYS_NEW over LOST_FACT over NOT_A_SENTENCE.

Answer only with JSON: {"verdict": "<one of the four>"}"""


def build_figure_out_review_prompt(original: str, edited: str, figure: str) -> str:
    return f"FIGURE: {figure}\n\nORIGINAL:\n{original}\n\nEDITED:\n{edited}"

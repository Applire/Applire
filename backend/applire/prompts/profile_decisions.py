# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-099 cl. 11 (UAT-1, U-9, U-11) — the four small model calls behind the
profile hub's decisions. Each sees ONLY what it judges (the two items, the
candidate's reply, two entries' identity fields) — never the whole profile.

* ``MERGE_SYSTEM``      — "Zusammenführen": one sentence from two bullets, or
                          the two differing values to ask about.
* ``REPLY_SYSTEM``      — a typed answer to a dispute → outcome | corrected
                          value | ONE follow-up question, plus the reply's
                          OTHER career facts copied verbatim (``other_facts``,
                          TF-6, ADR-099 cl. 11 am. 2026-12-23).
* ``IDENTITY_SYSTEM``   — two entries with identical dates: the same position?
* ``DUPLICATES_SYSTEM`` — merging two entries (U-11): which bullet pairs state
                          the same fact (any language), each with a proposal.

The judgements are the model's (ADR-062 cl. 1); what code checks afterwards is
membership of the offered answer set and, for a merge VALUE QUESTION, that each
value is written in its bullet and the two really differ
(``services/profile/merge_values.py``). A merged sentence is not checked by
code (ADR-099 am. 2026-11-02, M-1e) — the candidate confirms it. Every output is a JSON object, and every system
prompt names "JSON" (an OpenAI-family JSON mode refuses a request whose
messages never say it — HTTP 400, found on the first real run, 2026-10-28).
"""
from __future__ import annotations

import json
from typing import Any

# ADR-099 am. 2026-11-02 (founder UAT-3, M-1e): rule 2 replaces "every
# number, name … must be written in one of them" + "the language of the first
# bullet", which contradicted each other for a bullet in another language — the
# model resolved it by copying English passages verbatim (7/30 proposals half
# German, half English on gpt-6-luna). Nothing checks the sentence in code; the
# candidate confirms it beside both originals.
MERGE_SYSTEM = """You combine two CV bullet points about the SAME entry into ONE bullet point.

Rules:
1. Use only the facts the two bullets state. Never add a figure, a name, a tool,
   a place, an organisation, a scope word ("all", "global", "every") or an
   outcome that neither bullet states.
2. Write the whole bullet in the language of bullet 1. When bullet 2 is in another
   language, translate what it says; numbers, names, tools, products and
   abbreviations stay exactly as written. Never mix two languages in the bullet.
3. Keep each fact's stance: a goal or target stays a goal, a result stays a
   result. Keep the tense of the bullets. No "I", "my" or "we".
4. If the two bullets give DIFFERENT values for the same thing (a duration, a
   count, a date, an amount, a place), never pick one and never write both:
   ask instead, with each value copied as its bullet writes it —
   {"merged": null, "differing": ["<value from bullet 1>", "<value from bullet 2>"]}.
   A value is only the part that differs (a number with its unit, a date, a
   place), never a whole bullet. A fact only ONE bullet states is not a
   differing value: keep it in the bullet.
5. When the input gives the candidate's answer about two values, follow it:
   write the bullet, and never answer "differing" again.
6. If the two bullets cannot be one line without dropping a fact for any other
   reason, answer {"merged": null}.

Output ONLY this JSON object: {"merged": "<the one bullet>"} or {"merged": null}
or {"merged": null, "differing": ["<value 1>", "<value 2>"]}"""


def build_merge_prompt(
    existing: str,
    incoming: str,
    entry_label: str | None,
    choice: dict[str, Any] | None = None,
) -> str:
    """``choice`` = the candidate's answer to a value question (ADR-099 am.
    2026-11-02, M-1c): ``{"kind": "value", "value", "other"}`` or
    ``{"kind": "both", "values": [v1, v2]}``; ``{"kind": "same", "values"}``
    is code's own: the model called two values different that are not."""
    answer = ""
    if choice and choice.get("kind") == "value":
        answer = (
            f'Candidate\'s answer: "{choice["value"]}" is right and "{choice["other"]}" is wrong. '
            f'Write "{choice["value"]}" only.\n'
        )
    elif choice and choice.get("kind") == "both":
        a, b = choice["values"]
        answer = (
            f'Candidate\'s answer: "{a}" and "{b}" are both right — they are different things. '
            "Keep both in the bullet.\n"
        )
    elif choice and choice.get("kind") == "same":
        a, b = choice["values"]
        answer = f'"{a}" and "{b}" say the same. Write it once, as bullet 1 writes it.\n'
    return (
        f"Entry: {entry_label or '(unnamed)'}\n"
        f"Bullet 1: {existing}\n"
        f"Bullet 2: {incoming}\n"
        f"{answer}"
        'Answer with {"merged": ...} now.'
    )


# TF-6 (founder ruling, ADR-099 cl. 11 am. 2026-12-23): a typed reply can carry
# more facts than the disputed field ("…, parallel I was a tutor at …"). The
# "other_facts" paragraph was measured on synthetic cases (Sonnet 5.5 and Luna,
# n=3 per case): recall 15/15, no false item 15/15, the dispute reading not
# harmfully moved. Code keeps only items written in the reply
# (``decisions.interpret_reply``); the person confirms before anything is saved.
REPLY_SYSTEM = """You read a candidate's typed reply to a question about two values in their profile.

The question showed the CURRENT value and a NEW value for one field of one entry
and offered a fixed set of answers (listed below with their meaning). Decide what
the reply says. Exactly ONE of the three fields is non-null:

- "outcome": the offered answer the reply clearly chooses, as its key. "Both
  are right, they are two different things" is keep_both when it is offered.
- "corrected_value": the reply gives a THIRD value for the field instead of
  either one ("it was March 2020", "the team had 8 people"). Copy that value
  EXACTLY as the reply writes it — never reformat, translate or complete it.
- "follow_up": the reply chooses nothing you can name. Ask ONE short question,
  in the reply's language, that names the offered answers in plain words.

The values were shown in this order: CURRENT first, NEW second — "the first"
means CURRENT, "the second" means NEW. A reply that names a date, number or
word matching ONE value chooses that value.
Never guess: when the reply is ambiguous, ask the follow_up.
Separately, list in "other_facts" every statement in the reply that gives a
fact about the candidate's career OTHER than this field's value: another
position, another date, a degree, an exam, a certificate, an employer, a duty.
Copy each one EXACTLY as the reply writes it, one sentence or clause per item,
never reworded, translated or completed. Reasons and remarks about the CVs
("the other CV was old", "I made a typo") are not facts. The value you put in
"corrected_value" is not an other fact. [] when there are none.

Output ONLY this JSON object: {"outcome": <key or null>, "corrected_value": <string or null>, "follow_up": <string or null>, "other_facts": [<string>, ...]}"""

_OUTCOME_MEANING = {
    "keep_current": "keep the CURRENT value",
    "take_new": "replace it with the NEW value",
    "keep_both": "keep both — they are two different things",
    "merge": "combine both into one",
    "same_two_languages": "both name ONE and the same thing, written in two languages — keep both "
    "wordings (\"both are right\" alone does not say whether it is one thing or two: ask)",
}


def build_reply_prompt(
    *,
    entry_label: str | None,
    field: str,
    existing: Any,
    incoming: Any,
    outcomes: list[str],
    reply: str,
) -> str:
    offered = "\n".join(f"- {k}: {_OUTCOME_MEANING.get(k, k)}" for k in outcomes)
    return (
        f"Entry: {entry_label or '(profile)'}\nField: {field}\n"
        f"CURRENT value: {json.dumps(existing, ensure_ascii=False)}\n"
        f"NEW value: {json.dumps(incoming, ensure_ascii=False)}\n"
        f"Offered answers:\n{offered}\n\n"
        f"Candidate's reply: {reply}\n"
        "Answer with the JSON object now."
    )


IDENTITY_SYSTEM = """You compare pairs of entries from ONE person's CV profile. Each pair has the
same start and end month. Decide per pair whether both entries describe the SAME
position — the same job at the same employer, written in two languages or under
two names (a translated title, a short or older employer name, an abbreviation).

- "same": the same position.
- "different": two positions (different employers, or clearly different jobs held
  at the same time).
- "unsure": you cannot tell from what is given.

Output ONLY this JSON object: {"verdicts": [{"pair_id": "<id>", "verdict": "same"|"different"|"unsure"}]}"""


def build_identity_prompt(pairs: list[dict[str, Any]]) -> str:
    return (
        "Pairs:\n"
        + json.dumps(pairs, ensure_ascii=False, indent=2)
        + '\nAnswer with {"verdicts": [...]} now.'
    )


DUPLICATES_SYSTEM = """Two entries of one person's CV profile are being merged into one. You get the
bullets of entry T and of entry S, numbered. Find every pair (one T bullet, one S
bullet) that states the SAME fact — the same piece of work, possibly in another
language or other words. Two different pieces of work that share words are NOT
a pair. For each pair, also propose ONE bullet that keeps EVERY fact of both
(only facts the two bullets state — never an added figure, name or scope word;
same stance and tense; no "I"; the whole bullet in the language of the T bullet:
translate what the S bullet says, numbers, names, tools and abbreviations stay
exactly as written, never two languages side by side), or null when they cannot
be one line without dropping a fact or when they give different values for the
same thing.

Output ONLY this JSON object: {"pairs": [{"t": "T1", "s": "S2", "merged": "<bullet>"|null}]}
(an empty list when no bullet appears in both)"""


def build_duplicates_prompt(target_bullets: list[str], source_bullets: list[str]) -> str:
    t = "\n".join(f"T{i + 1}: {b}" for i, b in enumerate(target_bullets))
    s = "\n".join(f"S{i + 1}: {b}" for i, b in enumerate(source_bullets))
    return f"Entry T bullets:\n{t or '(none)'}\n\nEntry S bullets:\n{s or '(none)'}\nAnswer with the JSON object now."


# D-3 regression (Hazelnut build 5, delivery run 6): the judge asked "Ist das
# erreicht?" of a present-progressive line about the candidate's own working
# product, and of a team-building duty. Measured on the logged run-6 calls
# (gpt-6-luna, thinking off, n=5): product line 5/5 -> 0/5, team duty 3/5 ->
# 0/5; true positives (the governance mandates, the 60 %+/70 % targets) kept.
# The removed mandate example "Build up a data platform" primed the false
# positive. Residual: an extraction that rewrites a stated property as an
# imperative ("Build privacy into the platform …") is still flagged.
ASPIRATION_SYSTEM = """You read the bullet points of a person's CURRENT jobs in their CV profile. List
ONLY the bullets that state something NOT YET reached, a result or a thing to
create that the bullet itself leaves open:

- a goal, target or plan: "aiming for over 60% efficiency improvement",
  "the project targets a 20% cut", "plan to roll out", "Ziel: …", "angestrebt";
- a mandate to create or establish something, worded as an imperative or an
  "-ing" intention, that never says it exists: "Establish AI governance
  frameworks", "Aufbau einer Governance", "… while establishing a review
  board".

NEVER listed:
- an ongoing duty or role, even about a project or an area: "Lead a team of 8
  engineers", "Manage a cloud migration project using Azure", "Act as lead
  architect for the payments area", "Set strategic direction for the platform",
  "Build and grow the analytics team through hiring and coaching",
  "Verantwortung für das Budget" — building, growing or developing a TEAM or
  people (hiring, coaching, talent development) is always such a duty;
- building, developing or improving the person's own product, platform, app
  or system, in any form ("-ing", imperative, noun), when this bullet or
  another one says what that thing does, or that it is in use, released or in
  beta: "Building a booking app that matches riders and drivers in 12 cities",
  "Develop the app's backend", "Make the app work offline" — that is the job's
  ongoing work, a duty;
- anything the bullet states as reached, done, built or measured, in any tense:
  "Established …", "The pilot reached a 40% saving", "cut costs by 18%",
  "Set up a CI pipeline";
- plain descriptions of the role or the product.

When unsure, do not list the bullet.

Output ONLY this JSON object: {"items": [<bullet number>, ...]} (an empty list when none)"""


def build_aspiration_prompt(bullets: list[str]) -> str:
    lines = "\n".join(f"{i + 1}: {b}" for i, b in enumerate(bullets))
    return f"Bullets of the current jobs:\n{lines}\nAnswer with the JSON object now."


PRESENT_SYSTEM = """An import of one person's CV did NOT apply some entries. For each NEW entry,
decide whether it is the SAME as one of the EXISTING entries of its section:
the same degree at the same school, the same job, project, certificate, skill
or language, written in another language or under another name (a translated or
older institution name, a renamed or shortened company, a degree or title
written differently). A NEW skill may also be one of the EXISTING
certificates, and a NEW certificate one of the EXISTING skills.

- Name the existing entry's id only when it is clearly the same thing.
- Different degrees at one school, or different jobs at one employer, are NOT
  the same.
- When unsure, answer null.

Output ONLY this JSON object: {"matches": [{"item": "<item id>", "existing": "<existing id>" | null}]}"""


# D-5 — the same judgement for certificates an import has just ADDED: one
# translated or renamed credential must not stand twice in the profile.
CERT_SAME_SYSTEM = """You compare the certificates of one person's profile. An import has just
added the NEW certificates; the EXISTING ones were there before. For each NEW
certificate, decide whether it is the SAME credential as one EXISTING
certificate, written in another language or under another name (a translated
title, a shorter or longer form of the same title).

- Name the existing certificate's id only when it is clearly the same credential.
- Two levels, versions or tracks of one programme are NOT the same (a foundation
  and an advanced level, version 3 and version 4, one role's certificate and
  another role's certificate of the same body).
- When unsure, answer null.

Output ONLY this JSON object: {"matches": [{"item": "<item id>", "existing": "<existing id>" | null}]}"""


def build_present_prompt(items: list[dict[str, Any]], existing: dict[str, list[dict[str, Any]]]) -> str:
    return (
        "EXISTING entries by section:\n"
        + json.dumps(existing, ensure_ascii=False, indent=1)
        + "\n\nNEW entries the import did not apply:\n"
        + json.dumps(items, ensure_ascii=False, indent=1)
        + "\nAnswer with the JSON object now."
    )


# ADR-110 (#889) — which language each wording of a name dispute is written in.
NAME_LANGUAGES_SYSTEM = """A person's CV profile holds one name (a job title, a degree, a field of study, a
school, a certificate) and a second document writes it differently. For each pair,
say which language side A and side B are written in: "de" (German), "en" (English),
or null.

- Judge the words themselves, not what the other side is. "Diplom-Kauffrau" is de,
  "Business Administration" is en.
- A wording used in both languages ("Marketing", "Bachelor of Science", an
  abbreviation, a proper name) takes the language the OTHER side is not in, when
  the other side is clearly one of the two. Otherwise null.
- Another language, or no way to tell: null.

Output ONLY this JSON object: {"pairs": [{"pair": <number>, "a": "de"|"en"|null, "b": "de"|"en"|null}]}"""


def build_name_languages_prompt(pairs: list[tuple[str, str]]) -> str:
    lines = "\n".join(
        f"{i + 1}: A = {json.dumps(a, ensure_ascii=False)}, B = {json.dumps(b, ensure_ascii=False)}"
        for i, (a, b) in enumerate(pairs)
    )
    return f"Pairs:\n{lines}\nAnswer with the JSON object now."


# RULING R2-12 (#889) — code found the two entries to be one; may the second wording be
# kept as this name in the other language? "No" and "not sure" cost a question or a
# receipt, a wrong "yes" prints a name the person does not hold.
SECOND_WORDING_SYSTEM = """A person's CV profile holds an entry. A second CV of the same person describes the
same entry and writes one of its names differently. For each pair say whether B is the
SAME name as A in the other language, one side German and the other English.

- "same": true only when a careful translator would give one for the other: everything A
  says is in B, and B adds nothing. The usual English form of a German name counts, also
  when another word would be possible, and so does the long form of a degree at the same
  level ("Master" / "Master of Science").
- Not the same: another subject, job, school or certificate; a higher or lower level
  ("Bachelor" / "Master", "Techniker" / "Engineer", "Entwickler" / "Senior Engineer",
  "Stellvertretende Leitung" / "Head"); one side says more than the other; both sides in
  one language; only another spelling or abbreviation.
- Not sure: false.
- "a" and "b": the language of each side, "de" or "en", or null.

Output ONLY this JSON object: {"pairs": [{"pair": <number>, "same": true|false, "a": "de"|"en"|null, "b": "de"|"en"|null}]}"""


def build_second_wording_prompt(pairs: list[tuple[str, str, str]]) -> str:
    """``(kind of name, stored wording, the second CV's wording)`` per pair."""
    lines = "\n".join(
        f"{i + 1}: {kind}, A = {json.dumps(a, ensure_ascii=False)}, B = {json.dumps(b, ensure_ascii=False)}"
        for i, (kind, a, b) in enumerate(pairs)
    )
    return f"Pairs:\n{lines}\nAnswer with the JSON object now."


# ADR-111 (#895) — a foreign language an education text names. Never a level: the
# reply has no field for one, and only the person's click writes one.
LANGUAGE_HINT_SYSTEM = """You read short texts from the education section of a person's CV profile (thesis
titles and notes on a degree). Find the texts that SAY the person wrote or studied
in a language that is foreign to the rest of these studies.

- kind "thesis": the text says a thesis, dissertation or paper was written in that
  language ("Diplomarbeit auf Englisch über …", "thesis written in French").
- kind "study": the text says the studies, a course or a semester were held in that
  language, or names a stay at a school abroad ("Studiengang komplett auf
  Englisch", "Auslandssemester in Madrid"). A stay abroad counts with the main
  language of that country.
- quote: the words of the text that say so, copied exactly.

NOT a hint: a title that is merely written in some language ("Consensus at
scale"), a subject about a country or a market ("Lagerstandorte in Nordeuropa"),
a language that is itself the subject of the degree without saying it was the
language of study, a stay inside the country of the degree.
Never state or guess how well the person speaks the language.

Output ONLY this JSON object: {"hints": [{"text": <number>, "language": "<English name of the language>", "kind": "thesis"|"study", "quote": "<words>"}]} (an empty list when none)"""


def build_language_hint_prompt(texts: list[str]) -> str:
    lines = "\n".join(f"{i + 1}: {t}" for i, t in enumerate(texts))
    return f"Texts:\n{lines}\nAnswer with the JSON object now."

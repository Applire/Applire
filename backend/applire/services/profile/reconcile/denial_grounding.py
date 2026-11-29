# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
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

"""#853 — a denial is stored only when the person's answer can carry it.

**Shape 1 (ruled 2026-11-26):** the reconciler recorded "has not worked with
Kubernetes" after an answer about ISO audits — it read the QUESTION's topics as
denied. A denial is now refused when the answer **neither names the denied
item nor contains a negation**. Two facts about the answer's wording (ADR-062
cl. 1), no reading of meaning:

* *names the item* — a content word of the item occurs in the answer, as the
  same word up to an inflection ending (``restatement._same_word``), inside a
  longer answer word, or sharing a compound head of at least six letters
  ("Lebensmittelindustrie" / "Lebensmittelkunden"). Generous on purpose: a
  hit KEEPS the reconciler's denial, which is today's behaviour;
* *contains a negation* — a word of ``negation.NEGATORS``, a bare-reply
  particle (``nein``, ``nope`` …), a ``kein…`` form or an ``n't``
  contraction. Same direction: a hit keeps the denial.

Prompt first: two prompt sentences (rule 9 and the ``denials`` definition)
were measured on the captured calls on Luna and did not separate from noise
(9/45 as built → 5/30 and 3/30; WP-V round 3, ``v3/n5``), so this is the
deterministic condition the founder ruled. It refuses only what neither fact
supports; every other denial stays the reconciler's judgement.

**GARH:** a refused denial is not dropped silently. The engine keeps it as a
veto for the stance guard (the item is still not claimable from this turn:
the answer said nothing for it either), the committer writes it on the turn's
durable record (``EnrichmentRecord.refused_denials``, the reason included),
and the interview leaves the topic open, so it is asked again. Nothing is
shown to the person (ruled).

**The negation hole (adversarial pass 2026-11-28):** "contains a negation"
read as "the person said no" kept EVERY denial once the answer held any
negation word, whatever it negated: "Wir haben Docker-Container betrieben,
aber nicht nur lokal …" stored "no Kubernetes" (Luna 7/7 through the real
engine). Prompt first: a rule-9 sentence ("A NEGATION DENIES ONLY WHAT IT
NEGATES …") did not move Luna (the three emitting adversarial cases: 8/8
before, 14/15 after; I2 replays); Sonnet 5.5 emits none of them as built,
so it is category C. A
negation now keeps an UNNAMED item's denial only when the answer is a BARE
denial (:func:`answer_is_bare_denial`: a negation and no content word beside
the asked words, function words and the denial frame — "Nein.", "Damit habe
ich nie gearbeitet.", "Not yet."), or, on a reply about ONE concept
(``answer_about``, rule 9), when the reply opens with a no ("nein, aber …").
Everything else is refused on the same path (:data:`REFUSED_ELSEWHERE`):
RULING I-4 (founder 2026-11-28, option A), no judge call. The ``answer_about``
reply is the one place an opening "Nein" counts.
Measured (0 calls): of 1,420 captured denials, 19 were kept by the old branch
for an unnamed item; two blind readers: 14 true (mostly cross-language, now
asked again), 2 wrong, 3 unclear; 40 of 40 bare answers read as true denials.

**Naming is not denying (delivery run 3, 2026-11-29):** the old rule kept
EVERY denial whose item the answer names, negation or not. The question asked
about Django; the answer described a FastAPI migration and named Django only
as context ("Not the whole platform, the Django monolith remains, but I've
shipped and operated FastAPI in production"). The reconciler emitted
``denials: ["Django"]`` and the gate stored it against a profile that lists
Django. Prompt first: Luna emits it 5/5 on the stored call, and 5/5 with each of
two rule-9 wordings ("a question about X answered with other work … is silent
on X"; "in words saying the person lacks it"). Without the question's "with
Django" it is 0/5, so the asked item is the trigger. Rule 9 already says "Only
a statement that they have not done, used or known X … denies X": this is
category C. A NAMED item is now kept only when a CLAUSE that names it holds a
negation (:func:`clause_states_lack`; clauses end at a sentence end, at
``, ; : — –`` or a spaced hyphen, and before but / aber / sondern / however).
The bare and ``answer_about`` exits are unchanged. A refusal is the safe
direction: the topic stays open and RULING I-5 asks it once more.

**A held item (MD-GB20, main-session default 2026-11-29):** a denial of an
item the PROFILE holds (a skill, a technology of a position or project, a
bullet; :func:`profile_holds`) contradicts the vault the code can read. A kept
one also demotes a confirmed skill (#485, ``stance.demote_ops_for_denials``), so
a wrong one takes a true skill out of the profile. It is kept only as a plain no
to a question: the bare-denial or ``answer_about``-opens-no exit. Anything
else is refused and RULING I-5 asks it once more; a plain no then stores and
demotes it as before. Measured (0 calls): 4 of 1,494 captured denials name a
held item (the delivered Django and 3 the gate already refused), so this changes
no captured decision. It guards the direction where the harm is.

**Shape 2 (ruled):** "Zu Make-or-buy kann ich kein konkretes Beispiel nennen"
is not a denial: the reconciler lists such an item under ``no_example`` and
the interview asks ONE follow-up. :func:`split_no_example` keeps a
``no_example`` item out of ``denials`` (one item, one reading).
"""
from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

from applire.content_log import content_logger
from applire.services.profile.reconcile.negation import (
    ANSWER_NO_PARTICLES,
    CONTRACTION,
    NEGATORS,
)
from applire.services.profile.reconcile.restatement import _same_word
from applire.services.profile.reconcile.skill_names import (
    _FUNCTION_WORDS,
    _SENTENCE_END,
    ANSWER_SOURCES,
)

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

#: The reason a shape-1 refusal carries on the durable record: no negation.
REFUSED_UNSAID = "answer_names_neither_item_nor_negation"
#: The reason when the answer negates, but something else (the negation hole).
REFUSED_ELSEWHERE = "answer_negates_something_else"

#: The doors whose NEW INFORMATION is the person's own answer (plus the agent's
#: claims door, whose ``answer`` is the claim's statement).
STATEMENT_SOURCES = ANSWER_SOURCES

_TOKEN = re.compile(r"\w+[+#]*")
#: The shortest shared compound head that counts as naming ("Lebensmittel…").
_COMPOUND_HEAD = 6
#: The shortest item word found inside a longer answer word ("Kubernetes" in
#: "Kubernetes-Cluster" is split anyway; "Python" in "Python3").
_INSIDE_MIN = 4
#: A bare denial's tokens: an ``n't`` contraction stays one (negation) token.
_BARE_TOKEN = re.compile(r"\w+n['\u2019]t\b|\w+[+#]*")
#: English clitics that are no word of their own ("I've", "I'm", "it's").
_CLITIC = re.compile(r"['\u2019](?:ve|m|ll|d|s|re)\b")
#: The words a denial is SAID with, not a topic of their own: pronominal
#: adverbs pointing back at the asked item, denial adverbs, and the experience
#: frame. Closed on purpose and in the safe direction: a word missing here makes
#: a true bare denial "content", so it is asked again — never a wrong denial.
_DENIAL_FRAME = frozenset({
    "damit", "dazu", "davon", "darin", "daran", "darauf", "dafür", "hiermit",
    "dies", "diese", "diesem", "diesen", "dieser", "dieses", "etwas",
    "bisher", "bislang", "je", "jemals", "leider", "wirklich", "gar", "überhaupt",
    "selbst", "persönlich", "eigentlich", "hab",
    "gearbeitet", "arbeiten", "erfahrung", "erfahrungen", "kontakt", "berührung",
    "genutzt", "benutzt", "verwendet", "eingesetzt", "gehabt", "gehört",
    "those", "them", "these", "its", "any", "anything", "something",
    "yet", "ever", "really", "personally", "actually", "unfortunately", "sorry",
    "all", "far", "worked", "work", "used", "use", "experience", "touched", "heard",
})
#: Where a clause ends: a sentence end, ``, ; : — –``, a spaced hyphen, and
#: the four contrast words. A fact about punctuation and four words (ADR-062
#: cl. 1). A hyphen inside a compound ("Kubernetes-Cluster") and a decimal
#: point ("3.12") do not end a clause.
_CLAUSE_BREAK = re.compile(
    r"[,;:\u2014\u2013]|\s-\s|[.!?]+(?=\s|$)|\b(?:but|aber|sondern|however)\b"
)
#: A reply that OPENS with one of these says no to what it is about.
_OPENING_NO = ANSWER_NO_PARTICLES | {"no"}


def _fold(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def _tokens(text: Any) -> list[str]:
    return _TOKEN.findall(_fold(text))


def _content_words(item: str) -> list[str]:
    """The item's words that can name it: no function word, no lone letter."""
    return [
        t for t in _tokens(item)
        if t not in _FUNCTION_WORDS and (len(t) >= 2 or t.isdigit())
    ]


def _word_names(word: str, answer_words: set[str]) -> bool:
    if word in answer_words:
        return True
    for w in answer_words:
        if _same_word(word, w):
            return True
        if len(word) >= _INSIDE_MIN and word in w:
            return True
        if len(w) >= _COMPOUND_HEAD and w in word:
            return True
        if (
            len(word) >= _COMPOUND_HEAD and len(w) >= _COMPOUND_HEAD
            and word[:_COMPOUND_HEAD] == w[:_COMPOUND_HEAD]
        ):
            return True
    return False


def answer_names_item(item: str, answer: str) -> bool:
    """Does ``answer`` name ``item``? One content word is enough. An item with
    no content word at all ("das") cannot be checked and counts as named, so
    the reconciler's verdict on it stands. Pure."""
    words = _content_words(item)
    if not words:
        return True
    answer_words = set(_tokens(answer))
    return any(_word_names(w, answer_words) for w in words)


def answer_has_negation(answer: str) -> bool:
    """Does ``answer`` contain a negation (German or English)? Pure."""
    for t in _tokens(answer):
        if t in NEGATORS or t in ANSWER_NO_PARTICLES or t.startswith("kein"):
            return True
    return CONTRACTION.search(_fold(answer)) is not None


def _is_negation_token(t: str) -> bool:
    return (
        t in NEGATORS or t in ANSWER_NO_PARTICLES or t.startswith("kein")
        or CONTRACTION.search(t) is not None
    )


def _bare_tokens(text: Any) -> list[str]:
    return _BARE_TOKEN.findall(_CLITIC.sub("", _fold(text)))


def _asked_words(new_info: Any) -> set[str]:
    """The words Applire put on the table for this answer: the question, the
    gap label and the concept a reply is about (``answer_about``)."""
    if not isinstance(new_info, dict):
        return set()
    return {
        t for key in ("question", "gap", "answer_about")
        if isinstance(new_info.get(key), str) for t in _bare_tokens(new_info[key])
    }


def _bare(text: str, asked: set[str]) -> bool:
    tokens = _bare_tokens(text)
    if not any(_is_negation_token(t) for t in tokens):
        return False
    for t in tokens:
        if _is_negation_token(t) or t in _FUNCTION_WORDS or t in _DENIAL_FRAME:
            continue
        if t in asked or any(_same_word(t, w) for w in asked):
            continue
        return False
    return True


def _sentences(text: str) -> list[str]:
    out, start = [], 0
    for m in [*_SENTENCE_END.finditer(text), None]:
        end = m.end() if m else len(text)
        if text[start:end].strip():
            out.append(text[start:end])
        start = end
    return out


def answer_is_bare_denial(answer: str, new_info: Any = None) -> bool:
    """Is ``answer`` a BARE denial — a negation and nothing else of content?

    A fact about words (ADR-062 cl. 1): the answer holds a negation, and every
    other word is a function word (``skill_names._FUNCTION_WORDS``), a word of
    the denial frame (:data:`_DENIAL_FRAME`) or an asked word (question, gap
    label, ``answer_about``; the same word up to an inflection ending). "Nein.",
    "Damit habe ich nie gearbeitet.", "No, I haven't." are bare; "Nein, wir
    haben nur Docker benutzt." is not (Docker, nur), nor is "Kann ich so nicht
    sagen." (sagen).

    Also bare: an answer ONE of whose sentences is a negation with only
    function and frame words, no asked word ("Nein, damit habe ich nicht
    gearbeitet. Bei Weberit sind es übrigens 45 Leute."): such a sentence can
    only point back at the question. Asked words are not allowed there — a long
    question's echo would make a sentence about something else "bare"
    (measured: 44 of 495 distinct captured negation answers with asked words,
    1 without; none of the 19 refused captured denials changes). Pure."""
    if _bare(answer, _asked_words(new_info)):
        return True
    return any(_bare(s, set()) for s in _sentences(_fold(answer)))


def _clauses(text: str) -> list[str]:
    return [c for c in _CLAUSE_BREAK.split(_fold(text)) if c.strip()]


def clause_states_lack(item: str, answer: str) -> bool:
    """Does a clause of ``answer`` that names ``item`` hold a negation?

    The fact a NAMED denial needs: the person said a lack ABOUT the item.
    "I have not used FastAPI" and "…but have no formal security certification"
    do; "Not the whole platform, the Django monolith remains" does not (the
    clause naming Django holds no negation). The negation markers are the
    answer side's (``negation.NEGATORS``, the bare-reply particles, ``kein…``
    forms, ``n't`` contractions). Pure."""
    return any(
        answer_names_item(item, c) and any(_is_negation_token(t) for t in _bare_tokens(c))
        for c in _clauses(answer)
    )


def profile_holds(item: str, profile: Any) -> bool:
    """Does ``profile`` hold ``item``? A fact read off the vault (ADR-062
    cl. 1), with the stance guard's assert-half matcher (one instrument):

    * a skill or a technology (of a position, or a project) that the item
      DECLARES (``stance.declared_denial_matches``, aliases included): the
      same matcher that decides a demotion (#485), so exactly the denials that
      could take a held skill out are guarded. "Django" declares "Django";
      "Django for the migrated services" and "Investitionen außer dem MES" do
      not declare "Django" / "MES" (measured: matching either way round
      refused 30 more captured TRUE denials of the "X beyond Y" shape, and
      none of them could demote anything);
    * a bullet (responsibility, achievement, project description) that
      holds the item as a bounded word or phrase.

    ``None`` holds nothing. Pure."""
    if profile is None or not str(item or "").strip():
        return False
    from applire.services.profile.reconcile.stance import (
        _bounded_present,
        _norm,
        declared_denial_matches,
    )

    names = [s.name for s in getattr(profile, "skills", None) or [] if getattr(s, "name", None)]
    lines: list[str] = []
    entries = [*(getattr(profile, "work_experience", None) or []), *(getattr(profile, "projects", None) or [])]
    for e in entries:
        names += [t for t in getattr(e, "technologies", None) or [] if isinstance(t, str)]
        lines += [x for x in (*(getattr(e, "responsibilities", None) or []),
                              *(getattr(e, "achievements", None) or []),
                              getattr(e, "description", None)) if isinstance(x, str)]
    norm = _norm(item)
    if not norm:
        return False
    if any(declared_denial_matches(n, [item]) for n in names):
        return True
    return any(_bounded_present(norm, _norm(line)) for line in lines)


def _opens_with_no(answer: str) -> bool:
    tokens = _bare_tokens(answer)
    return bool(tokens) and tokens[0] in _OPENING_NO


def refusal_reason(answer: Any) -> str:
    """Why a statement answer's denial was refused, from the answer alone:
    it holds no negation at all, or it negates something else. Pure."""
    return REFUSED_ELSEWHERE if answer_has_negation(str(answer or "")) else REFUSED_UNSAID


def statement_answer(new_info: Any, source: str) -> str | None:
    """The person's own answer of a statement door, or None (imports, edits)."""
    if source not in STATEMENT_SOURCES or not isinstance(new_info, dict):
        return None
    answer = new_info.get("answer")
    return answer if isinstance(answer, str) else None


def unsaid_denial_gate(
    denials: list[str], new_info: Any, source: str, profile: Any = None
) -> tuple[list[str], list[str]]:
    """#853 shape 1 + the negation hole — ``(kept, refused)``.

    A denial is kept when a clause of the person's answer names the item AND
    holds a negation (:func:`clause_states_lack`; naming alone is not denying,
    delivery run 3); otherwise only when the answer is a bare denial
    (:func:`answer_is_bare_denial`) or a reply about that ONE concept that
    opens with a no (``answer_about``, rule 9: "nein, aber …" denies exactly
    it). Every other denial is refused — the answer says nothing of the item,
    or negates something else ("nicht nur lokal", "nie manuell"). An item
    ``profile`` holds (:func:`profile_holds`, MD-GB20) is kept ONLY through the
    bare or opening-no exit: a plain no to a question about it. Off the
    statement doors (an import, an edit) and for an empty answer it is the
    identity: there is no answer to read."""
    answer = statement_answer(new_info, source)
    if answer is None or not answer.strip() or not denials:
        return list(denials), []
    negation = answer_has_negation(answer)
    bare = negation and answer_is_bare_denial(answer, new_info)
    about = new_info.get("answer_about") if isinstance(new_info, dict) else None
    opens_no = negation and isinstance(about, str) and bool(about.strip()) and _opens_with_no(answer)
    kept: list[str] = []
    refused: list[str] = []
    for d in denials:
        plain_no = bare or (opens_no and answer_names_item(d, about))
        grounded = plain_no or (not profile_holds(d, profile) and clause_states_lack(d, answer))
        (kept if grounded else refused).append(d)
    if refused:
        logger.info(
            "reconcile stance: %d denial(s) refused — the answer names not the item "
            "and is no bare denial of it (%s; #853 shape 1); kept as stance vetoes, "
            "written on the turn's record, the topic stays open",
            len(refused), refusal_reason(answer),
        )
        clog.debug("reconcile stance: denials refused (#853 shape 1): %r", refused)
    return kept, refused


def _key(text: Any) -> str:
    return " ".join(_tokens(text))


def split_no_example(
    denials: list[str], no_example: list[str], new_info: Any, source: str
) -> tuple[list[str], list[str]]:
    """#853 shape 2 — ``(denials, no_example)`` with one reading per item.

    An item the reconciler listed under ``no_example`` (the person cannot name
    an example of it, and neither affirmed nor denied having it) is not also a
    denial: the interview asks the one follow-up and the reply decides. Only on a
    statement door; elsewhere ``no_example`` is ignored (an import has no
    follow-up)."""
    if statement_answer(new_info, source) is None:
        return list(denials), []
    items = list(dict.fromkeys(n.strip() for n in no_example if isinstance(n, str) and n.strip()))
    if not items:
        return list(denials), []
    keys = {_key(n) for n in items}
    kept = [d for d in denials if _key(d) not in keys]
    if len(kept) != len(denials):
        clog.debug(
            "reconcile stance: %d denial(s) read as no_example instead (#853 shape 2): %r",
            len(denials) - len(kept), [d for d in denials if _key(d) in keys],
        )
    return kept, items

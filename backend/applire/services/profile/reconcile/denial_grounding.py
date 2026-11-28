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
from applire.services.profile.reconcile.skill_names import ANSWER_SOURCES, _FUNCTION_WORDS

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

#: The one reason a shape-1 refusal carries on the durable record.
REFUSED_UNSAID = "answer_names_neither_item_nor_negation"

#: The doors whose NEW INFORMATION is the person's own answer (plus the agent's
#: claims door, whose ``answer`` is the claim's statement).
STATEMENT_SOURCES = ANSWER_SOURCES

_TOKEN = re.compile(r"\w+[+#]*")
#: The shortest shared compound head that counts as naming ("Lebensmittel…").
_COMPOUND_HEAD = 6
#: The shortest item word found inside a longer answer word ("Kubernetes" in
#: "Kubernetes-Cluster" is split anyway; "Python" in "Python3").
_INSIDE_MIN = 4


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


def statement_answer(new_info: Any, source: str) -> str | None:
    """The person's own answer of a statement door, or None (imports, edits)."""
    if source not in STATEMENT_SOURCES or not isinstance(new_info, dict):
        return None
    answer = new_info.get("answer")
    return answer if isinstance(answer, str) else None


def unsaid_denial_gate(
    denials: list[str], new_info: Any, source: str
) -> tuple[list[str], list[str]]:
    """#853 shape 1 — ``(kept, refused)``.

    A denial is refused when the person's answer neither names the item nor
    contains a negation. Off the statement doors (an import, an edit) and for an
    empty answer it is the identity: there is no answer to read."""
    answer = statement_answer(new_info, source)
    if answer is None or not answer.strip() or not denials:
        return list(denials), []
    if answer_has_negation(answer):
        return list(denials), []
    kept: list[str] = []
    refused: list[str] = []
    for d in denials:
        (kept if answer_names_item(d, answer) else refused).append(d)
    if refused:
        logger.info(
            "reconcile stance: %d denial(s) refused — the answer names neither the "
            "item nor a negation (#853 shape 1); kept as stance vetoes, written on "
            "the turn's record, the topic stays open", len(refused),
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

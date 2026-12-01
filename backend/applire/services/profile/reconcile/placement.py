# Copyright (C) 2026 Tobias Rosenbaum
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

"""The person's answers to "which employer was that?" (Sorbet security-and-gate-2,
wave 3 item 4; MD-SG15).

The merge asks that question for a clause the answer ties to no entry (prompt
rule 3) and puts the clause in the ask's context as ``statement``. This module
holds the FACTS around that ask; every judgement stays with the merge:

* :func:`stamp_turn` — the turn the ask came from (the question and the
  person's answer), set by code on the ask's context as ``placement_turn`` so
  the card answer can re-read the person's own words. The model cannot set it
  (``ops.CODE_ONLY_CONTEXT_KEYS``).
* :func:`placement_of` — the reply the person gave on the card, as the
  ``placement`` input key of that re-read.
* :func:`earlier_placements` — the recorded replies
  (``metadata.placement_answers``), carried by every later merge so a declined
  placement stays unplaced and a named one keeps its employer.

ADR-062 cl. 1: nothing here decides whether a reply named an employer or
declined; the merge reads the reply.
"""
from __future__ import annotations

from typing import Any

#: The input keys the merge prompt names (rule 3).
PLACEMENT_KEY = "placement"
EARLIER_PLACEMENTS_KEY = "earlier_placements"
#: The code-set context key of a placement ask.
PLACEMENT_TURN_KEY = "placement_turn"
#: Recorded answers kept on the profile, and the newest of them each merge reads.
KEPT = 20
RENDERED = 10


def statement_of(confirmation: Any) -> str | None:
    """The clause a MODEL-emitted placement ask is about, or None.

    ``statement`` is what the prompt asks for; ``facts`` is the key the merge
    used for the same clause before the prompt named one (gate log, 2026-11-30).
    A code-built ask (it carries option keys or a ``kind``) is never one.
    """
    data = confirmation.model_dump() if hasattr(confirmation, "model_dump") else confirmation
    if not isinstance(data, dict) or data.get("option_keys"):
        return None
    context = data.get("context") or {}
    if not isinstance(context, dict) or context.get("kind"):
        return None
    for key in ("statement", "facts"):
        value = context.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def stamp_turn(ambiguities: list[Any], *, question: str | None, answer: str) -> None:
    """Attach the turn to every model-emitted placement ask of it (in place)."""
    for amb in ambiguities:
        if statement_of(amb) is None:
            continue
        context = amb.context if isinstance(amb.context, dict) else {}
        context[PLACEMENT_TURN_KEY] = {"question": question or "", "answer": answer}
        amb.context = context


def turn_of(confirmation: dict) -> dict | None:
    """The stamped turn of a placement ask, or None."""
    turn = (confirmation.get("context") or {}).get(PLACEMENT_TURN_KEY)
    if isinstance(turn, dict) and isinstance(turn.get("answer"), str) and turn["answer"].strip():
        return turn
    return None


def placement_of(statement: str, reply: str) -> dict[str, str]:
    return {"statement": statement, "answer": reply}


def earlier_placements(profile: Any) -> list[dict[str, str]]:
    """The newest recorded replies, oldest first, as the merge reads them."""
    metadata = getattr(profile, "metadata", None)
    answers = list(getattr(metadata, "placement_answers", None) or [])
    return [{"statement": a.statement, "answer": a.answer} for a in answers[-RENDERED:]]


def with_earlier_placements(new_info: dict, profile: Any) -> dict:
    """``new_info`` plus ``earlier_placements`` when the profile holds any."""
    earlier = earlier_placements(profile)
    if earlier:
        new_info[EARLIER_PLACEMENTS_KEY] = earlier
    return new_info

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


"""RULING I-5 (founder 2026-11-28): a refused denial keeps its topic open and
the interview asks it ONCE more, later in the same session.

RULING I-4 refuses a denial the answer does not name unless the answer is a
bare no ("never produced directly for food customers" for the item "direkte
Produktion für Lebensmittelkunden"). On its own that topic was already asked
again by the gap's normal follow-up. When the same answer also stored a named
denial (all 19 captured cases: IFS/BRC, Blockchain) the gap advanced and the
refused item was never asked again. This module is the topic bookkeeping that
closes that: one implementation, read by ``session.send_message``, which every
door that asks a next question goes through (the web interview, the gap
click, the agent's ``send_message`` and ``resolve_gap``).

* **Which topic.** A refused item belongs to the cluster whose member it names
  (``surface_present``). An item that names no member belongs to the gap whose
  question this answer answered. Only the CURRENT gap is ever re-asked: an item
  that names another cluster's member never fires — that topic was either not
  asked in this session (RULING I-5) or already left behind.
* **When.** When the interview leaves the gap on a turn that refused an item
  of it and this session has not refused one of it before (a second refusal is
  the gap's own follow-up having asked it again already: a lone refused denial
  is still asked at most twice). The gap is appended to the session's queue
  (``critical_gaps``) — "later in the same session", after the other topics —
  and the question ceiling grows by that one question (the Q8-6 / F-1 queue
  precedent).
* **Budget.** ONE more question, never a second budget: it is queued only while
  the cluster has budget left, or when this session itself asked the gap more
  than once (a follow-up already spent it here). A single-answer session that
  starts on a spent budget (``resolve_gap``'s next call) never queues a
  question its next call would refuse.
* **The re-ask.** The question this answer answered, shown again word for
  word (``_cluster_question`` returns it: no new copy, no writer call). A
  freshly written question for the gap asked about the cluster's other open
  member instead of the refused topic (Luna 2 of 2 on the captured food turn:
  "packaging industry", not food), so the existing question is reused. Its
  answer follows the normal rules — a bare no or a naming
  denial is stored, anything else stays refused — and the interview then
  moves on: no follow-up, no probe, no third ask.

* **Which entry.** The queue holds the gap twice (the first ask and the
  re-ask), and other asks are inserted right after the current cluster
  (bullet-replace, scope, leadership kind). The re-ask is therefore recorded
  as the gap's N-th OCCURRENCE in ``critical_gaps``, never as an index: an
  insertion in front of it moves its index, not its occurrence (delivery run
  3, cross3 at the agent door: stored indices 9 and 10, the re-asks stood at 11
  and 12, and a fresh writer question was asked both times).

The testimony and claims doors have no next question: their refused items go
back in the response's ``refused`` note, unchanged.
"""
from __future__ import annotations

from typing import Any

#: ``{gap_id: index in critical_gaps}`` — the re-ask queued for that gap.
QUEUED_KEY = "refusal_reask"
#: Gap ids on which a turn of THIS session refused a denial.
SEEN_KEY = "refusal_seen"
#: ``{gap_id: answered turns in this session}``.
TURNS_KEY = "gap_turns_here"
#: ``{gap_id: the question text the refusing answer answered}``.
QUESTION_KEY = "refusal_reask_question"


def count_turn(state: dict, gap: str) -> int:
    """Count one answered turn on ``gap`` in this session; return the count."""
    turns = dict(state.get(TURNS_KEY) or {})
    turns[gap] = int(turns.get(gap) or 0) + 1
    state[TURNS_KEY] = turns
    return turns[gap]


def is_reask_turn(state: dict, gap: str, idx: int) -> bool:
    """This turn answers the queued re-ask of ``gap``: the entry at ``idx`` is
    ``gap``'s queued occurrence (``{"nth": n}``). A session queued before the
    occurrence form stored the index itself (a bare int), read as before."""
    queued = (state.get(QUEUED_KEY) or {}).get(gap)
    if isinstance(queued, bool):
        return False
    if isinstance(queued, int):
        return queued == idx
    if not isinstance(queued, dict) or not isinstance(queued.get("nth"), int):
        return False
    ids = state.get("critical_gaps") or []
    if not isinstance(idx, int) or not 0 <= idx < len(ids) or ids[idx] != gap:
        return False
    return ids[: idx + 1].count(gap) == queued["nth"]


def _members(cluster: Any) -> list[str]:
    if not isinstance(cluster, dict):
        return []
    out = [*(cluster.get("gaps") or []), *(cluster.get("jd_skills") or [])]
    return [m for m in dict.fromkeys(str(m) for m in out if m) if m.strip()]


def _names_member(item: str, cluster: Any) -> bool:
    from applire.services.ats_audit import _norm, surface_present

    text = _norm(item or "")
    return bool(text) and any(surface_present(m, text) for m in _members(cluster))


def topic_of(item: str, current_gap: str, clusters_by_id: dict) -> str | None:
    """The gap the refused ``item`` is about: the current one when it names a
    current member or no member at all, else the other cluster it names."""
    if _names_member(item, clusters_by_id.get(current_gap)):
        return current_gap
    for cid, cluster in clusters_by_id.items():
        if cid != current_gap and _names_member(item, cluster):
            return cid
    return current_gap


def note_refusal(state: dict, gap: str, refused: list[str], clusters_by_id: dict) -> bool:
    """Record this turn's refusals; True when one is about ``gap`` and it is
    the FIRST turn of this session that refused one of it."""
    mine = [r for r in refused or [] if isinstance(r, str) and r.strip()
            and topic_of(r, gap, clusters_by_id) == gap]
    if not mine:
        return False
    seen = list(state.get(SEEN_KEY) or [])
    first = gap not in seen
    if first:
        state[SEEN_KEY] = [*seen, gap]
    return first


def should_queue(state: dict, gap: str, *, first_refusal: bool, budget_left: int,
                 asks_here: int, reask_turn: bool, excluded: bool) -> bool:
    """Whether leaving ``gap`` now queues its one re-ask."""
    if not first_refusal or reask_turn or excluded:
        return False
    if gap in (state.get(QUEUED_KEY) or {}):
        return False
    return budget_left > 0 or asks_here >= 2


def queue(state: dict, gap: str, question: str | None) -> None:
    """Append the gap's re-ask to the session's queue (one more question),
    keeping the question the refusing answer answered."""
    ids = [*(state.get("critical_gaps") or []), gap]
    state["critical_gaps"] = ids
    state[QUEUED_KEY] = {**(state.get(QUEUED_KEY) or {}), gap: {"nth": ids.count(gap)}}
    if isinstance(question, str) and question.strip():
        state[QUESTION_KEY] = {**(state.get(QUESTION_KEY) or {}), gap: question}
    state["hard_ceiling"] = int(state.get("hard_ceiling") or 0) + 1


def reask_question(state: dict) -> str | None:
    """The question to show when the session's current entry is a queued
    re-ask: the one the refusing answer answered, word for word."""
    idx = state.get("current_gap_index")
    ids = state.get("critical_gaps") or []
    if not isinstance(idx, int) or not 0 <= idx < len(ids):
        return None
    gap = ids[idx]
    if not is_reask_turn(state, gap, idx):
        return None
    return (state.get(QUESTION_KEY) or {}).get(gap)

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

"""The two closed answers of a requirement question (ADR-089 amended 2026-12-26,
RULING small-1 = C, #890): "Trifft nicht zu" and "Überspringen".

* A closed answer is an action of its own (``closed_answer`` on the REST body and
  on MCP ``send_message``), never a word sent as an answer: "überspringen" typed
  ends the interview (``interview/signals.py``), and that stays so.
* ``skip`` writes nothing: no profile change, no denial, no ledger row, no
  charge on the topic's budget. The topic is left for this session.
* ``does_not_apply`` records a no for what the question on screen asked about,
  and only for that (:func:`concepts_asked`). It is written by the recorder a
  typed no uses (:func:`record_no`), so the denial check on a held item (GB-22),
  the skill demotion and "Zurücknehmen" on the profile apply unchanged.

What is offered and what a no covers are facts read off the session state
(ADR-062 clause 1); no model is asked.
"""
from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING, Any

from applire.services.ats_audit import _fold_variants, _norm
from applire.services.interview import no_example
from applire.services.interview.scope_question import (
    is_leadership_kind_cluster,
    is_scope_cluster,
    kind_entry_key,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from applire.models.profile import MasterProfile
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

DOES_NOT_APPLY = "does_not_apply"
SKIP = "skip"

#: Session state: how many questions were skipped (they were asked, not answered).
SKIPPED_COUNT_KEY = "questions_skipped"
#: Session state: the roles whose leadership-kind question was skipped. Not planned
#: again in this session; a later one may ask (unlike an answered one).
KIND_SKIPPED_KEY = "kind_skipped"

_NO_LABEL = {"de": "Trifft nicht zu", "en": "Does not apply"}
_SKIP_TEXT = {"de": "(Frage übersprungen)", "en": "(question skipped)"}


class ClosedAnswerNotOffered(ValueError):
    """The question on screen does not offer this closed answer. Nothing was
    read or written."""

    def __init__(self) -> None:
        super().__init__(
            "closed_answer is not offered on this question (see closed_answers on the last result)"
        )


class ClosedAnswerTakesNoText(ValueError):
    """A closed answer came with a text, an outcome or ``no_figure``."""

    def __init__(self) -> None:
        super().__init__("closed_answer goes alone: leave message empty and no_figure unset")


class QuestionChanged(ValueError):
    """The ``question`` the caller answers is no longer the one on screen (a
    repeated click): nothing was recorded."""

    def __init__(self) -> None:
        super().__init__("the question on screen has changed; nothing was recorded")


def _current(state: dict) -> tuple[str | None, dict]:
    ids = state.get("critical_gaps") or []
    idx = state.get("current_gap_index")
    if not isinstance(idx, int) or not 0 <= idx < len(ids):
        return None, {}
    cluster = (state.get("gap_clusters_by_id") or {}).get(ids[idx])
    return ids[idx], cluster if isinstance(cluster, dict) else {}


def _open_members(cluster: dict) -> list[str]:
    """The topic's open requirements as the session holds them."""
    outcome = cluster.get("outcome") if isinstance(cluster.get("outcome"), dict) else {}
    settled = {_norm(str(m)) for k in ("covered", "declined") for m in outcome.get(k) or []}
    out: dict[str, str] = {}
    for member in cluster.get("gaps") or []:
        key = _norm(str(member or ""))
        if key and key not in settled:
            out.setdefault(key, str(member).strip())
    return list(out.values())


def named_in(question: str, members: list[str]) -> list[str]:
    """The ``members`` the question names as whole words, in topic order.

    Longest name first, and a matched stretch is used up: "Konsolidierung mit
    LucaNet" in the question does not also name "LucaNet". A name that only
    occurs inside another word ("Produktion" in "Produktionsleiter") is not
    named. A miss keeps the requirement open, which is the safe direction: a
    no is only ever recorded for what the person read."""
    text = _norm(question or "")
    named: set[str] = set()
    for member in sorted(members, key=lambda m: -len(_norm(m))):
        for form in sorted(_fold_variants(_norm(member)), key=len, reverse=True):
            if not form:
                continue
            pattern = r"(?<!\w)" + re.escape(form) + r"(?:e|en|er|es|n|s)?(?!\w)"
            if re.search(pattern, text):
                named.add(member)
                text = re.sub(pattern, " \x1e ", text)
                break
    return [m for m in members if m in named]


def concepts_asked(state: dict | None) -> list[str]:
    """What "does not apply" would record for the question on screen; ``[]``
    when that is not known, and then it is not offered."""
    state = state or {}
    gap, cluster = _current(state)
    if gap is None or state.get("mode") != "targeted" or is_scope_cluster(cluster):
        return []
    pending = state.get(no_example.PENDING_KEY)
    if isinstance(pending, dict) and pending.get("gap") == gap:
        item = str(pending.get("item") or "").strip()
        return [item] if item else []
    if state.get("probing_gap") == gap:
        return []  # the retired ADR-064 question: only in a session begun before I-4
    members = _open_members(cluster)
    if len(members) == 1:
        return members
    return named_in(str(state.get("current_question") or ""), members)


def offered(
    state: dict | None, *, gap_question: bool, any_question: bool
) -> tuple[list[str], list[str]]:
    """``(closed answers offered, concepts a no would record)``, from two facts
    of the session: ``any_question`` = a question of the interview's plan, never
    a dispute, a gate or a confirmation (skip); ``gap_question`` = one of those
    without fixed answers of its own (does not apply)."""
    concepts = concepts_asked(state) if gap_question else []
    return ([DOES_NOT_APPLY] if concepts else []) + ([SKIP] if any_question else []), concepts


def require(
    state: dict | None, answer: str, *, gap_question: bool, any_question: bool,
    question: str | None,
) -> list[str]:
    """Check a closed answer against the question on screen, before anything is
    read or written; returns the concepts a no records (``[]`` for a skip)."""
    if question is not None and _norm(question) != _norm(
        str((state or {}).get("current_question") or "")
    ):
        raise QuestionChanged()
    allowed, concepts = offered(state, gap_question=gap_question, any_question=any_question)
    if answer not in allowed:
        raise ClosedAnswerNotOffered()
    return concepts if answer == DOES_NOT_APPLY else []


def transcript_text(answer: str, concepts: list[str], lang: str) -> str:
    """The person's line in the transcript; for a no also the denial's
    ``statement``: the button's label and what it was about, no invented
    sentence."""
    if answer == SKIP:
        return _SKIP_TEXT.get(lang, _SKIP_TEXT["en"])
    return f"{_NO_LABEL.get(lang, _NO_LABEL['en'])}: {', '.join(concepts)}"


def leave_topic(state: dict, gap: str) -> None:
    """Skip: the topic is left for this session and nothing about it waits.

    ``skipped_gaps`` is what the plan already steps over (ruling K-1), so no
    follow-up and no queued re-ask brings the question back. A topic answered
    earlier in this session (the skipped question was its follow-up) keeps
    counting as worked."""
    for key in (no_example.PENDING_KEY, no_example.OWED_KEY, "deferred_follow_up",
                "probing_concept", "probing_gap"):
        state.pop(key, None)
    cluster = (state.get("gap_clusters_by_id") or {}).get(gap)
    if is_leadership_kind_cluster(cluster):
        state[KIND_SKIPPED_KEY] = [
            *(state.get(KIND_SKIPPED_KEY) or []),
            *(kind_entry_key(e) for e in cluster.get("entries") or [] if isinstance(e, dict)),
        ]
    if gap not in (state.get("skipped_gaps") or []):
        state["skipped_gaps"] = [*(state.get("skipped_gaps") or []), gap]
    answered = any(
        isinstance(t, dict) and t.get("cluster_id") == gap for t in state.get("cluster_turns") or []
    )
    if answered and gap not in (state.get("addressed_gaps") or []):
        state["addressed_gaps"] = [*(state.get("addressed_gaps") or []), gap]
    state[SKIPPED_COUNT_KEY] = int(state.get(SKIPPED_COUNT_KEY) or 0) + 1
    state["questions_asked"] = int(state.get("questions_asked") or 1) + 1


async def record_no(
    db: "AsyncSession",
    profile_record: "MasterProfile",
    concepts: list[str],
    *,
    statement: str,
    question: str,
    gap: str,
    session_id: uuid.UUID,
) -> "InterviewTurnResult":
    """Write the clicked no exactly as ``reconcile_interview_turn`` writes a
    typed one, minus the model call: an item the profile holds becomes the
    GB-22 question, every other one is recorded, a ``confirmed`` skill it names
    is demoted. Flushes, never commits: the turn's one commit persists it."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.commit import (
        CLOSED_NO_INTAKE,
        CommitProvenance,
        TurnGrounding,
        commit_ops,
    )
    from applire.services.profile.reconcile.confirmations import denial_check_confirmation
    from applire.services.profile.reconcile.denial_check import split_held_denials
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult
    from applire.services.profile.reconcile.stance import demote_ops_for_denials

    before = MasterProfileData.model_validate(profile_record.profile_json)
    # The check is remembered per sentence. A button always says the same one, so
    # the session is part of the key: a no clicked in a later interview is asked
    # about again instead of being dropped in silence.
    denials, contexts = split_held_denials(
        before, concepts,
        {"answer": f"{statement} [{session_id}]", "question": question}, "interview",
    )
    ops: list[Any] = [
        denial_check_confirmation(context={**c, "statement": statement}) for c in contexts
    ]
    ops += demote_ops_for_denials(before, denials)
    basis = profile_record.updated_at
    committed = await commit_ops(
        db, ops,
        CommitProvenance(
            source="interview", intake=CLOSED_NO_INTAKE, session_id=str(session_id), actor="candidate",
        ),
        record=profile_record,
        grounding=TurnGrounding(text=statement, question=question, gap=gap, denials=denials),
        snapshot=None,
    )
    moved = committed.record.updated_at
    return InterviewTurnResult(
        profile_dict=committed.record.profile_json,
        changes=committed.enrichment_record.changes,
        addressed=bool(committed.changes),
        pending_confirmations=committed.pending_confirmations,
        denial_recorded=bool(committed.denials),
        denied_concepts=list(denials),
        written_at=moved if moved != basis else None,
    )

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

"""Taking back a clicked "Trifft nicht zu", one requirement at a time
(ADR-089 amended 2026-12-26, #890).

Before the click's ledger write, :func:`remember` keeps what the click is about
to change: the requirement rows as they were, the topic's record, the question.
:func:`take_back` puts exactly that back for ONE requirement, without a model
call: the denial is withdrawn (the G-5 act of the profile page), its rows return
as they were and the published score is derived from the ledger by the shared
formula, the requirement is open in its topic again, and the click's charge on
the topic's budget is returned. While the interview runs, the question comes
back once at the end (the RULING I-5 queue), so the person can answer it. It
also works after the click ended the interview.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from applire.services.ats_audit import _norm
from applire.services.interview import closed_answers, refusal_reask

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from applire.models.profile import MasterProfile
    from applire.models.session import InterviewSession

#: Session state: one entry per clicked no that can still be taken back.
STATE_KEY = "closed_no"
#: Session state: the analysis row the end of the interview left. A later row was
#: graded for another reason, so nothing is published over it as "before".
END_ROW_KEY = "closed_no_end_row"
#: Session state (RULING RP-1): topics a no closed before they were asked. The plan
#: steps over them until the no is taken back.
RULED_OUT_KEY = "ruled_out_topics"


class NothingToTakeBack(LookupError):
    """This session holds no clicked no on that requirement (never clicked, or
    taken back already)."""

    def __init__(self) -> None:
        super().__init__("no clicked no on this requirement to take back")


def _about(row: Any, concept: str) -> bool:
    """The ledger row states ``concept`` or was ruled out by it."""
    from applire.services.profile.reconcile.stance import declared_denial_matches

    if not isinstance(row, dict):
        return False
    if _norm(str(row.get("denied_by") or "")) == _norm(concept):
        return True
    names = [row.get("concept"), *(row.get("surface_forms") or [])]
    return any(isinstance(n, str) and n and declared_denial_matches(n, [concept]) for n in names)


async def ledger_now(db: "AsyncSession", state: dict) -> list[dict]:
    """A copy of the session's requirement rows, for a door whose write moves them
    before it is known which no was stored (the answer to a denial check)."""
    from applire.models.gap import GapAnalysis

    gid = state.get("gap_analysis_id")
    row = await db.get(GapAnalysis, uuid.UUID(str(gid))) if gid else None
    return [dict(r) for r in (row.keyword_ledger if row is not None else None) or [] if isinstance(r, dict)]


async def remember(
    db: "AsyncSession", record: "InterviewSession", state: dict, *,
    gap: str, concepts: list[str], question: str, typed: bool = False,
    ledger: list[dict] | None = None,
) -> None:
    """Keep the state before the ledger seam of a turn that recorded a no
    (called after the denial is flushed, before anything reads it). ``typed``
    (RULING F-3): the no was part of an answer in words. Taking it back
    withdraws the no and reopens what it closed; the answer itself stays an
    answer (its charge, its place in the transcript, the count)."""
    from applire.models.gap import GapAnalysis
    from applire.services.gap_coverage import all_members, cluster_by_id

    if not concepts:
        return
    gid = state.get("gap_analysis_id")
    row = await db.get(GapAnalysis, uuid.UUID(str(gid))) if gid else None
    if ledger is None:
        ledger = await ledger_now(db, state)
    cluster = cluster_by_id(row.gap_clusters, gap) if row is not None else None
    members = {_norm(m) for m in all_members(cluster or {})}
    kept = [
        dict(r) for r in ledger
        if _norm(str(r.get("concept") or "")) in members or any(_about(r, c) for c in concepts)
    ]
    state[STATE_KEY] = [
        *(state.get(STATE_KEY) or []),
        {
            "gap": gap, "row_id": str(gid) if gid else None, "concepts": list(concepts), "question": question, "rows": kept,
            "open": [str(m) for m in (cluster or {}).get("gaps") or []],
            "session_known": typed or str(record.id) in (((cluster or {}).get("outcome") or {}).get("session_ids") or []),
            "turn": len(state.get("messages") or []) - 1,
            "charged": not typed, "typed": typed,
        },
    ]


def not_asked(state: dict | None) -> set[str]:
    """PURE. The topics the plan steps over: left by the person, or closed by a no
    of theirs (RULING RP-1)."""
    state = state or {}
    return {*(state.get("skipped_gaps") or []), *(state.get(RULED_OUT_KEY) or [])}


def keep_rows(state: dict, rows: list[dict]) -> None:
    """Add requirement rows, as they were before this turn's no closed them, to
    the no just remembered (a row the classifier bound to it by meaning)."""
    entries = list(state.get(STATE_KEY) or [])
    if not entries:
        return
    have = {_norm(str(r.get("concept") or "")) for r in entries[-1]["rows"]}
    more = [dict(r) for r in rows if _norm(str(r.get("concept") or "")) not in have]
    state[STATE_KEY] = [*entries[:-1], {**entries[-1], "rows": [*entries[-1]["rows"], *more]}]


async def settle_topics(db: "AsyncSession", state: dict, *, gap: str, profile_json: dict | None) -> None:
    """RULING RP-1 (2), (3): after the ledger seams of a turn that stored a no,
    every topic's record says what the no closed, not only the asked one's. A
    topic with a requirement left asks about the rest (its open members); one
    with none left is not asked. No model call, no commit."""
    from applire.models.gap import GapAnalysis
    from applire.services.denial_contradiction import writer_denials
    from applire.services.gap_coverage import apply_turn_outcome, classify_members, member_is_requirement

    gid = state.get("gap_analysis_id")
    entries = list(state.get(STATE_KEY) or [])
    row = await db.get(GapAnalysis, uuid.UUID(str(gid))) if gid else None
    if row is None or not row.keyword_ledger or not entries:
        return
    denied = [d for d in writer_denials(profile_json) if isinstance(d, dict) and d.get("concept")]
    here = dict(state.get("gap_clusters_by_id") or {})
    topics: dict[str, dict] = {}
    ruled_out = list(state.get(RULED_OUT_KEY) or [])
    questions = dict(state.get(refusal_reask.QUESTION_KEY) or {})
    clusters: list[Any] = []
    for cluster in row.gap_clusters or []:
        before = [str(m) for m in (cluster.get("gaps") or [])] if isinstance(cluster, dict) else []
        facts = classify_members(before, row.keyword_ledger, denied)
        gone = {m: "declined" for m in before if facts.get(m) == "declined"}
        # A question built from facts (a bar, a role) has no requirement a no names.
        if not gone or cluster.get("kind"):
            clusters.append(cluster)
            continue
        cid = str(cluster.get("id") or "")
        updated = apply_turn_outcome(
            cluster, gone, session_id="", keyword_ledger=row.keyword_ledger, charge=False)
        clusters.append(updated)
        mine = here.get(cid)
        if not isinstance(mine, dict):
            if cid != gap:
                topics[cid] = {"open": before, "asks": before}
            continue
        here[cid] = {**mine, "outcome": updated["outcome"], "coverage": updated.get("coverage")}
        if cid == gap:
            continue
        asks = [str(m) for m in mine.get("gaps") or []]
        topics[cid] = {"open": before, "asks": asks}
        shut = {_norm(m) for m in gone}
        left = [m for m in asks if _norm(m) not in shut]
        here[cid]["gaps"] = left
        # A question kept word for word would name what was just ruled out.
        questions.pop(cid, None)
        if cid not in ruled_out and not any(member_is_requirement(m, row.keyword_ledger) for m in left):
            ruled_out.append(cid)
    row.gap_clusters = clusters
    state["gap_clusters_by_id"] = here
    state[RULED_OUT_KEY] = ruled_out
    if questions != (state.get(refusal_reask.QUESTION_KEY) or {}):
        state[refusal_reask.QUESTION_KEY] = questions
    state[STATE_KEY] = [*entries[:-1], {**entries[-1], "topics": topics}]
    await db.flush()


def still_open(state: dict | None, profile_json: dict | None) -> list[str]:
    """PURE. What the receipt lists after a reload: the requirements of the last
    clicked no that are still recorded. One that the person withdrew on the
    profile page is no longer noted, so it is not listed."""
    entries = [e for e in (state or {}).get(STATE_KEY) or [] if isinstance(e, dict) and e.get("concepts")]
    if not entries:
        return []
    denied = {
        _norm(str(d.get("concept") or ""))
        for d in ((profile_json or {}).get("metadata") or {}).get("denied_concepts") or []
        if isinstance(d, dict)
    }
    return [c for c in entries[-1]["concepts"] if _norm(c) in denied]


async def requirements_closed(
    db: "AsyncSession", record: "InterviewSession", concepts: list[str]
) -> dict[str, list[str]]:
    """Per recorded no, the requirements it closes NOW, in the posting's words,
    read from the current analysis (the end of the interview may have graded a
    new row). A no can close several: they are named together, because taking it
    back reopens them together."""
    from applire.services import gap as gap_svc

    if not concepts or record.job_analysis_id is None:
        return {}
    row = await gap_svc._latest_gap_analysis(record.job_analysis_id, db, user_id=record.user_id)
    denied = [r for r in (row.keyword_ledger if row is not None else None) or []
              if isinstance(r, dict) and r.get("status") == "denied" and r.get("concept")]
    out = {c: [str(r["concept"]) for r in denied if _about(r, c)] for c in concepts}
    return {c: names for c, names in out.items() if names}


async def open_receipt(
    db: "AsyncSession", record: "InterviewSession", profile_json: dict | None
) -> tuple[list[str], dict[str, list[str]]]:
    """``(closed_no_open, closed_no_requirements)`` for the session: every no the
    last such turn stored, by its own words, also while it closes no requirement
    (RULING RP-1), and what each one closes now."""
    concepts = still_open(record.state, profile_json)
    if not concepts:
        return [], {}
    closed = await requirements_closed(db, record, concepts)
    # Only what the no's own name does not already say.
    return concepts, {c: closed[c] for c in concepts if c in closed and closed[c] != [c]}


async def note_end_row(db: "AsyncSession", record: "InterviewSession") -> None:
    """After the end of the interview: which analysis row it left. No commit of
    its own when there is nothing to take back."""
    from applire.services import gap as gap_svc

    state = dict(record.state or {})
    if not state.get(STATE_KEY) or record.job_analysis_id is None:
        return
    row = await gap_svc._latest_gap_analysis(record.job_analysis_id, db, user_id=record.user_id)
    state[END_ROW_KEY] = str(row.id) if row is not None else None
    record.state = state
    await db.commit()


def restore_rows(ledger: list[Any] | None, before: list[dict], concept: str) -> list[Any]:
    """PURE. ``ledger`` with every row this no ruled out as it was before. A row
    that has another name after a recompute is found by the no it carries."""
    ledger = list(ledger or [])
    old = {_norm(str(r.get("concept") or "")): r for r in before}
    hit = [i for i, r in enumerate(ledger)
           if _about(r, concept) and r.get("status") == "denied"]
    if not hit:
        return ledger
    by_name = {i: old[k] for i in hit if (k := _norm(str(ledger[i].get("concept") or ""))) in old}
    used = {id(r) for r in by_name.values()}
    spare = [r for r in before if _about(r, concept) and id(r) not in used
             and not any(_norm(str(x.get("concept") or "")) == _norm(str(r.get("concept") or ""))
                         for x in ledger if isinstance(x, dict))]
    out: list[Any] = []
    for i, row in enumerate(ledger):
        if i in by_name:
            out.append(dict(by_name[i]))
        elif i in hit and spare:
            out.append(dict(spare.pop(0)))
        elif i in hit:
            # No earlier row for this name: unknown again, never a claim.
            out.append({**{k: v for k, v in row.items() if k != "denied_by"},
                        "status": "gap", "claimable": False, "evidence": ""})
        else:
            out.append(row)
    return out


async def _withdraw(db: "AsyncSession", profile: "MasterProfile", concept: str) -> None:
    """The profile page's "Zurücknehmen" (G-5). When the click also parked a
    question about this no (an imported CV names it), its answer "the CV is
    right" is the same act and closes the question."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.commit import UN_DENIAL_INTAKE, CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import ResolveConfirmation, WithdrawDenial
    from applire.services.profile.reconcile.stance import CV_HOLDS

    meta = MasterProfileData.model_validate(profile.profile_json).metadata
    ask = next(
        (c for c in (meta.pending_confirmations if meta else [])
         if (c.context or {}).get("kind") == "denial_scope" and not getattr(c, "resolved", False)
         and _norm(str((c.context or {}).get("denial_concept") or "")) == _norm(concept)
         and CV_HOLDS in c.option_keys),
        None,
    )
    if ask is not None:
        op: Any = ResolveConfirmation(
            confirmation_id=ask.confirmation_id,
            chosen_option=ask.options[ask.option_keys.index(CV_HOLDS)],
        )
        intake = "confirmation_resolution"
    else:
        op, intake = WithdrawDenial(concept=concept), UN_DENIAL_INTAKE
    await commit_ops(
        db, [op], CommitProvenance(source="manual_edit", intake=intake, actor="candidate"),
        record=profile, grounding=None, snapshot=None, llm_provider=None,
    )


#: What an analysis row publishes from its ledger, by the shared formula's names.
_SCORE_FIELDS = (
    "match_score", "category_a", "category_b", "category_c",
    "critical_gaps", "minor_gaps", "requirement_breakdown",
)
_PUBLISHED = (*_SCORE_FIELDS, "strengths", "keyword_gaps", "keyword_ledger", "gap_clusters")


def _restore_row(
    row: Any, entry: dict, concept: str, profile_json: dict, session_id: str
) -> dict[str, tuple[dict, bool]]:
    """One analysis row's requirement rows and topic records as before the no,
    for ``concept``; returns per topic its record and whether a requirement is
    open again. The score is untouched."""
    from applire.services.denial_contradiction import writer_denials
    from applire.services.gap_coverage import apply_turn_outcome, classify_members, cluster_by_id
    from applire.services.keyword_ledger import assert_claimable_backed

    ledger, _ = assert_claimable_backed(
        restore_rows(row.keyword_ledger, entry["rows"], concept), profile_json,
        seam="closed no taken back",
    )
    row.keyword_ledger = ledger
    denied = [d for d in writer_denials(profile_json) if isinstance(d, dict) and d.get("concept")]
    topics = {entry["gap"]: entry["open"], **{c: t["open"] for c, t in (entry.get("topics") or {}).items()}}
    out: dict[str, tuple[dict, bool]] = {}
    for cid, was_open in topics.items():
        cluster = cluster_by_id(row.gap_clusters, cid)
        if cluster is None:
            continue
        updated = apply_turn_outcome(
            cluster, classify_members(was_open, ledger, denied),
            session_id="", keyword_ledger=ledger, charge=False,
        )
        outcome = dict(updated["outcome"])
        if cid == entry["gap"]:
            if entry["charged"]:
                outcome["asked"] = max(0, int(outcome.get("asked") or 0) - 1)
            if not entry["concepts"] and not entry["session_known"]:
                outcome["session_ids"] = [s for s in outcome.get("session_ids") or [] if s != session_id]
        # The topic lists its open requirements in the order it had.
        order = {_norm(m): i for i, m in enumerate(was_open)}
        gaps = sorted(updated.get("gaps") or [], key=lambda m: order.get(_norm(str(m)), len(order)))
        reopened = bool({_norm(m) for m in gaps} - {_norm(str(m)) for m in cluster.get("gaps") or []})
        updated = {**updated, "outcome": outcome, "gaps": gaps}
        row.gap_clusters = [updated if c is cluster else c for c in row.gap_clusters or []]
        out[cid] = (updated, reopened)
    return out


async def _restore_analysis(
    db: "AsyncSession", record: "InterviewSession", entry: dict, concept: str,
    profile: "MasterProfile", *, was_current: bool, void: bool,
) -> dict[str, tuple[dict, bool]]:
    """The analysis as before the click, for this requirement; returns the
    topics' records (:func:`_restore_row`). While the interview runs, the click's row is the job's row
    and its score was never moved (a turn moves rows, the score follows at the
    end). After the end there is a newer row: its score is derived again; and
    when nothing else of the interview counts (``void``), it publishes exactly
    what the click's row did. A row that neither the click nor the end of this
    interview left was graded later, from a profile that may say more: the no
    leaves it, nothing older is published over it, and it stays marked as out of
    date, so the next read grades it."""
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from applire.services import gap as gap_svc
    from applire.services.match_score import compute_match_score_from_ledger

    latest = await gap_svc._latest_gap_analysis(record.job_analysis_id, db, user_id=record.user_id)
    if latest is None:
        return {}
    clicked = await db.get(GapAnalysis, uuid.UUID(entry["row_id"])) if entry["row_id"] else None
    same = clicked is None or clicked.id == latest.id
    own = same or str(latest.id) == str((record.state or {}).get(END_ROW_KEY))
    updated: dict[str, tuple[dict, bool]] = {}
    if not same:
        updated = _restore_row(clicked, entry, concept, profile.profile_json, str(record.id))
    if not same and own and void:
        for field in _PUBLISHED:
            setattr(latest, field, getattr(clicked, field))
    else:
        updated = _restore_row(latest, entry, concept, profile.profile_json, str(record.id))
        if not same:
            scored = compute_match_score_from_ledger(latest.keyword_ledger)
            for field in _SCORE_FIELDS:
                setattr(latest, field, scored[field])
    job = await db.get(JobAnalysis, record.job_analysis_id)
    if job is not None and own:
        # The row states this profile again: the next read must not grade it anew.
        gap_inputs = gap_svc._gap_inputs_fingerprint(job, profile)
        if was_current or latest.gap_inputs_fingerprint == gap_inputs:
            latest.gap_inputs_fingerprint = gap_inputs
            latest.input_fingerprint = gap_svc._input_fingerprint(job, profile)
    await db.flush()
    return updated


async def take_back(
    db: "AsyncSession", record: "InterviewSession", profile: "MasterProfile", concept: str,
) -> dict[str, Any]:
    """Take back ONE clicked no. One commit. ``{"concept", "remaining",
    "asked_again", "profile_updated_at"}``."""
    from applire.models.job import JobAnalysis
    from applire.services import gap as gap_svc

    state = dict(record.state or {})
    entries = [dict(e) for e in state.get(STATE_KEY) or []]
    entry = next(
        (e for e in reversed(entries) if any(_norm(c) == _norm(concept) for c in e["concepts"])), None
    )
    if entry is None:
        raise NothingToTakeBack()
    named = next(c for c in entry["concepts"] if _norm(c) == _norm(concept))
    entry["concepts"] = [c for c in entry["concepts"] if c != named]
    last = not entry["concepts"]

    was_current = False
    if record.job_analysis_id is not None:
        row = await gap_svc._latest_gap_analysis(record.job_analysis_id, db, user_id=record.user_id)
        job = await db.get(JobAnalysis, record.job_analysis_id)
        was_current = (
            row is not None and job is not None
            and row.input_fingerprint == gap_svc._input_fingerprint(job, profile)
        )
    meta = (profile.profile_json or {}).get("metadata") or {}
    if any(_norm(str(d.get("concept") or "")) == _norm(named)
           for d in meta.get("denied_concepts") or [] if isinstance(d, dict)):
        await _withdraw(db, profile, named)
    gap = entry["gap"]
    typed = bool(entry.get("typed"))
    if last and typed:
        entries = [e for e in entries if e is not entry]
    elif last:
        # Nothing of the click is left: the topic was not worked by it.
        state["cluster_turns"] = [
            t for t in state.get("cluster_turns") or []
            if not (isinstance(t, dict) and t.get("cluster_id") == gap and t.get("a") == entry["turn"])
        ]
        if not any(t.get("cluster_id") == gap for t in state["cluster_turns"]):
            state["addressed_gaps"] = [g for g in state.get("addressed_gaps") or [] if g != gap]
        entries = [e for e in entries if e is not entry]
        # RULING F-2: nor does its question count as an answered one.
        state[closed_answers.SKIPPED_COUNT_KEY] = int(state.get(closed_answers.SKIPPED_COUNT_KEY) or 0) + 1
    topics: dict[str, tuple[dict, bool]] = {}
    if record.job_analysis_id is not None:
        topics = await _restore_analysis(
            db, record, entry, named, profile, was_current=was_current,
            void=last and not entries and not state.get("cluster_turns"),
        )
    clusters = dict(state.get("gap_clusters_by_id") or {})
    ruled_out = list(state.get(RULED_OUT_KEY) or [])
    passed_over: list[str] = []
    for cid, (updated, reopened) in topics.items():
        mine = clusters.get(cid)
        if not isinstance(mine, dict):
            continue
        clusters[cid] = {**mine, "outcome": updated["outcome"], "coverage": updated.get("coverage")}
        if cid == gap:
            state["questions_per_gap"] = {
                **(state.get("questions_per_gap") or {}), gap: int(updated["outcome"].get("asked") or 0),
            }
        elif reopened:
            open_now = {_norm(str(m)) for m in updated.get("gaps") or []}
            clusters[cid]["gaps"] = [m for m in entry["topics"][cid]["asks"] if _norm(m) in open_now]
            if cid in ruled_out:
                ruled_out.remove(cid)
                passed_over.append(cid)
    state["gap_clusters_by_id"] = clusters
    state[RULED_OUT_KEY] = ruled_out
    # A no in words that closed nothing in the asked topic left that topic's answer
    # an answer: its question does not come back (RULING RP-1).
    here = not typed or topics.get(gap, ({}, False))[1]
    if typed and here and last:
        state["addressed_gaps"] = [g for g in state.get("addressed_gaps") or [] if g != gap]
    entry["charged"] = False
    asked_again = False
    if record.status != "complete":
        ahead = (state.get("critical_gaps") or [])[(state.get("current_gap_index") or 0) + 1:]
        if here:
            if gap not in ahead:
                refusal_reask.queue(state, gap, entry["question"])
            asked_again = True
        for cid in passed_over:
            # The plan had stepped over it: it is asked after the others.
            if cid not in ahead:
                state["critical_gaps"] = [*state["critical_gaps"], cid]
            asked_again = True
    state[STATE_KEY] = entries
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(profile)
    return {
        "concept": named, "remaining": entry["concepts"], "asked_again": asked_again,
        "profile_updated_at": profile.updated_at,
    }

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Issue 859, ruling R2-8 (ADR-089 cl. 5 amended 2026-12-26): a grade a word match set before
the change loses its protection at the next check unless its own evidence passes a check.
The other side: a grade with a quote, a right answer and an agent's statement are never lost
to one model verdict."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from applire.schemas.gap import GapAnalysisResponse
from applire.services import ledger_regrade as lr
from tests.support.ledger_859 import (  # noqa: F401 - db is a fixture
    _OLD, _TurnProvider as _Provider, _REAL, _TRAP, _profile, _row, _seed, _status, _stored, db,
)

_QUESTION = "Have you worked with ECMO?"
_NO = "No, I have no intensive care experience with ECMO."
_VAULT = _profile(_REAL, _TRAP, skills=("Redis",))
_ANSWERS = {_NO: _QUESTION}


def _old(concept, evidence, status="direct", **kw):
    return _row(concept, status, evidence=evidence, **kw)


@pytest.mark.parametrize("row,source", [
    (_old("Kubernetes", _TRAP, listed_only=False), "stamp"),
    (_old("Kubernetes", "a line since deleted", listed_only=True), "stamp"),
    (_old("Kubernetes", _TRAP), "entry"),
    (_old("ECMO", _NO), "answer"),
    # protected
    (_old("Redis", "Redis", listed_only=True), None),
    (_old("Kubernetes", _TRAP, listed_only=False, backing={"quote": _TRAP}), None),
    (_old("Kubernetes", _TRAP, listed_only=False, evidence_checked=True), None),
    (_old("Kubernetes", "The agent states: ran three clusters."), None),
    (_old("Kubernetes", ""), None),
    (_row("Kubernetes", evidence=_TRAP), None),
    (_old("Team of 20", _NO, bar={"kind": "headcount", "value": 20}), None),
])
def test_which_rows_are_concerned_is_read_from_facts(row, source):
    assert lr.source_of(row, _VAULT, _ANSWERS) == source


def test_an_answer_is_paired_with_the_question_before_it():
    state = {"messages": [{"role": "assistant", "content": "A?"}, {"role": "user", "content": " yes\n three years "},
                          {"role": "assistant", "content": "B?"}, {"role": "user", "content": "no"}]}
    assert lr.answers_of([state, None, {}]) == {"yes three years": "A?", "no": "B?"}


async def _check(db, prov, old, *, fresh="gap", previous_profile=None, now=None, sessions=(), scope=True, clusters=()):
    """POST /gaps/refresh on a stored comparison whose rows are *old*; the classifier says
    *fresh* for each. Returns the new row's response."""
    from applire.models.session import InterviewSession
    from applire.ownership import owner_context
    from applire.services.gap import AnswerScope, _input_fingerprint, analyze_gaps
    from datetime import datetime, timezone

    now = now or _VAULT
    job, profile, gap = await _seed(db, old, read=previous_profile or _VAULT, now=now)
    gap.input_fingerprint = _input_fingerprint(job, type("P", (), {"profile_json": previous_profile or _VAULT})())
    gap.gap_clusters = [{"id": c, "label": c, "category": "C", "gaps": [c], "jd_skills": [c], "jd_context": "",
                         "outcome": {"asked": 1, "covered": [], "declined": [], "session_ids": []}, "coverage": "open"}
                        for c in clusters]
    for messages in sessions:
        db.add(InterviewSession(profile_id=profile.id, job_analysis_id=job.id, user_id=profile.user_id, mode="targeted", status="complete",
                                questions_asked=1, hard_ceiling=9, state={"messages": messages},
                                expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))
    await db.commit()
    grades = fresh if isinstance(fresh, dict) else {r["concept"]: fresh for r in old}
    reply = {"classifications": [
        {"requirement": c, "status": g, "reason": "fresh", "surface_forms": [c],
         **({"evidence_quote": _OLD} if g != "gap" else {})} for c, g in grades.items()], "strengths": [], "keyword_gaps": []}
    with owner_context(profile.user_id), patch(
        "applire.services.gap._prompt_context.aparse_json", new=AsyncMock(return_value=reply)
    ) as classifier, patch("applire.services.gap.cluster_gaps", new=AsyncMock()):
        out = await analyze_gaps(job.id, db, prov, answer_scope=AnswerScope(cluster_ids=tuple(clusters)) if scope else None,
                                 user_id=profile.user_id)
    out_calls = [c for c in classifier.await_args_list if c.args[1] == "gap_analysis:writer"]
    return out, len(out_calls)


def _by(out):
    return {r.concept: r.status for r in out.keyword_ledger}


@pytest.mark.asyncio
async def test_a_wrong_word_raise_drops_and_is_named(db):
    prov = _Provider({"Kubernetes": ("mention", "platform team")})
    out, _n = await _check(db, prov, [_old("Kubernetes", _TRAP, listed_only=False), _row("Go")])
    assert _by(out)["Kubernetes"] == "gap" and out.match_score == 0.0
    assert out.regraded_requirements == ["Kubernetes"]
    assert prov.calls[0][1] == ["Kubernetes"]
    assert prov.calls[0][0] == [{"id": "N1", "kind": "profile text", "text": _TRAP}]


@pytest.mark.asyncio
async def test_a_no_that_was_counted_as_met_drops_and_is_read_with_its_question(db):
    prov = _Provider({"ECMO": ("mention", "no intensive care")})
    out, _n = await _check(db, prov, [_old("ECMO", _NO)], sessions=[
        [{"role": "assistant", "content": _QUESTION}, {"role": "user", "content": _NO}]])
    assert _by(out) == {"ECMO": "gap"} and out.regraded_requirements == ["ECMO"]
    assert prov.calls[0][0] == [{"id": "N1", "kind": "answer in an interview", "question": _QUESTION, "text": _NO}]


@pytest.mark.asyncio
async def test_a_right_raise_the_fresh_run_missed_is_kept_and_never_checked_again(db):
    prov = _Provider({"Rust": ("done", "settlement")})
    out, _n = await _check(db, prov, [_old("Rust", _REAL, listed_only=False)])
    assert _by(out) == {"Rust": "direct"} and out.regraded_requirements == []
    from applire.models.gap import GapAnalysis

    stored = (await db.get(GapAnalysis, out.id)).keyword_ledger[0]
    assert stored["evidence_checked"] is True and lr.source_of(stored, _VAULT, {}) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("fresh,named", [("gap", ["Rust"]), ("partial", ["Rust"])])
async def test_less_keeps_partly_met(db, fresh, named):
    out, _n = await _check(db, _Provider({"Rust": ("less", "settlement")}), [_old("Rust", _REAL, listed_only=False)], fresh=fresh)
    assert _by(out) == {"Rust": "partial"} and out.regraded_requirements == named


@pytest.mark.asyncio
@pytest.mark.parametrize("prov", [_Provider(raises=RuntimeError("refused")), _Provider(reply={"verdicts": []})])
async def test_a_failed_check_keeps_the_old_grade(db, prov):
    out, _n = await _check(db, prov, [_old("Kubernetes", _TRAP, listed_only=False)])
    assert _by(out) == {"Kubernetes": "direct"} and out.regraded_requirements == []


@pytest.mark.asyncio
@pytest.mark.parametrize("old", [
    _old("Rust", _REAL, backing={"quote": _REAL, "unit_path": "work_experience[0].responsibilities[1]", "instrument": "quote"}),
    _old("Rust", "The agent states: wrote a settlement service in Rust."),
    _old("Redis", "Redis", listed_only=True),
])
async def test_a_proven_grade_and_an_agents_statement_survive_a_lower_verdict_without_a_call(db, old):
    prov = _Provider()
    out, _n = await _check(db, prov, [old], now=_profile(_REAL, _TRAP, "One more line.", skills=("Redis",)))
    assert list(_by(out).values()) == ["direct"] and prov.calls == []


@pytest.mark.asyncio
async def test_a_grade_the_fresh_run_confirms_costs_no_call(db):
    prov = _Provider()
    out, _n = await _check(db, prov, [_old("Rust", _REAL, listed_only=False)], fresh="direct")
    assert _by(out) == {"Rust": "direct"} and prov.calls == []


@pytest.mark.asyncio
async def test_an_unchanged_profile_is_checked_once_then_reused(db):
    from applire.ownership import owner_context
    from applire.models.gap import GapAnalysis
    from applire.services.gap import AnswerScope, analyze_gaps

    prov = _Provider({"Kubernetes": ("mention", "platform team")})
    out, runs = await _check(db, prov, [_old("Kubernetes", _TRAP, listed_only=False)])
    assert runs == 1
    row = await db.get(GapAnalysis, out.id)
    with owner_context(row.user_id), patch(
        "applire.services.gap._prompt_context.aparse_json", new=AsyncMock(side_effect=AssertionError("reused"))
    ):
        again = await analyze_gaps(row.job_analysis_id, db, prov, answer_scope=AnswerScope(), user_id=row.user_id)
    assert again.id == out.id and again.regraded_requirements == ["Kubernetes"]


@pytest.mark.asyncio
async def test_an_unchanged_profile_without_old_grades_is_reused_as_before(db):
    _out, runs = await _check(db, _Provider(), [
        _old("Rust", _REAL, backing={"quote": _REAL, "instrument": "quote"}), _old("Go", "The agent states: Go.")])
    assert runs == 0


def test_the_named_list_ends_when_the_row_is_met_again_or_denied():
    rows = [_row("A", regraded_from="direct"), _row("B", "partial", regraded_from="direct"),
            _row("C", "direct", regraded_from="direct"), _row("D", "denied", regraded_from="direct"), _row("E")]
    assert lr.regraded_requirements(rows) == ["A", "B"]


def test_the_mark_is_told_once():
    from applire.services.gap import _carried_row

    assert "regraded_from" not in _carried_row(_old("A", "x", "partial", regraded_from="direct"), _row("A"))

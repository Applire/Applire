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
"""RULING RP-1 (2026-12-26): a no said while another topic was asked stands in
the receipt on the next screen, closes what it names in the same turn, and its
topic is not asked, or only about the rest. Through the real REST route and the
agent door."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

from test_853_no_example_session import _cluster, _provider, _row, db  # noqa: E402, F401
from test_890_closed_answers import _facts, _start, _state_of  # noqa: E402
from test_tf6_other_facts import _app, _tool  # noqa: E402

LEAN, MES, API = "t-lean", "t-mes", "t-api"
_Q_LEAN, _Q_NEXT = "Tell me about lean production.", "NEXT"
_NO = "No. I have never worked with MES systems."


def _none():
    return {"asked": 0, "covered": [], "declined": [], "session_ids": [], "left_open": False}


async def _begin(db_, *mes_members, questions=(_Q_LEAN, _Q_NEXT, "THIRD", "FOURTH", "FIFTH")):
    """Lean is asked first; the second topic holds ``mes_members``; the third FastAPI."""
    ledger = [_row("Python", "direct", claimable=True), _row("Lean production"),
              *(_row(m) for m in mes_members), _row("FastAPI")]
    job, profile, row, created, writer = await _start(db_, *questions, ledger=ledger, clusters=[
        _cluster(LEAN, "Lean", ["Lean production"], outcome=_none()),
        _cluster(MES, "Shop floor", list(mes_members), outcome=_none()),
        _cluster(API, "API development", ["FastAPI"], outcome=_none()),
    ])
    assert created.current_gap_id == LEAN
    return profile, row, created, writer


def _typed(*nos):
    async def turn(db_, *, profile_record, gap, question, answer, session_id, **_kw):
        from applire.services.profile.commit import CommitProvenance, TurnGrounding, commit_ops
        from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

        c = await commit_ops(
            db_, [], CommitProvenance(source="interview", intake="interview", session_id=session_id, actor="candidate"),
            record=profile_record, snapshot=None,
            grounding=TurnGrounding(text=answer, question=question, gap=gap, denials=list(nos)),
        )
        return InterviewTurnResult(
            profile_dict=c.record.profile_json, changes=c.enrichment_record.changes, addressed=False,
            pending_confirmations=[], denial_recorded=True, denied_concepts=list(nos),
            written_at=c.record.updated_at,
        )
    return turn


def _judge(**bound):
    """The classifier: ``requirement=no`` binds a requirement to a recorded no."""
    p = MagicMock()
    p.aparse_json = AsyncMock(return_value={"classifications": [
        {"requirement": r.replace("_", " "), "status": "gap", "denied_by": by, "reason": "judged",
         "surface_forms": [r.replace("_", " ")]} for r, by in bound.items()
    ]})
    p.acomplete = AsyncMock(return_value="unused")
    return p


def _patches(nos, writer):
    return (
        patch("applire.services.session.reconcile_interview_turn", new=_typed(*nos)),
        patch("applire.services.session.question_generator_with_profile", new=writer),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    )


async def _post(db_, created, writer, path, body, *, nos=(), judge=None):
    a, b, c = _patches(nos, writer)
    with a, b, c:
        async with AsyncClient(
            transport=ASGITransport(app=_app(db_, judge or _judge())), base_url="http://test"
        ) as ac:
            url = f"/api/session/{created.session_id}{path}"
            r = await (ac.post(url, json=body) if body is not None else ac.get(url))
    assert r.status_code == 200, r.text
    return r.json()


def _status(ledger):
    return {r["concept"]: r["status"] for r in ledger}


def _topic(clusters, cid):
    return next(c for c in clusters if c["id"] == cid)


@pytest.mark.asyncio
async def test_a_no_about_another_topic_closes_it_now_and_it_is_not_asked(db):  # noqa: F811
    profile, row, created, writer = await _begin(db, "MES systems")
    out = await _post(db, created, writer, "/message", {"message": _NO}, nos=["MES systems"])
    assert out["closed_no_open"] == ["MES systems"]
    _pj, ledger, clusters = await _facts(db, profile, row)
    assert _status(ledger) == {
        "Python": "direct", "Lean production": "gap", "MES systems": "denied", "FastAPI": "gap"}
    assert _topic(clusters, MES)["gaps"] == [] and _topic(clusters, MES)["coverage"] == "declined"
    assert _topic(clusters, MES)["outcome"]["asked"] == 0, "it was never asked"
    # Its question is not asked: the interview goes on with the topic after it.
    assert out["current_gap_id"] == API and out["gaps_remaining"] == 1
    state = await _post(db, created, writer, "", None)
    assert state["closed_no_open"] == ["MES systems"] and state["gaps_remaining"] == 1


@pytest.mark.asyncio
async def test_a_topic_with_a_requirement_left_is_asked_about_the_rest(db):  # noqa: F811
    profile, row, created, writer = await _begin(db, "MES systems", "Shift handover")
    out = await _post(db, created, writer, "/message", {"message": _NO}, nos=["MES systems"])
    assert out["current_gap_id"] == MES
    rec = await _state_of(db, created.session_id)
    topic = rec.state["gap_clusters_by_id"][MES]
    assert topic["gaps"] == ["Shift handover"] and topic["outcome"]["declined"] == ["MES systems"]
    # What the question writer is given: the rest, and what must not be asked again.
    from applire.prompts.interview import build_question_prompt

    prompt = build_question_prompt(topic, profile.profile_json, [])
    assert "Constituent gaps: Shift handover\n" in prompt
    assert "Already declined by the candidate" in prompt and "MES systems" in prompt


@pytest.mark.asyncio
async def test_a_no_is_not_widened_without_the_classifiers_binding(db):  # noqa: F811
    profile, row, created, writer = await _begin(db, "Digitalisation of production")
    out = await _post(db, created, writer, "/message", {"message": _NO}, nos=["MES systems"])
    _pj, ledger, clusters = await _facts(db, profile, row)
    assert _status(ledger)["Digitalisation of production"] == "gap"
    assert _topic(clusters, MES)["gaps"] == ["Digitalisation of production"]
    assert out["current_gap_id"] == MES, "it is still asked"
    # The no is in the receipt by its own words, though it closed nothing.
    assert out["closed_no_open"] == ["MES systems"] and out["closed_no_requirements"] == {}
    back = await _post(db, created, writer, "/take-back-no", {"concept": "MES systems"})
    assert back["remaining"] == [] and back["asked_again"] is False, "nothing was closed, nothing comes back"
    pj, _l, _c = await _facts(db, profile, row)
    assert pj["metadata"]["denied_concepts"] == []
    rec = await _state_of(db, created.session_id)
    assert rec.state["critical_gaps"] == [LEAN, MES, API] and LEAN in rec.state["addressed_gaps"]


@pytest.mark.asyncio
async def test_what_the_classifier_binds_in_another_topic_is_closed_and_shown(db):  # noqa: F811
    profile, row, created, writer = await _begin(db, "Digitalisation of production")
    # Half met before: that is what taking the no back must bring back.
    row.keyword_ledger = [
        {**r, "status": "partial", "unbacked": "no_verifiable_quote"}
        if r["concept"] == "Digitalisation of production" else r for r in row.keyword_ledger]
    await db.commit()
    before = await _facts(db, profile, row)
    judge = _judge(Digitalisation_of_production="MES systems")
    out = await _post(db, created, writer, "/message", {"message": _NO}, nos=["MES systems"], judge=judge)
    assert judge.aparse_json.await_count == 1, "the call that existed, no further one"
    assert out["closed_no_open"] == ["MES systems"]
    assert out["closed_no_requirements"] == {"MES systems": ["Digitalisation of production"]}
    assert out["current_gap_id"] == API
    # Taken back: the requirement as before, and the topic the plan passed over is asked.
    back = await _post(db, created, writer, "/take-back-no", {"concept": "MES systems"})
    assert back["asked_again"] is True
    _pj, ledger, clusters = await _facts(db, profile, row)
    assert ledger == before[1]
    assert _topic(clusters, MES)["gaps"] == ["Digitalisation of production"]
    rec = await _state_of(db, created.session_id)
    assert rec.state["critical_gaps"] == [LEAN, MES, API, MES]
    assert rec.state["gap_clusters_by_id"][MES]["gaps"] == ["Digitalisation of production"]
    skip = await _post(db, created, writer, "/message", {"closed_answer": "skip"})
    assert skip["current_gap_id"] == MES and skip["question"] not in (_Q_LEAN, "")


@pytest.mark.asyncio
async def test_an_older_no_closes_nothing_elsewhere_in_this_turn(db):  # noqa: F811
    """The receipt lists this turn's nos, so only they may close another topic."""
    profile, row, created, writer = await _begin(db, "Digitalisation of production", "MES systems")
    await _post(db, created, writer, "/message", {"message": _NO}, nos=["Forklift licence"])
    judge = _judge(FastAPI="Forklift licence", Digitalisation_of_production="Forklift licence")
    await _post(db, created, writer, "/message", {"message": "No."}, nos=["MES systems"], judge=judge)
    _pj, ledger, _c = await _facts(db, profile, row)
    assert _status(ledger)["FastAPI"] == "gap"


@pytest.mark.asyncio
async def test_three_nos_in_one_answer_are_three_lines(db):  # noqa: F811
    profile, row, created, writer = await _begin(db, "MES systems", "Shift handover")
    nos = ["MES systems", "Shift handover", "Forklift licence"]
    out = await _post(db, created, writer, "/message", {"message": "None of these."}, nos=nos)
    assert out["closed_no_open"] == nos and out["current_gap_id"] == API
    # One is taken back: its topic is asked, about that one only.
    back = await _post(db, created, writer, "/take-back-no", {"concept": "Shift handover"})
    assert back["remaining"] == ["MES systems", "Forklift licence"] and back["asked_again"] is True
    rec = await _state_of(db, created.session_id)
    assert rec.state["gap_clusters_by_id"][MES]["gaps"] == ["Shift handover"]
    _pj, ledger, clusters = await _facts(db, profile, row)
    assert _status(ledger)["MES systems"] == "denied" and _status(ledger)["Shift handover"] == "gap"
    assert _topic(clusters, MES)["gaps"] == ["Shift handover"]
    await _post(db, created, writer, "/take-back-no", {"concept": "MES systems"})
    rec = await _state_of(db, created.session_id)
    assert rec.state["gap_clusters_by_id"][MES]["gaps"] == ["MES systems", "Shift handover"]
    assert rec.state["critical_gaps"].count(MES) == 2, "queued once, not twice"


@pytest.mark.asyncio
async def test_a_clicked_no_closes_the_same_name_in_another_topic(db):  # noqa: F811
    profile, row, created, writer = await _begin(db, "Lean production basics", "Shift handover")
    judge = _judge()
    out = await _post(db, created, writer, "/message", {"closed_answer": "does_not_apply"}, judge=judge)
    judge.aparse_json.assert_not_awaited()
    assert out["closed_answer_recorded"]["concepts"] == ["Lean production"]
    _pj, ledger, clusters = await _facts(db, profile, row)
    assert _status(ledger)["Lean production"] == "denied"
    assert _status(ledger)["Lean production basics"] == "denied"
    assert _topic(clusters, MES)["gaps"] == ["Shift handover"]
    assert out["closed_no_requirements"] == {} or "Lean production" in out["closed_no_requirements"]


@pytest.mark.asyncio
async def test_when_everything_left_is_ruled_out_the_interview_ends(db):  # noqa: F811
    profile, row, created, writer = await _begin(db, "MES systems")
    out = await _post(db, created, writer, "/message", {"message": "None."}, nos=["MES systems", "FastAPI"])
    assert out["complete"] is True and out["reason"] == "gaps_resolved"
    assert out["closed_no_open"] == ["MES systems", "FastAPI"]


@pytest.mark.asyncio
async def test_a_no_given_to_a_check_question_is_in_the_receipt_too(db):  # noqa: F811
    """"Does not apply" on something the profile shows is asked first; the yes to
    that no is a no like any other."""
    import copy

    from applire.models.profile import authorized_profile_write

    profile, row, created, writer = await _begin(db, "Lean production basics", "Shift handover")
    pj = copy.deepcopy(profile.profile_json)
    pj["work_experience"][0]["technologies"] = ["Lean production"]
    with authorized_profile_write():
        profile.profile_json = pj
    await db.commit()
    ask = await _post(db, created, writer, "/message", {"closed_answer": "does_not_apply"})
    assert ask["closed_answer_recorded"]["concepts"] == [] and len(ask["choices"]) == 2
    out = await _post(db, created, writer, "/message", {"message": ask["choices"][0]})
    assert out["closed_no_open"] == ["Lean production"]
    pj, ledger, clusters = await _facts(db, profile, row)
    assert [d["concept"] for d in pj["metadata"]["denied_concepts"]] == ["Lean production"]
    assert _status(ledger)["Lean production"] == "denied" and _topic(clusters, LEAN)["gaps"] == []
    # And the same name in another topic, which is asked about the rest.
    assert _status(ledger)["Lean production basics"] == "denied"
    assert out["current_gap_id"] == MES and _topic(clusters, MES)["gaps"] == ["Shift handover"]
    # Taken back: both open again as before the answer.
    back = await _post(db, created, writer, "/take-back-no", {"concept": "Lean production"})
    assert back["asked_again"] is True
    pj, ledger, clusters = await _facts(db, profile, row)
    assert pj["metadata"]["denied_concepts"] == []
    assert _status(ledger)["Lean production"] == _status(ledger)["Lean production basics"] == "gap"
    assert _topic(clusters, LEAN)["gaps"] == ["Lean production"]
    assert _topic(clusters, MES)["gaps"] == ["Lean production basics", "Shift handover"]


@pytest.mark.asyncio
async def test_a_question_kept_word_for_word_is_written_anew_for_the_rest(db):  # noqa: F811
    """A queued re-ask repeats its old question; when a no closed part of it, the
    old wording would ask about that part again."""
    from applire.services.interview import refusal_reask

    _profile, _row_, created, writer = await _begin(db, "MES systems", "Shift handover")
    rec = await _state_of(db, created.session_id)
    state = {**rec.state, "critical_gaps": [LEAN, MES]}
    refusal_reask.queue(state, MES, "MES systems and shift handover?")
    state["critical_gaps"] = [LEAN, MES]
    state[refusal_reask.QUEUED_KEY] = {MES: {"nth": 1}}
    rec.state = state
    await db.commit()
    out = await _post(db, created, writer, "/message", {"message": _NO}, nos=["MES systems"])
    assert out["current_gap_id"] == MES and out["question"] == _Q_NEXT


@pytest.mark.asyncio
async def test_the_agent_sees_and_takes_back_the_same(db):  # noqa: F811
    profile, row, created, writer = await _begin(db, "MES systems")
    a, b, c = _patches(["MES systems"], writer)
    with a, b, c:
        sid = str(created.session_id)
        out = json.loads(await _tool(db, "send_message", {"session_id": sid, "message": _NO}, _judge()))
        assert out["closed_no_open"] == ["MES systems"] and out["current_gap_id"] == API
        back = json.loads(await _tool(
            db, "send_message", {"session_id": sid, "message": "", "take_back": "MES systems"}, _judge()))
    assert back["asked_again"] is True
    _pj, ledger, _c = await _facts(db, profile, row)
    assert _status(ledger)["MES systems"] == "gap"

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

"""#890, RULING small-1 = C — the closed answers "Trifft nicht zu" and
"Überspringen" at the interview session (real ``send_message`` path, real
recorder; the reconcile call is a double that must never be reached).

Run:
    LLM_PROVIDER=mistral DATABASE_URL=sqlite+aiosqlite:///:memory: PYTHONPATH=backend \\
      python3 -m pytest tests/unit/test_890_closed_answers.py -q
"""

import copy
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select

for _p in (Path(__file__).parent, Path(__file__).parents[2] / "backend", Path(__file__).parents[2]):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from applire.services.interview.closed_answers import (  # noqa: E402
    ClosedAnswerNotOffered,
    ClosedAnswerTakesNoText,
    QuestionChanged,
    concepts_asked,
    named_in,
)
from test_853_no_example_session import (  # noqa: E402, F401 — db is a fixture
    _API,
    _INFRA,
    _cluster,
    _provider,
    _row,
    _seed,
    _writer,
    db,
)

_Q_BOTH = "Have you worked with Kubernetes or Terraform?"
_Q_ONE = "Tell me about your Kubernetes work."
_Q_API = "What have you built with FastAPI?"


def _state(question, members, **extra):
    cluster = extra.pop("cluster", None) or _cluster("c", "Topic", members)
    return {"mode": "targeted", "critical_gaps": ["c"], "current_gap_index": 0,
            "gap_clusters_by_id": {"c": cluster}, "current_question": question, **extra}


# ── what one click covers ────────────────────────────────────────────────────


@pytest.mark.parametrize("question,members,expected", [
    ("Hast du mit BRC oder der Lebensmittelindustrie gearbeitet?",
     ["BRC", "Verpackungsindustrie", "Lebensmittelindustrie"], ["BRC", "Lebensmittelindustrie"]),
    # A name inside a longer one is not named by it.
    ("Hast du Erfahrung mit Konsolidierung mit LucaNet?",
     ["LucaNet", "Konsolidierung mit LucaNet"], ["Konsolidierung mit LucaNet"]),
    # A name inside another word is not named.
    ("Wie hast du als Produktionsleiter gearbeitet?", ["Produktion", "Schichtplanung"], []),
    # An inflected form is.
    ("Welche Erfahrung hast du mit BI-Werkzeugen?", ["BI-Werkzeug", "Power BI"], ["BI-Werkzeug"]),
    ("Any C++ or C work?", ["C++", "Rust"], ["C++"]),
])
def test_named_in(question, members, expected):
    assert named_in(question, members) == expected


def test_one_open_requirement_is_what_the_question_is_about():
    assert concepts_asked(_state("In welchem Rahmen hast du geführt?", ["Teamleitung"])) == ["Teamleitung"]


def test_several_and_none_named_is_unknown():
    assert concepts_asked(_state("Wie hast du geführt?", ["Teamleitung", "Erste Führungserfahrung"])) == []


def test_a_settled_requirement_is_not_covered():
    cluster = _cluster("c", "Topic", ["Kubernetes", "Terraform"],
                       outcome={"asked": 1, "covered": ["Kubernetes"], "declined": [], "session_ids": []})
    assert concepts_asked(_state(_Q_BOTH, [], cluster=cluster)) == ["Terraform"]


def test_scope_question_and_guided_section_have_no_closed_no():
    assert concepts_asked(_state("Team of 120?", [], cluster={
        **_cluster("c", "Span", ["Span of 120"]), "kind": "scope"})) == []
    assert concepts_asked({**_state(_Q_ONE, ["Kubernetes"]), "mode": "guided"}) == []


def test_the_no_example_follow_up_is_about_its_item():
    assert concepts_asked(_state("Worked with it?", ["Kubernetes", "Terraform"],
                                 no_example_follow_up={"gap": "c", "item": "Kubernetes"})) == ["Kubernetes"]


# ── the session ──────────────────────────────────────────────────────────────


async def _start(db, *questions, **seed):
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    job, profile, row = await _seed(db, **seed)
    writer = _writer(*questions)
    with patch("applire.services.session.question_generator_with_profile", new=writer):
        created = await create_session(
            SessionCreateRequest(job_id=job.id, mode="targeted"), db, _provider())
    return job, profile, row, created, writer


async def _click(db, session_id, answer, writer, *, question=None, recompute=None, message="", **kw):
    from applire.services.session import send_message

    never = AsyncMock(side_effect=AssertionError("a closed answer never reaches the reconcile call"))
    with (
        patch("applire.services.session.reconcile_interview_turn", new=never),
        patch("applire.services.session.question_generator_with_profile", new=writer),
        patch("applire.services.session._judge_turn", new=AsyncMock(return_value={})),
        patch("applire.services.session.analyze_gaps", new=recompute or AsyncMock()),
    ):
        return await send_message(
            session_id, message, db, _provider(), closed_answer=answer, question=question, **kw)


async def _facts(db, profile, row):
    await db.refresh(profile)
    await db.refresh(row)
    return copy.deepcopy((profile.profile_json, row.keyword_ledger, row.gap_clusters))


async def _state_of(db, session_id):
    from applire.models.session import InterviewSession

    rec = (await db.execute(select(InterviewSession).where(InterviewSession.id == session_id))).scalar_one()
    await db.refresh(rec)
    return rec


@pytest.mark.asyncio
async def test_first_question_names_what_is_offered(db):
    *_, created, _w = await _start(db, _Q_BOTH)
    assert created.closed_answers == ["does_not_apply", "skip"]
    assert created.closed_answer_concepts == ["Kubernetes", "Terraform"]


@pytest.mark.asyncio
async def test_skip_writes_nothing_and_asks_the_next_topic(db):
    job, profile, row, created, writer = await _start(db, _Q_BOTH, _Q_API)
    before = await _facts(db, profile, row)
    resp = await _click(db, created.session_id, "skip", writer, question=_Q_BOTH)
    assert resp.complete is False and resp.question == _Q_API and resp.current_gap_id == _API
    assert resp.closed_answer_recorded.answer == "skip"
    assert resp.closed_answer_recorded.concepts == []
    assert await _facts(db, profile, row) == before, "no profile, ledger, denial or budget write"
    rec = await _state_of(db, created.session_id)
    assert _INFRA not in rec.state["addressed_gaps"] and rec.state["skipped_gaps"] == [_INFRA]
    assert not rec.state.get("cluster_turns")


@pytest.mark.asyncio
async def test_skipping_every_question_ends_the_interview(db):
    job, profile, row, created, writer = await _start(db, _Q_BOTH, _Q_API)
    before = await _facts(db, profile, row)
    await _click(db, created.session_id, "skip", writer)
    resp = await _click(db, created.session_id, "skip", writer)
    assert resp.complete is True and resp.reason == "gaps_resolved"
    assert resp.questions_asked == 0 and resp.gaps_resolved == 0
    assert resp.closed_answers == []
    assert await _facts(db, profile, row) == before
    assert (await _state_of(db, created.session_id)).status == "complete"


@pytest.mark.asyncio
async def test_no_records_only_what_the_question_named(db):
    job, profile, row, created, writer = await _start(db, _Q_ONE, _Q_API)
    resp = await _click(db, created.session_id, "does_not_apply", writer, question=_Q_ONE)
    assert resp.closed_answer_recorded.concepts == ["Kubernetes"]
    assert resp.denial_recorded is True and resp.changes_applied is False
    pj, ledger, clusters = await _facts(db, profile, row)
    denied = pj["metadata"]["denied_concepts"]
    assert [(d["concept"], d["statement"], d["source"]) for d in denied] == [
        ("Kubernetes", "Does not apply: Kubernetes", "interview")]
    status = {r["concept"]: r["status"] for r in ledger}
    assert status["Kubernetes"] == "denied" and status["Terraform"] == "gap"
    infra = next(c for c in clusters if c["id"] == _INFRA)
    assert infra["outcome"]["declined"] == ["Kubernetes"] and infra["gaps"] == ["Terraform"]
    assert infra["outcome"]["asked"] == 1
    # A no closes the topic (I-4, A1-R8-1), like a typed one: the next topic.
    assert resp.question == _Q_API and resp.current_gap_id == _API


@pytest.mark.asyncio
async def test_no_on_several_named_requirements_records_each(db):
    job, profile, row, created, writer = await _start(db, _Q_BOTH, _Q_API)
    resp = await _click(db, created.session_id, "does_not_apply", writer)
    assert resp.closed_answer_recorded.concepts == ["Kubernetes", "Terraform"]
    pj, *_ = await _facts(db, profile, row)
    assert [d["concept"] for d in pj["metadata"]["denied_concepts"]] == ["Kubernetes", "Terraform"]


@pytest.mark.asyncio
async def test_a_held_item_is_asked_about_before_anything_changes(db):
    from applire.models.profile import authorized_profile_write

    job, profile, row, created, writer = await _start(db, _Q_BOTH, _Q_API)
    pj = copy.deepcopy(profile.profile_json)
    pj["work_experience"][0]["technologies"] = ["Kubernetes"]
    with authorized_profile_write():
        profile.profile_json = pj
    await db.commit()
    resp = await _click(db, created.session_id, "does_not_apply", writer)
    assert resp.closed_answer_recorded.concepts == ["Terraform"]
    assert resp.pending_confirmations[0].context["concept"] == "Kubernetes"
    assert resp.pending_confirmations[0].option_keys == ["confirm_no", "worked_with"]
    assert resp.closed_answers == [], "a confirmation has its own answers"
    pj, ledger, _c = await _facts(db, profile, row)
    assert [d["concept"] for d in pj["metadata"]["denied_concepts"]] == ["Terraform"]
    assert {r["concept"]: r["status"] for r in ledger}["Kubernetes"] == "gap"
    with pytest.raises(ClosedAnswerNotOffered):
        await _click(db, created.session_id, "skip", writer)


@pytest.mark.asyncio
async def test_a_repeated_click_never_answers_the_next_question(db):
    job, profile, row, created, writer = await _start(db, _Q_BOTH, _Q_API)
    await _click(db, created.session_id, "skip", writer, question=_Q_BOTH)
    before = await _facts(db, profile, row)
    with pytest.raises(QuestionChanged):
        await _click(db, created.session_id, "does_not_apply", writer, question=_Q_BOTH)
    assert await _facts(db, profile, row) == before


@pytest.mark.asyncio
async def test_a_closed_answer_goes_alone(db):
    *_, created, writer = await _start(db, _Q_BOTH)
    with pytest.raises(ClosedAnswerTakesNoText):
        await _click(db, created.session_id, "skip", writer, message="text")
    with pytest.raises(ClosedAnswerTakesNoText):
        await _click(db, created.session_id, "skip", writer, no_figure=True)


@pytest.mark.asyncio
async def test_no_is_refused_when_its_scope_is_unknown(db):
    *_, created, writer = await _start(db, "How did you run your infrastructure?")
    assert created.closed_answers == ["skip"] and created.closed_answer_concepts == []
    with pytest.raises(ClosedAnswerNotOffered):
        await _click(db, created.session_id, "does_not_apply", writer)


@pytest.mark.asyncio
@pytest.mark.parametrize("word", ["skip", "überspringen"])
async def test_the_typed_word_still_ends_the_interview(db, word):
    from applire.services.session import send_message

    *_, created, writer = await _start(db, _Q_BOTH, _Q_API)
    with patch("applire.services.session.analyze_gaps", new=AsyncMock()):
        resp = await send_message(created.session_id, word, db, _provider())
    assert resp.complete is True and resp.reason == "user_ended"


@pytest.mark.asyncio
async def test_the_leadership_kind_question_can_be_skipped_and_does_not_come_back(db):
    """It has fixed answers of its own, so no "does not apply"; skipped, it is
    not planned again in this interview, and no role counts as asked."""
    from applire.models.profile import authorized_profile_write
    from applire.services import session as svc
    from applire.services.interview.scope_question import plan_leadership_kind

    job, profile, row, created, writer = await _start(db, _Q_BOTH, _Q_API)
    pj = copy.deepcopy(profile.profile_json)
    pj["work_experience"][0].update(id="w1", role="Team lead", team_size=6)
    with authorized_profile_write():
        profile.profile_json = pj
    rec = await _state_of(db, created.session_id)
    ids, cats, by_id = plan_leadership_kind(
        rec.state["critical_gaps"], rec.state["gap_categories"], rec.state["gap_clusters_by_id"], pj)
    kind = [i for i in ids if i not in rec.state["critical_gaps"]]
    assert len(kind) == 1
    rec.state = {**rec.state, "critical_gaps": ids, "gap_categories": cats, "gap_clusters_by_id": by_id,
                 "current_gap_index": ids.index(kind[0]), "current_question": "Which kind?",
                 svc.KIND_REPLAN_STATE_KEY: True}
    await db.commit()
    resp = await _click(db, created.session_id, "skip", writer, question="Which kind?")
    assert resp.current_gap_id != kind[0]
    rec = await _state_of(db, created.session_id)
    assert not rec.state.get(svc.KIND_ASKED_STATE_KEY)
    state = copy.deepcopy(rec.state)
    state["critical_gaps"] = [i for i in state["critical_gaps"] if i != kind[0]]
    await svc._replan_leadership_kind(state, pj, db, profile.user_id, 0)
    assert not [i for i in state["critical_gaps"] if "leadership" in i]


# ── taking one back ──────────────────────────────────────────────────────────


async def _take_back(db, session_id, concept):
    from applire.services.session import take_back_closed_no

    return await take_back_closed_no(session_id, concept, db)


def _published(row):
    from applire.services.interview.closed_answer_undo import _PUBLISHED

    return copy.deepcopy({f: getattr(row, f) for f in _PUBLISHED})


async def _start_fp(db, *questions, asked=0):
    """A session whose analysis row states exactly today's profile."""
    from applire.services import gap as g

    none = {"asked": 0, "covered": [], "declined": [], "session_ids": [], "left_open": False}
    job, profile, row, created, writer = await _start(db, *questions, clusters=[
        _cluster(_INFRA, "Cloud infrastructure", ["Kubernetes", "Terraform"],
                 outcome={**none, "asked": asked}),
        _cluster(_API, "API development", ["FastAPI"], outcome=dict(none)),
    ])
    # A stored profile has been through the committer once; the bare fixture not.
    from applire.services.profile.commit import CommitProvenance, commit_ops

    await commit_ops(db, [], CommitProvenance(source="manual_edit", intake="test", actor="candidate"),
                     record=profile)
    row.gap_inputs_fingerprint = g._gap_inputs_fingerprint(job, profile)
    row.input_fingerprint = g._input_fingerprint(job, profile)
    await db.commit()
    return job, profile, row, created, writer


@pytest.mark.asyncio
async def test_taking_back_the_only_no_restores_everything(db):
    from applire.services import gap as g

    job, profile, row, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    before = _published(row)
    await _click(db, created.session_id, "does_not_apply", writer)
    await db.refresh(row)
    assert _published(row) != before
    out = await _take_back(db, created.session_id, "Kubernetes")
    assert out["remaining"] == [] and out["asked_again"] is True
    await db.refresh(row)
    assert _published(row) == before, "ledger, topic record, budget and score as before the click"
    await db.refresh(profile)
    meta = profile.profile_json["metadata"]
    assert meta["denied_concepts"] == []
    assert [d["concept"] for d in meta["withdrawn_denials"]] == ["Kubernetes"]
    assert row.input_fingerprint == g._input_fingerprint(job, profile), "no new grading at the end"
    # The question comes back once, word for word, after the other topics.
    n = len(writer.calls)
    resp = await _click(db, created.session_id, "skip", writer)
    assert resp.question == _Q_ONE and resp.current_gap_id == _INFRA and len(writer.calls) == n
    assert resp.closed_answer_concepts == ["Kubernetes"]
    done = await _click(db, created.session_id, "skip", writer)
    assert done.complete is True and done.gaps_resolved == 0


@pytest.mark.asyncio
async def test_one_of_two_is_taken_back_the_other_stays(db):
    job, profile, row, created, writer = await _start_fp(db, _Q_BOTH, _Q_API, asked=1)
    await _click(db, created.session_id, "does_not_apply", writer)
    out = await _take_back(db, created.session_id, "Kubernetes")
    assert out["remaining"] == ["Terraform"]
    pj, ledger, clusters = await _facts(db, profile, row)
    assert [d["concept"] for d in pj["metadata"]["denied_concepts"]] == ["Terraform"]
    assert {r["concept"]: r["status"] for r in ledger} == {
        "Python": "direct", "Kubernetes": "gap", "Terraform": "denied", "FastAPI": "gap"}
    infra = next(c for c in clusters if c["id"] == _INFRA)
    assert infra["gaps"] == ["Kubernetes"] and infra["outcome"]["declined"] == ["Terraform"]
    assert infra["outcome"]["asked"] == 1
    # The second one does not return the charge twice.
    await _take_back(db, created.session_id, "Terraform")
    *_, clusters = await _facts(db, profile, row)
    infra = next(c for c in clusters if c["id"] == _INFRA)
    assert infra["outcome"]["asked"] == 1 and infra["gaps"] == ["Kubernetes", "Terraform"]
    rec = await _state_of(db, created.session_id)
    assert rec.state["critical_gaps"].count(_INFRA) == 2, "asked again once, not twice"


@pytest.mark.asyncio
async def test_nothing_else_can_be_taken_back(db):
    from applire.services.interview.closed_answer_undo import NothingToTakeBack

    *_, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    with pytest.raises(NothingToTakeBack):
        await _take_back(db, created.session_id, "Kubernetes")
    await _click(db, created.session_id, "does_not_apply", writer)
    with pytest.raises(NothingToTakeBack):
        await _take_back(db, created.session_id, "Terraform")
    await _take_back(db, created.session_id, "Kubernetes")
    with pytest.raises(NothingToTakeBack):
        await _take_back(db, created.session_id, "Kubernetes")


@pytest.mark.asyncio
async def test_a_no_that_ended_the_interview_is_taken_back(db):
    """The end recomputes the analysis into a new row, graded with the no and
    worded anew; taking it back publishes what was there before."""
    from applire.models.gap import GapAnalysis
    from applire.services import gap as g

    job, profile, row, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    before = _published(row)
    await _click(db, created.session_id, "skip", writer)
    # Kubernetes is skipped; the last question is about FastAPI.

    async def _recompute(job_id, db_, provider, **kw):
        ledger = copy.deepcopy(row.keyword_ledger)
        for r in ledger:
            if r["status"] == "denied":
                r["concept"] = "FastAPI experience"
            if r["concept"] == "Terraform":
                r.update(status="partial", claimable=True, evidence="model variance")
        db_.add(GapAnalysis(
            job_analysis_id=job.id, profile_id=profile.id, match_score=0.9,
            critical_gaps=[], minor_gaps=[], strengths=["Python"], keyword_gaps=[],
            category_a=["Python"], category_b=[], category_c=[], keyword_ledger=ledger,
            gap_clusters=copy.deepcopy(row.gap_clusters),
            input_fingerprint=g._input_fingerprint(job, profile),
            gap_inputs_fingerprint=g._gap_inputs_fingerprint(job, profile),
        ))
        await db_.commit()

    done = await _click(db, created.session_id, "does_not_apply", writer,
                        recompute=AsyncMock(side_effect=_recompute))
    assert done.complete is True
    assert done.closed_answer_recorded.concepts == ["FastAPI"], "the receipt is on the last result too"
    out = await _take_back(db, created.session_id, "FastAPI")
    assert out["asked_again"] is False
    latest = await g._latest_gap_analysis(job.id, db)
    await db.refresh(latest)
    assert latest.id != row.id
    assert _published(latest) == before
    await db.refresh(profile)
    assert latest.input_fingerprint == g._input_fingerprint(job, profile)


@pytest.mark.asyncio
async def test_a_renamed_row_is_restored_beside_other_answers(db):
    from applire.services.interview.closed_answer_undo import restore_rows

    before = [_row("Kubernetes", "partial", claimable=True)]
    now = [_row("Python", "direct", claimable=True),
           {**_row("Kubernetes experience", "denied"), "denied_by": "Kubernetes"}]
    out = restore_rows(now, before, "Kubernetes")
    assert [(r["concept"], r["status"]) for r in out] == [("Python", "direct"), ("Kubernetes", "partial")]
    # A row in other words, ruled out only because the grading bound it to this no.
    bound = {**_row("Container platforms", "denied"), "denied_by": "Kubernetes"}
    out = restore_rows([bound], [_row("Container platforms", "partial", claimable=True)], "Kubernetes")
    assert [(r["concept"], r["status"]) for r in out] == [("Container platforms", "partial")]


@pytest.mark.asyncio
async def test_taking_back_closes_the_question_the_no_had_parked(db):
    """An imported CV that names the item parks "is your answer still right?";
    taking the no back must not leave that question open."""
    from applire.models.profile import authorized_profile_write
    from applire.schemas.profile import ProfileMetadata
    from applire.services.profile.reconcile.stance import denial_scope_confirmation

    job, profile, row, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    await _click(db, created.session_id, "does_not_apply", writer)
    await db.refresh(profile)
    pj = copy.deepcopy(profile.profile_json)
    ask = denial_scope_confirmation({"kind": "literal", "denial_concept": "Kubernetes",
                                     "bare_term": "kubernetes", "cv_label": "Ran Kubernetes."})
    pj["metadata"]["pending_confirmations"] = [ask.model_dump(mode="json")]
    assert ProfileMetadata.model_validate(pj["metadata"])
    with authorized_profile_write():
        profile.profile_json = pj
    await db.commit()
    await _take_back(db, created.session_id, "Kubernetes")
    await db.refresh(profile)
    meta = profile.profile_json["metadata"]
    assert meta["denied_concepts"] == [] and meta["pending_confirmations"] == []


# ── the two doors ────────────────────────────────────────────────────────────


def _door_patches(writer):
    never = AsyncMock(side_effect=AssertionError("a closed answer never reaches the reconcile call"))
    return (
        patch("applire.services.session.reconcile_interview_turn", new=never),
        patch("applire.services.session.question_generator_with_profile", new=writer),
        patch("applire.services.session._judge_turn", new=AsyncMock(return_value={})),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    )


@pytest.mark.asyncio
async def test_the_rest_door(db):
    import uuid

    from httpx import ASGITransport, AsyncClient
    from test_tf6_other_facts import _app

    *_, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    base = f"/api/session/{created.session_id}"
    a, b, c, d = _door_patches(writer)
    with a, b, c, d:
        async with AsyncClient(transport=ASGITransport(app=_app(db, _provider(), user_id=uuid.uuid4())),
                               base_url="http://test") as other:
            r = await other.post(f"{base}/message", json={"closed_answer": "does_not_apply"})
            assert r.status_code == 404
            assert (await other.post(f"{base}/take-back-no", json={"concept": "Kubernetes"})).status_code == 404
        async with AsyncClient(transport=ASGITransport(app=_app(db, _provider())), base_url="http://test") as ac:
            r = await ac.post(f"{base}/message", json={"closed_answer": "skip", "message": "no"})
            assert (r.status_code, r.json()["detail"]) == (422, "closed_answer_takes_no_text")
            r = await ac.post(f"{base}/message", json={"closed_answer": "nonsense"})
            assert r.status_code == 422
            r = await ac.post(f"{base}/message", json={"closed_answer": "skip", "question": _Q_API})
            assert (r.status_code, r.json()["detail"]) == (409, "question_changed")
            r = await ac.post(f"{base}/message", json={"closed_answer": "does_not_apply", "question": _Q_ONE})
            assert r.status_code == 200, r.text
            assert r.json()["closed_answer_recorded"] == {"answer": "does_not_apply", "concepts": ["Kubernetes"]}
            r = await ac.post(f"{base}/take-back-no", json={"concept": "Kubernetes"})
            assert r.status_code == 200 and r.json()["asked_again"] is True
            r = await ac.post(f"{base}/take-back-no", json={"concept": "Kubernetes"})
            assert (r.status_code, r.json()["detail"]) == (409, "nothing_to_take_back")


@pytest.mark.asyncio
async def test_the_agent_door_lists_what_was_recorded(db):
    import json

    from mcp.server.fastmcp.exceptions import ToolError
    from test_tf6_other_facts import _tool

    *_, created, writer = await _start_fp(db, _Q_BOTH, _Q_API)
    sid = str(created.session_id)
    a, b, c, d = _door_patches(writer)
    with a, b, c, d:
        with pytest.raises(ToolError, match="does_not_apply"):
            await _tool(db, "send_message", {"session_id": sid, "closed_answer": "no"}, _provider())
        with pytest.raises(ToolError, match="goes alone"):
            await _tool(db, "send_message", {"session_id": sid, "message": "x", "closed_answer": "skip"}, _provider())
        with pytest.raises(ToolError, match="must not be empty"):
            await _tool(db, "send_message", {"session_id": sid}, _provider())
        out = json.loads(await _tool(
            db, "send_message", {"session_id": sid, "closed_answer": "does_not_apply"}, _provider()))
    assert out["closed_answer_recorded"] == {
        "answer": "does_not_apply", "concepts": ["Kubernetes", "Terraform"]}
    assert out["closed_answers"] == ["does_not_apply", "skip"]


@pytest.mark.asyncio
async def test_the_receipt_is_served_again_until_nothing_is_left(db):
    """A reload (create resumes) and the finished session's state name what can
    still be taken back; a no withdrawn elsewhere is no longer noted."""
    from applire.schemas.session import SessionCreateRequest
    from applire.services import session as svc

    job, profile, row, created, writer = await _start_fp(db, _Q_BOTH, _Q_API)
    sid = created.session_id

    async def _reload():
        r = await svc.create_session(SessionCreateRequest(job_id=job.id), db, _provider())
        assert r.session_id == sid
        return r.closed_no_open

    assert created.closed_no_open == []
    await _click(db, sid, "does_not_apply", writer)
    assert await _reload() == ["Kubernetes", "Terraform"]
    await _take_back(db, sid, "Kubernetes")
    assert await _reload() == ["Terraform"]
    done = await _click(db, sid, "skip", writer)
    if not done.complete:
        done = await _click(db, sid, "skip", writer)
    assert done.complete is True
    assert (await svc.get_session_state(sid, db)).closed_no_open == ["Terraform"]
    from applire.services.interview.closed_answer_undo import _withdraw

    await db.refresh(profile)
    await _withdraw(db, profile, "Terraform")
    await db.commit()
    assert (await svc.get_session_state(sid, db)).closed_no_open == []


@pytest.mark.asyncio
async def test_a_later_grading_is_not_overwritten_by_the_state_before_the_click(db):
    """With the receipt served later, the profile may have grown and been graded
    again: only the no goes, and the row stays out of date for the next read."""
    from applire.models.gap import GapAnalysis
    from applire.services import gap as g

    job, profile, row, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    await _click(db, created.session_id, "does_not_apply", writer)
    assert (await _click(db, created.session_id, "skip", writer)).complete is True
    ledger = copy.deepcopy(row.keyword_ledger)
    for r in ledger:
        if r["concept"] == "FastAPI":
            r.update(status="partial", evidence="newer")
    later = GapAnalysis(
        job_analysis_id=job.id, profile_id=profile.id, match_score=0.9,
        critical_gaps=[], minor_gaps=[], strengths=["newer"], keyword_gaps=[],
        category_a=[], category_b=[], category_c=[], keyword_ledger=ledger,
        gap_clusters=copy.deepcopy(row.gap_clusters),
        input_fingerprint=g._input_fingerprint(job, profile),
        gap_inputs_fingerprint=g._gap_inputs_fingerprint(job, profile),
    )
    db.add(later)
    await db.commit()
    await _take_back(db, created.session_id, "Kubernetes")
    latest = await g._latest_gap_analysis(job.id, db)
    await db.refresh(latest)
    await db.refresh(profile)
    assert latest.id == later.id and latest.strengths == ["newer"]
    status = {r["concept"]: r["status"] for r in latest.keyword_ledger}
    assert (status["FastAPI"], status["Kubernetes"]) == ("partial", "gap")
    assert latest.input_fingerprint != g._input_fingerprint(job, profile), "the next read grades it"


@pytest.mark.asyncio
async def test_the_agent_takes_one_no_back(db):
    """Same function and refusals as the REST door; no model, and therefore no
    model-work admission."""
    import json
    import uuid

    from mcp.server.fastmcp.exceptions import ToolError
    from test_tf6_other_facts import _tool

    from applire.services import allowance

    *_, profile, _row_, created, writer = await _start_fp(db, _Q_BOTH, _Q_API)
    sid = str(created.session_id)
    a, b, c, d = _door_patches(writer)
    refuse = MagicMock(side_effect=AssertionError("taking back is no model work"))
    with a, b, c, d:
        with pytest.raises(ToolError, match="nothing_to_take_back"):
            await _tool(db, "send_message", {"session_id": sid, "take_back": "Kubernetes"}, _provider())
        await _tool(db, "send_message", {"session_id": sid, "closed_answer": "does_not_apply"}, _provider())
        with patch.object(allowance, "admit_from_facts", new=refuse):
            for extra in ({"message": "x"}, {"closed_answer": "skip"}, {"outcome": "take_new"}, {"no_figure": True}):
                with pytest.raises(ToolError, match="goes alone"):
                    await _tool(db, "send_message",
                                {"session_id": sid, "take_back": "Kubernetes", **extra}, _provider())
            with pytest.raises(ToolError):
                await _tool(db, "send_message",
                            {"session_id": str(uuid.uuid4()), "take_back": "Kubernetes"}, _provider())
            out = json.loads(await _tool(
                db, "send_message", {"session_id": sid, "take_back": "Kubernetes"}, _provider()))
        assert (out["concept"], out["remaining"], out["asked_again"]) == ("Kubernetes", ["Terraform"], True)
        assert {"concept", "remaining"} <= set(out["untrusted_content"]["fields"])
        with pytest.raises(ToolError, match="nothing_to_take_back"):
            await _tool(db, "send_message", {"session_id": sid, "take_back": "Kubernetes"}, _provider())
    await db.refresh(profile)
    assert [x["concept"] for x in profile.profile_json["metadata"]["denied_concepts"]] == ["Terraform"]

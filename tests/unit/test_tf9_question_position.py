# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""TF-9 (founder ruling 2026-12-23) — a question about ONE
position shows that position, set by code, on every door; the receipt after
the answer names the position the answer was saved to.

A person was asked how many people they led ("disziplinarisch geführt")
without seeing which position was meant; they answered for another position,
and the team size was saved on the position the system meant. Before: the
leadership-kind ask named no role and no company when it quoted the person's
bullet; the profile-completion question named them only if the model chose to.

One test per producer (the kind ask, the size follow-up, the replace question,
the profile-completion field question), the two web doors (interview turn,
profile completion) and the agent door (MCP payload).
"""

from __future__ import annotations

import copy
import json
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse
from tests.support.profile_factory import make_master_profile, retire_live_profiles  # noqa: E402

# Two positions: the question about the first must never read as the second.
_W1 = {"id": "w1", "company": "Kanzlei Rhein", "role": "Controllerin",
       "start_date": "2019-01", "end_date": "2022-06"}
_W2 = {"id": "w2", "company": "Stadtwerke Beispiel", "role": "Teamleiterin",
       "start_date": "2022-07", "is_current": True}
_PROFILE = {"work_experience": [_W1, _W2]}
_POS_W1 = {"entry_id": "w1", "role": "Controllerin", "company": "Kanzlei Rhein",
           "start_date": "2019-01", "end_date": "2022-06", "is_current": None}
_POS_W2 = {"entry_id": "w2", "role": "Teamleiterin", "company": "Stadtwerke Beispiel",
           "start_date": "2022-07", "end_date": None, "is_current": True}


# ── producer 1: the leadership-kind ask ──────────────────────────────────────

@pytest.mark.parametrize("lang", ["de", "en"])
@pytest.mark.parametrize("said", ["", "Fachliche Anleitung von zwei Werkstudierenden."])
@pytest.mark.parametrize("team_size", [None, 2])
def test_kind_question_carries_the_position_and_names_it_in_the_text(lang, said, team_size):
    from applire.services.interview.scope_question import leadership_kind_question

    profile = copy.deepcopy(_PROFILE)
    profile["work_experience"][0]["team_size"] = team_size
    cluster = {"id": "leadership-kind", "kind": "leadership_kind",
               "entry": {"entry_id": "w1", "company": "Kanzlei Rhein", "role": "Controllerin",
                         "team_size": team_size, "said": said}}
    out = leadership_kind_question(cluster, lang, profile)
    assert out["position"] == _POS_W1
    # A client that shows only the text (an agent) still sees role AND company.
    phrase = "als Controllerin bei Kanzlei Rhein" if lang == "de" else "as Controllerin at Kanzlei Rhein"
    assert phrase in out["question"]
    assert "Stadtwerke" not in out["question"]
    if said:
        assert said.rstrip(".") in out["question"]


def test_kind_question_without_a_profile_names_the_entry_it_was_planned_for():
    from applire.services.interview.scope_question import leadership_kind_question

    cluster = {"entry": {"entry_id": "w9", "company": "Weberit", "role": "Schichtleiter",
                         "team_size": 4, "said": "Führung von 4 Personen"}}
    out = leadership_kind_question(cluster, "de")
    assert out["position"] == {"entry_id": "w9", "role": "Schichtleiter", "company": "Weberit",
                               "start_date": None, "end_date": None, "is_current": None}
    assert out["question"].startswith("Zu deiner Stelle als Schichtleiter bei Weberit schreibst du:")


# ── producer 2: the size follow-up (Q8-6) ────────────────────────────────────

@pytest.mark.parametrize("lang", ["de", "en"])
def test_size_bullet_question_carries_the_position(lang):
    from applire.services.interview.scope_question import size_bullet_question

    cluster = {"entry": {"entry_id": "w2", "company": "Stadtwerke Beispiel", "role": "Teamleiterin",
                         "old": 14, "new": 12, "text": "Leitung eines Teams mit 14 Personen"}}
    out = size_bullet_question(cluster, lang, _PROFILE)
    assert out["position"] == _POS_W2


# ── producer 3: the replace question (WP-V) ──────────────────────────────────

@pytest.mark.parametrize("lang", ["de", "en"])
def test_bullet_replace_question_carries_the_position(lang):
    from applire.services.interview.scope_question import bullet_replace_question

    cluster = {"entry": {"entry_id": "w1", "field": "achievements", "held": "Monatsabschluss",
                         "proposal": "Monatsabschluss in 5 Tagen", "new": "Abschluss in 5 Tagen"}}
    out = bullet_replace_question(cluster, lang, _PROFILE)
    assert out["position"] == _POS_W1


# ── producer 4: the profile-completion field question (MODE C) ───────────────

class _FieldGapProvider:
    """The drafted text names NO position — the code-set line must not depend on it."""

    async def acomplete(self, prompt, **_kw):
        return "Wie viele Personen hast du disziplinarisch geführt?"

    async def aparse_json(self, prompt, **_kw):
        return {"approved": True, "issues": [], "feedback": ""}


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["de", "en"])
async def test_field_gap_question_carries_the_position_and_binds_it(lang):
    from applire.services.interview.question_position import bound_position
    from applire.services.interview_graph import question_generator_with_profile

    state = {"mode": "profile_enrich", "critical_gaps": ["team_size: Teamleiterin @ Stadtwerke Beispiel"],
             "current_gap_index": 0, "messages": []}
    out = await question_generator_with_profile(state, copy.deepcopy(_PROFILE), _FieldGapProvider(), lang=lang)
    assert out["position"] == _POS_W2
    assert bound_position(state, out["question"]) == _POS_W2
    assert bound_position(state, "another question") is None


@pytest.mark.asyncio
async def test_a_question_without_a_position_clears_the_binding():
    from applire.services.interview.question_position import STATE_KEY
    from applire.services.interview_graph import question_generator_with_profile

    state = {"mode": "profile_enrich", "critical_gaps": ["professional_summary"], "current_gap_index": 0,
             "messages": [], STATE_KEY: {"question": "old", "position": _POS_W1}}
    with patch("applire.services.interview_graph._question_generator_with_profile",
               AsyncMock(return_value={"question": "Wie würdest du dich beschreiben?", "choices": None})):
        await question_generator_with_profile(state, copy.deepcopy(_PROFILE), _FieldGapProvider(), lang="de")
    assert STATE_KEY not in state


def test_positions_written_reads_work_entries_only_in_written_order():
    from applire.services.interview.question_position import positions_written

    assert positions_written(_PROFILE, ["skill-1", "w2", None, "w1", "w2", "gone"]) == [_POS_W2, _POS_W1]


# ── the web interview door and the agent door ────────────────────────────────

_SCOPE = "Führungsspanne ~120 MA"


def _scope_row():
    return {
        "concept": _SCOPE, "surface_forms": [], "sources": ["required"], "fit_weight": 1.0,
        "status": "partial", "evidence": "JD bar …", "claimable": True, "narrative_backed": True,
        "bar": {"kind": "team_size", "level": "required", "value": 120.0, "value_max": None,
                "comparator": "approx",
                "quote": "Gesamtverantwortung für Produktion (ca. 120 Mitarbeitende, Mehrschichtbetrieb).",
                "candidate_values": [{"value": 2, "entry": "Controllerin @ Kanzlei Rhein"}],
                "cited_entry": None, "attested": None},
    }


def _scope_cluster():
    from applire.services.interview.scope_question import carve_scope_clusters

    return carve_scope_clusters([], [_scope_row()], [])[0]


def _bridge():
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

    async def _run(db, *, profile_record, **_kwargs):
        return InterviewTurnResult(
            profile_dict=copy.deepcopy(profile_record.profile_json), changes=[],
            addressed=False, denial_recorded=False, denied_concepts=[],
        )

    return AsyncMock(side_effect=_run)


@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base
    import applire.models  # noqa: F401 — every table

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _seed(db):
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis

    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex, raw_text="Leiter Operations. Ihr Profil: ca. 120 Mitarbeitende, MES.",
        role_title="Leiter Operations", required_skills=["MES"], nice_to_have_skills=[], keywords=[],
        seniority_level="Senior", company_culture_signals=[], language_requirement="Deutsch", jd_language="de",
    )
    await retire_live_profiles(db)
    profile = make_master_profile(profile_json={
        "personal_info": {"name": "Katrin Test", "email": "katrin@example.de"}, "skills": [],
        "work_experience": [
            {**_W1, "team_size": 2, "responsibilities": ["Fachliche Anleitung von zwei Werkstudierenden."]},
            {**_W2, "responsibilities": ["Netzplanung"]},
        ],
    })
    db.add_all([job, profile])
    await db.flush()
    db.add(GapAnalysis(
        job_analysis_id=job.id, profile_id=profile.id, match_score=0.5, critical_gaps=[], minor_gaps=[],
        strengths=[], keyword_gaps=[], category_a=[], category_b=[_SCOPE],
        category_c=["MES"], keyword_ledger=[_scope_row()], gap_clusters=[_scope_cluster()],
    ))
    await db.commit()
    return job


def _provider():
    provider = MagicMock()
    provider.acomplete = AsyncMock(side_effect=AssertionError("no LLM question call"))
    provider.aparse_json = AsyncMock(side_effect=AssertionError("no LLM question call"))
    return provider


@pytest.mark.asyncio
async def test_interview_turn_carries_the_position_and_the_receipt_names_where_it_was_saved(db):
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session, get_session_state, send_message

    job = await _seed(db)
    provider = _provider()
    created = await create_session(SessionCreateRequest(job_id=job.id, mode="targeted"), db, provider)
    assert created.position is None, "the scope question is about the posting, not one position"
    with (
        patch("applire.services.session.reconcile_interview_turn", new=_bridge()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        kind = await send_message(created.session_id, "Direkt 2.", db, provider)
        assert kind.position is not None and kind.position.model_dump() == _POS_W1
        assert kind.saved_to is None, "the scope answer replied to no position question"
        assert (await get_session_state(created.session_id, db)).current_position.model_dump() == _POS_W1
        answered = await send_message(created.session_id, "Fachliche Anleitung – 3 Personen", db, provider)
    assert [p.model_dump() for p in answered.saved_to] == [_POS_W1]


@pytest.mark.asyncio
async def test_an_answer_that_names_no_kind_of_leadership_shows_no_saved_to_receipt(db):
    """Delivery run 2026-12-24: the answer stored nothing, only the note "left
    open" was written, and the receipt still said "saved to"."""
    from sqlalchemy import select

    from applire.models.profile import MasterProfile
    from applire.schemas.profile import MasterProfileData
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session, send_message

    job = await _seed(db)
    provider = _provider()
    created = await create_session(SessionCreateRequest(job_id=job.id, mode="targeted"), db, provider)
    with (
        patch("applire.services.session.reconcile_interview_turn", new=_bridge()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        kind = await send_message(created.session_id, "Direkt 2.", db, provider)
        assert kind.position is not None
        left_open = await send_message(
            created.session_id, "Das kann ich nicht einordnen.", db, provider)
    record = (await db.execute(select(MasterProfile).where(MasterProfile.deleted_at.is_(None)))).scalars().one()
    await db.refresh(record)
    keys = [c.rationale_key for h in MasterProfileData(**record.profile_json).metadata.enrichment_history for c in h.changes]
    assert "leadership_kind_left_open" in keys, "the note itself was written"
    assert left_open.saved_to is None


@pytest.mark.asyncio
async def test_agent_door_returns_the_same_position_and_receipt(db):
    from applire.mcp.server import mcp

    job = await _seed(db)
    provider = _provider()

    async def _call(name, args):
        cm = MagicMock()
        cm.__aenter__ = AsyncMock(return_value=db)
        cm.__aexit__ = AsyncMock(return_value=False)
        with (
            patch("applire.mcp.server.get_db", return_value=cm),
            patch("applire.mcp.server.get_provider", return_value=provider),
            patch("applire.services.session.reconcile_interview_turn", new=_bridge()),
            patch("applire.services.session.analyze_gaps", new=AsyncMock()),
        ):
            out = await mcp.call_tool(name, args)
        blocks = out[0] if isinstance(out, tuple) else out
        return json.loads(blocks[0].text)

    from tests.support.owners_3c import link_job

    await link_job(db, job.id)  # the agent door reaches a posting through the user's link
    await db.commit()
    created = await _call("run_interview", {"job_id": str(job.id)})
    assert created["position"] is None
    kind = await _call("send_message", {"session_id": created["session_id"], "message": "Direkt 2."})
    assert kind["position"] == _POS_W1
    assert "Kanzlei Rhein" in kind["question"] and "Controllerin" in kind["question"]
    answered = await _call("send_message", {"session_id": created["session_id"],
                                            "message": "Fachliche Anleitung – 3 Personen"})
    assert answered["saved_to"] == [_POS_W1]


# ── the profile-completion door (MODE C enrich) ──────────────────────────────

@pytest.mark.asyncio
async def test_profile_completion_door_carries_the_position_and_the_receipt(db):
    from applire.routers import profile_enrich
    from applire.services import interview_graph
    from applire.schemas.enrich import EnrichRespondRequest, EnrichStartRequest
    from applire.schemas.profile import FieldChange
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

    await retire_live_profiles(db)
    record = make_master_profile(profile_json={
        "personal_info": {"name": "Katrin Test", "email": "katrin@example.de"}, "skills": [],
        "work_experience": [{**_W2, "responsibilities": ["Netzplanung"]}],
    })
    db.add(record)
    await db.commit()
    gaps = ["team_size: Teamleiterin @ Stadtwerke Beispiel", "industry_context: Teamleiterin @ Stadtwerke Beispiel"]

    async def _turn(db, *, profile_record, **_kw):
        profile = copy.deepcopy(profile_record.profile_json)
        profile["work_experience"][0]["team_size"] = 6
        return InterviewTurnResult(
            profile_dict=profile, addressed=True,
            changes=[FieldChange(section="work_experience", field="team_size", action="updated",
                                 new_value=6, entity_id="w2")],
        )

    user = MagicMock(id=record.user_id)
    with (
        # The real generator by name: in some orders another file's double is
        # still bound in the router when this test starts.
        patch.object(profile_enrich, "question_generator_with_profile",
                     interview_graph.question_generator_with_profile),
        patch.object(profile_enrich, "gap_detector_mode_c", return_value=gaps),
        patch.object(profile_enrich, "get_profile_conversation_language", AsyncMock(return_value="de")),
        patch.object(profile_enrich, "reconcile_interview_turn", AsyncMock(side_effect=_turn)),
        patch.object(profile_enrich, "_load_profile", AsyncMock(return_value=record)),
    ):
        started = await profile_enrich.start_enrich_session(
            EnrichStartRequest(), db=db, provider=_FieldGapProvider(), current_user=user)
        assert started.position.model_dump() == _POS_W2
        resumed = profile_enrich._resume_response(
            await profile_enrich._active_enrich_session(record.id, db))
        assert resumed.position.model_dump() == _POS_W2
        reply = await profile_enrich.respond_to_enrich(
            started.session_id, EnrichRespondRequest(answer="Sechs Personen."), db=db,
            provider=_FieldGapProvider(), current_user=user)
    assert [p.model_dump() for p in reply.saved_to] == [_POS_W2]
    assert reply.position.model_dump() == _POS_W2, "the next field gap is about the same position"


@pytest.mark.asyncio
async def test_a_save_on_another_position_is_named_as_that_position(db):
    """The receipt reads the committed changes, not the question: when the
    reconciler writes the answer onto the other position, the receipt says so."""
    from applire.schemas.profile import FieldChange
    from applire.schemas.session import SessionCreateRequest
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult
    from applire.services.session import create_session, send_message

    async def _elsewhere(db, *, profile_record, **_kw):
        return InterviewTurnResult(
            profile_dict=copy.deepcopy(profile_record.profile_json), addressed=True,
            changes=[FieldChange(section="work_experience", field="team_size", action="updated",
                                 new_value=12, entity_id="w2")],
        )

    job = await _seed(db)
    provider = _provider()
    created = await create_session(SessionCreateRequest(job_id=job.id, mode="targeted"), db, provider)
    with (
        patch("applire.services.session.reconcile_interview_turn", new=_bridge()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        kind = await send_message(created.session_id, "Direkt 2.", db, provider)
    assert kind.position.entry_id == "w1"
    with (
        patch("applire.services.session.reconcile_interview_turn", new=AsyncMock(side_effect=_elsewhere)),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        answered = await send_message(created.session_id, "Bei den Stadtwerken waren es zwölf.", db, provider)
    assert [p.entry_id for p in answered.saved_to][0] == "w2"

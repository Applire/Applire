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

"""#853 / #854 — one seam test per DOOR, through the REAL ``engine.reconcile``.

``test_853_854_guards`` pins the pure functions; this file pins that every
door that reconciles an answer actually carries the guards' outcome to the
vault and to the turn's record. Nothing between the fake provider and the
vault is patched: the provider's scripted reconcile reply goes through
``reconcile`` -> the door's bridge -> ``commit_ops`` -> SQLite.

Doors: interview bridge, testimony bridge, agent-claims bridge, the profile
enrich router (``respond_to_enrich``), the CV assist accept.

Synthetic persona only.
"""
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from tests.support.profile_factory import HARNESS_USER_ID, make_master_profile  # noqa: E402

W = "44444444-4444-4444-8444-444444444444"
HELD = "Supervised three working students in the quality department."
NEW_VALUE = "two working students"
SPOKEN = "Small correction: there are two working students in the quality department now."
CLEAN = "Supervised two working students in the quality department."
ISO_ANSWER = "I led the ISO 9001 audits at Acme every year."
NEVER_ANSWER = "I have never used Kubernetes."
LINE_EN = "Have you worked with it, even without a specific example?"
LINE_DE = "Hast du damit gearbeitet, auch ohne konkretes Beispiel?"
# RULING I-6: the testimony / claims doors hand the agent the line with the item in front.
ITEM_LINE_EN = "About Make-or-buy-Entscheidungen: have you worked with it, even without a specific example?"
ITEM_LINE_DE = "Zu Make-or-buy-Entscheidungen: Hast du damit gearbeitet, auch ohne konkretes Beispiel?"


@pytest_asyncio.fixture
async def db():
    import importlib
    import pkgutil

    import applire.models  # noqa: F401

    for _m in pkgutil.iter_modules(applire.models.__path__):
        importlib.import_module(f"applire.models.{_m.name}")
    from applire.db.session import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _seed_profile(db):
    record = make_master_profile(profile_json={
        "personal_info": {"name": "Mara Test", "email": "mara@example.de"},
        "skills": [{"name": "Python", "category": "technical"}],
        "work_experience": [{
            "id": W, "company": "Acme GmbH", "role": "Quality Lead",
            "start_date": "2020-01", "responsibilities": [HELD],
        }],
    })
    db.add(record)
    await db.commit()
    return record


class _Provider:
    """Scripted provider: ``reply`` for the reconcile call, ``rewrite`` for the
    #854 author round (recognised by ``system``)."""

    def __init__(self, reply: dict, rewrite=None):
        self.reply = {"ops": [], "ambiguities": [], "denials": [], **reply}
        self.rewrite = rewrite
        self.calls: list[dict] = []

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.profile_conflict_bullet import CONFLICT_BULLET_SYSTEM

        self.calls.append({"prompt": prompt, "system": system})
        if system == CONFLICT_BULLET_SYSTEM:
            return self.rewrite if self.rewrite is not None else {}
        return self.reply

    async def acomplete(self, prompt, **kw):  # never needed; fail loudly
        raise AssertionError("unexpected acomplete call")

    @property
    def rewrite_calls(self) -> int:
        from applire.prompts.profile_conflict_bullet import CONFLICT_BULLET_SYSTEM

        return sum(1 for c in self.calls if c["system"] == CONFLICT_BULLET_SYSTEM)


def _deny(*concepts):
    return {"denials": list(concepts)}


def _conflict_reply(incoming):
    return {"ops": [{
        "op": "flag_conflict", "target": W, "field": "responsibilities",
        "existing": HELD, "incoming": incoming, "values": ["three working students", NEW_VALUE],
    }]}


async def _meta(db) -> dict:
    from sqlalchemy import select

    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    assert len(rows) == 1
    return (rows[0].profile_json or {}).get("metadata") or {}


def _denied(meta) -> list[str]:
    return [d["concept"] for d in meta.get("denied_concepts") or []]


def _last_record(meta) -> dict:
    return (meta.get("enrichment_history") or [])[-1]


def _refused_concepts(meta) -> list[str]:
    return [r["concept"] for r in _last_record(meta).get("refused_denials") or []]


# --------------------------------------------------------------------------
# door drivers — each takes (db, provider, answer) and runs the door for real
# --------------------------------------------------------------------------


async def _door_interview(db, provider, answer):
    from applire.services.profile import _get_latest
    from applire.services.profile.reconcile.interview_bridge import reconcile_interview_turn

    record = await _get_latest(db, HARNESS_USER_ID)
    turn = await reconcile_interview_turn(
        db, profile_record=record, gap="ISO 9001", question="Tell me about your audits.",
        answer=answer, provider=provider, session_id="seam-interview",
    )
    await db.commit()
    return turn


async def _door_testimony(db, provider, answer):
    from applire.services.profile.reconcile.testimony_bridge import submit_testimony

    return await submit_testimony(answer, db, provider, user_id=HARNESS_USER_ID)


async def _door_claims(db, provider, answer):
    from applire.schemas.claims import ClaimItem, ClaimsSubmission
    from applire.services.profile.reconcile.agent_bridge import submit_agent_claims

    res = await submit_agent_claims(
        ClaimsSubmission(claims=[ClaimItem(statement=answer)]), None, db, provider,
        user_id=HARNESS_USER_ID,
    )
    return res


async def _door_enrich(db, provider, answer, monkeypatch):
    import applire.routers.profile_enrich as pe
    from applire.schemas.enrich import EnrichRespondRequest, EnrichStartRequest

    monkeypatch.setattr(pe, "gap_detector_mode_c", lambda profile_data, scope=None: [
        "iso_9001: Quality Lead @ Acme GmbH", "team_size: Quality Lead @ Acme GmbH",
    ])

    async def _fake_question(state, profile_data, prov, lang="en"):
        return {"question": f"Tell me about {state['critical_gaps'][state['current_gap_index']]}"}

    monkeypatch.setattr(pe, "question_generator_with_profile", _fake_question)
    start = await pe.start_enrich_session(EnrichStartRequest(), db, provider, None)
    return await pe.respond_to_enrich(
        start.session_id, EnrichRespondRequest(answer=answer), db, provider, None
    )


async def _door_cv_assist(db, provider, answer, monkeypatch):
    from applire.services import cv_assist

    cv_id = uuid.uuid4()
    sid = str(uuid.uuid4())

    async def _owned_cv(db_, cv_id_, owner_):
        return object()

    monkeypatch.setattr(cv_assist, "owned_cv", _owned_cv)
    cv_assist._sessions[sid] = {
        "user_id": str(HARNESS_USER_ID), "cv_id": str(cv_id), "section_id": "skills",
        "gap_id": "ISO 9001", "section_label": "Skills", "section_content": "x",
        "question": "Tell me about your audits.", "answer": answer,
    }
    try:
        return await cv_assist.accept_assist_answer(
            cv_id, "skills", sid, provider, db, user_id=HARNESS_USER_ID
        )
    finally:
        cv_assist._sessions.pop(sid, None)


async def _run(door, db, provider, answer, monkeypatch):
    if door == "enrich":
        return await _door_enrich(db, provider, answer, monkeypatch)
    if door == "cv_assist":
        return await _door_cv_assist(db, provider, answer, monkeypatch)
    return await {"interview": _door_interview, "testimony": _door_testimony,
                  "claims": _door_claims}[door](db, provider, answer)


async def _assert_unsaid_denial_refused_and_said_one_kept(door, db, monkeypatch):
    await _seed_profile(db)
    # (i) the answer is about ISO 9001 audits and says nothing of Kubernetes
    await _run(door, db, _Provider(_deny("Kubernetes")), ISO_ANSWER, monkeypatch)
    meta = await _meta(db)
    assert "Kubernetes" not in _denied(meta), "an unsaid denial is never persisted"
    assert _refused_concepts(meta) == ["Kubernetes"], "the refusal is on the turn's record"
    # control: the same reply to an answer that says it IS persisted
    await _run(door, db, _Provider(_deny("Kubernetes")), NEVER_ANSWER, monkeypatch)
    meta = await _meta(db)
    assert "Kubernetes" in _denied(meta)
    assert _refused_concepts(meta) == [], "a grounded denial leaves no refusal"


@pytest.mark.asyncio
async def test_seam_interview_bridge_refuses_unsaid_denial(db, monkeypatch):
    await _assert_unsaid_denial_refused_and_said_one_kept("interview", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_interview_bridge_carries_refusal_on_the_turn_result(db):
    await _seed_profile(db)
    turn = await _door_interview(db, _Provider(_deny("Kubernetes")), ISO_ANSWER)
    assert turn.refused_denials == ["Kubernetes"]
    assert turn.denial_recorded is False
    assert turn.denied_concepts == []


@pytest.mark.asyncio
async def test_seam_testimony_bridge_refuses_unsaid_denial(db, monkeypatch):
    await _assert_unsaid_denial_refused_and_said_one_kept("testimony", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_agent_claims_bridge_refuses_unsaid_denial(db, monkeypatch):
    await _assert_unsaid_denial_refused_and_said_one_kept("claims", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_enrich_router_refuses_unsaid_denial(db, monkeypatch):
    await _assert_unsaid_denial_refused_and_said_one_kept("enrich", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_cv_assist_accept_refuses_unsaid_denial(db, monkeypatch):
    await _assert_unsaid_denial_refused_and_said_one_kept("cv_assist", db, monkeypatch)


# --------------------------------------------------------------------------
# #854 — the interview and testimony doors
# --------------------------------------------------------------------------


async def _assert_spoken_conflict_refused(door, db, monkeypatch):
    await _seed_profile(db)
    provider = _Provider(_conflict_reply(SPOKEN), rewrite={"bullet": SPOKEN})
    await _run(door, db, provider, SPOKEN, monkeypatch)
    meta = await _meta(db)
    assert provider.rewrite_calls == 1, "the author round runs exactly once"
    assert meta.get("pending_conflicts") in ([], None), "nothing is parked"
    refused = _last_record(meta).get("refused_conflicts") or []
    assert [r["incoming"] for r in refused] == [SPOKEN]
    assert refused[0]["existing"] == HELD


async def _assert_rewritten_conflict_parks(door, db, monkeypatch):
    await _seed_profile(db)
    provider = _Provider(_conflict_reply(SPOKEN), rewrite={"bullet": CLEAN})
    await _run(door, db, provider, SPOKEN, monkeypatch)
    meta = await _meta(db)
    parked = meta.get("pending_conflicts") or []
    assert [c["incoming_value"] for c in parked] == [CLEAN]
    assert parked[0]["existing_value"] == HELD
    assert (_last_record(meta).get("refused_conflicts") or []) == []


@pytest.mark.asyncio
async def test_seam_interview_bridge_refuses_a_spoken_conflict(db, monkeypatch):
    await _assert_spoken_conflict_refused("interview", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_interview_bridge_parks_the_rewritten_conflict(db, monkeypatch):
    await _assert_rewritten_conflict_parks("interview", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_testimony_bridge_refuses_a_spoken_conflict(db, monkeypatch):
    await _assert_spoken_conflict_refused("testimony", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_testimony_bridge_parks_the_rewritten_conflict(db, monkeypatch):
    await _assert_rewritten_conflict_parks("testimony", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_interview_bridge_refuses_a_rewrite_without_the_new_value(db, monkeypatch):
    await _seed_profile(db)
    provider = _Provider(_conflict_reply(SPOKEN),
                         rewrite={"bullet": "Supervised students in the quality department."})
    await _door_interview(db, provider, SPOKEN)
    meta = await _meta(db)
    assert meta.get("pending_conflicts") in ([], None)
    assert len(_last_record(meta).get("refused_conflicts") or []) == 1


@pytest.mark.asyncio
async def test_seam_agent_claims_bridge_refuses_a_spoken_conflict(db, monkeypatch):
    await _assert_spoken_conflict_refused("claims", db, monkeypatch)


# --------------------------------------------------------------------------
# #853 shape 2 — the agent doors hand the ruled line back
# --------------------------------------------------------------------------

_NO_EXAMPLE_ANSWER = "Zu Make-or-buy-Entscheidungen kann ich kein konkretes Beispiel nennen."
_ITEM = "Make-or-buy-Entscheidungen"


async def _set_ui_language(db, lang):
    from applire.models.user_settings import UserSettings

    db.add(UserSettings(user_id=HARNESS_USER_ID, ui_language=lang))
    await db.commit()


def _no_example_reply():
    # the model files the item as a denial too, as it does on the captured calls;
    # split_no_example moves it out
    return {"no_example": [_ITEM], "denials": [_ITEM]}


@pytest.mark.asyncio
async def test_seam_testimony_bridge_returns_the_no_example_follow_up(db):
    await _seed_profile(db)
    res = await _door_testimony(db, _Provider(_no_example_reply()), _NO_EXAMPLE_ANSWER)
    assert [(f.item, f.question) for f in res.follow_up_questions] == [(_ITEM, ITEM_LINE_EN)]
    assert _denied(await _meta(db)) == [], "no denial is stored for a no-example item"


@pytest.mark.asyncio
async def test_seam_agent_claims_bridge_returns_the_no_example_follow_up(db):
    await _seed_profile(db)
    res = await _door_claims(db, _Provider(_no_example_reply()), _NO_EXAMPLE_ANSWER)
    claim = res.results[0]
    assert [(f.item, f.question) for f in claim.follow_up_questions] == [(_ITEM, ITEM_LINE_EN)]
    assert _denied(await _meta(db)) == []


_AMBIGUITY = {"op": "request_confirmation", "question": "Add 'Offset bookkeeping' as a separate skill?",
              "options": ["Add it as a separate skill", "Neither"], "context": {"incoming": "Offset bookkeeping"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["testimony", "claims"])
async def test_seam_b4_the_agent_doors_carry_the_follow_up_beside_a_confirmation(db, door):
    """Delivery re-probe 2026-11-29 B4: on the session a confirmation took the
    no-example turn; the testimony and claims doors hand the agent both on the
    same result (the agent is the interviewer there)."""
    await _seed_profile(db)
    provider = _Provider({**_no_example_reply(), "ambiguities": [_AMBIGUITY]})
    if door == "testimony":
        res = await _door_testimony(db, provider, _NO_EXAMPLE_ANSWER)
        follow, confirmations = res.follow_up_questions, res.confirmations
    else:
        res = await _door_claims(db, provider, _NO_EXAMPLE_ANSWER)
        follow, confirmations = res.results[0].follow_up_questions, res.results[0].confirmations
    assert confirmations, "fixture: the turn raised a confirmation"
    assert [(f.item, f.question) for f in follow] == [(_ITEM, ITEM_LINE_EN)]


@pytest.mark.asyncio
async def test_seam_testimony_bridge_follow_up_speaks_the_door_language(db):
    await _seed_profile(db)
    await _set_ui_language(db, "de")
    res = await _door_testimony(db, _Provider(_no_example_reply()), _NO_EXAMPLE_ANSWER)
    assert [(f.item, f.question) for f in res.follow_up_questions] == [(_ITEM, ITEM_LINE_DE)]


@pytest.mark.asyncio
async def test_seam_agent_claims_bridge_follow_up_speaks_the_door_language(db):
    await _seed_profile(db)
    await _set_ui_language(db, "de")
    res = await _door_claims(db, _Provider(_no_example_reply()), _NO_EXAMPLE_ANSWER)
    assert [(f.item, f.question) for f in res.results[0].follow_up_questions] == [(_ITEM, ITEM_LINE_DE)]


# --------------------------------------------------------------------------
# #853 (negation hole, 2026-11-28) — a negation about something else keeps no
# denial of an unnamed item; a bare denial still stores. One seam per door that
# reaches the gate: the interview bridge, ``session.send_message`` (the web
# interview, the gap click's micro-session and the agent's ``send_message`` /
# ``resolve_gap`` all run it), the testimony bridge (web + MCP
# ``submit_testimony``), the review card's ``add_evidence`` (the review door's
# testimony), the agent-claims bridge (MCP ``submit_claims``), the enrich
# router and the CV assist accept.
# --------------------------------------------------------------------------

ELSEWHERE_ANSWER = "We ran Docker containers, but not only locally, also in the cloud."
BARE_ANSWER = "No, I have never worked with it."


async def _door_session(db, provider, answer):
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch

    from applire.models.job import JobAnalysis
    from applire.models.session import InterviewSession
    from applire.services.profile import _get_latest
    from applire.services.session import send_message

    record = await _get_latest(db, HARNESS_USER_ID)
    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex, raw_text="Platform Engineer. Kubernetes.",
        role_title="Platform Engineer", required_skills=["Kubernetes"], nice_to_have_skills=[],
        keywords=[], seniority_level="Senior", company_culture_signals=[],
        language_requirement="English", jd_language="en",
    )
    db.add(job)
    await db.flush()
    question = "Have you worked with Kubernetes?"
    state = {
        "mode": "targeted", "job_id": str(job.id), "gap_analysis_id": None,
        "profile_id": str(record.id), "critical_gaps": ["Kubernetes"],
        "gap_categories": {"Kubernetes": "C"},
        "gap_clusters_by_id": {"Kubernetes": {"id": "Kubernetes", "label": "Kubernetes",
                                              "gaps": ["Kubernetes"], "jd_skills": [], "jd_context": ""}},
        "addressed_gaps": [], "current_gap_index": 0, "current_question": question,
        "current_choices": [], "messages": [{"role": "assistant", "content": question}],
        "questions_asked": 1, "hard_ceiling": 12, "questions_per_gap": {},
        "skipped_gaps": [], "full_gaps": [],
    }
    session = InterviewSession(
        job_analysis_id=job.id, gap_analysis_id=None, profile_id=record.id, mode="targeted",
        status="active", state=state, hard_ceiling=12, questions_asked=1,
        expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    db.add(session)
    await db.commit()
    with (
        patch("applire.services.session.question_generator_with_profile",
              new=AsyncMock(return_value={"question": "Anything else?", "choices": None})),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        return await send_message(session.id, answer, db, provider, user_id=HARNESS_USER_ID)


async def _door_review(db, provider, answer, monkeypatch):
    from types import SimpleNamespace

    from applire.services import review_actions as ra

    async def _load(kind, doc_id, db_, user_id=None):
        return SimpleNamespace(review_state=None)

    monkeypatch.setattr(ra, "load_document", _load)
    monkeypatch.setattr(ra, "_listed_or_raise", lambda record, key: SimpleNamespace(
        denials=[], employer_sentence=None, label="Kubernetes"))
    monkeypatch.setattr(ra, "reaudit", AsyncMock())
    monkeypatch.setattr(ra, "_reaudit_sibling", AsyncMock())
    monkeypatch.setattr(ra, "_save_state", AsyncMock())
    monkeypatch.setattr(ra, "findings_of", lambda record: [])
    return await ra.add_evidence("cv", uuid.uuid4(), "ats:kubernetes", answer, db, provider, user_id=HARNESS_USER_ID)


async def _run_853b(door, db, provider, answer, monkeypatch):
    if door == "session":
        return await _door_session(db, provider, answer)
    if door == "review":
        return await _door_review(db, provider, answer, monkeypatch)
    return await _run(door, db, provider, answer, monkeypatch)


def _refused_with_reason(meta) -> list[tuple[str, str]]:
    return [(r["concept"], r["reason"]) for r in _last_record(meta).get("refused_denials") or []]


async def _assert_negation_elsewhere_refused_and_bare_kept(door, db, monkeypatch):
    await _seed_profile(db)
    await _run_853b(door, db, _Provider(_deny("Kubernetes")), ELSEWHERE_ANSWER, monkeypatch)
    meta = await _meta(db)
    assert "Kubernetes" not in _denied(meta), "a negation about something else denies nothing"
    assert _refused_with_reason(meta) == [("Kubernetes", "answer_negates_something_else")]
    await _run_853b(door, db, _Provider(_deny("Kubernetes")), BARE_ANSWER, monkeypatch)
    meta = await _meta(db)
    assert "Kubernetes" in _denied(meta), "a bare denial is the person's no"
    assert _refused_concepts(meta) == []


@pytest.mark.asyncio
async def test_seam_853b_interview_bridge(db, monkeypatch):
    await _assert_negation_elsewhere_refused_and_bare_kept("interview", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_853b_session_send_message_web_gap_click_and_agent(db, monkeypatch):
    await _assert_negation_elsewhere_refused_and_bare_kept("session", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_853b_testimony_bridge(db, monkeypatch):
    await _assert_negation_elsewhere_refused_and_bare_kept("testimony", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_853b_review_add_evidence(db, monkeypatch):
    await _assert_negation_elsewhere_refused_and_bare_kept("review", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_853b_agent_claims_bridge(db, monkeypatch):
    await _assert_negation_elsewhere_refused_and_bare_kept("claims", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_853b_enrich_router(db, monkeypatch):
    await _assert_negation_elsewhere_refused_and_bare_kept("enrich", db, monkeypatch)


@pytest.mark.asyncio
async def test_seam_853b_cv_assist_accept(db, monkeypatch):
    await _assert_negation_elsewhere_refused_and_bare_kept("cv_assist", db, monkeypatch)


# RULING I-4 — the one place an opening "Nein" counts: a reply about ONE
# concept (``answer_about``, rule 9 / MD-Q11 F8) that opens with a no denies
# exactly that concept; the same words without ``answer_about`` are refused.
OPENING_NO = "Nein, aber Docker kenne ich gut."


async def _door_interview_about(db, provider, answer, about):
    from applire.services.profile import _get_latest
    from applire.services.profile.reconcile.interview_bridge import reconcile_interview_turn

    record = await _get_latest(db, HARNESS_USER_ID)
    turn = await reconcile_interview_turn(
        db, profile_record=record, gap="Kubernetes", question=LINE_DE,
        answer=answer, provider=provider, session_id="seam-about", answer_about=about,
    )
    await db.commit()
    return turn


@pytest.mark.asyncio
async def test_seam_i4_opening_no_on_an_answer_about_reply_denies_exactly_that_concept(db):
    await _seed_profile(db)
    turn = await _door_interview_about(db, _Provider(_deny("Kubernetes", "Helm")), OPENING_NO, "Kubernetes")
    assert turn.denied_concepts == ["Kubernetes"] and turn.refused_denials == ["Helm"]
    assert "Kubernetes" in _denied(await _meta(db))


@pytest.mark.asyncio
async def test_seam_i4_opening_no_without_answer_about_is_refused(db):
    await _seed_profile(db)
    turn = await _door_interview_about(db, _Provider(_deny("Kubernetes")), OPENING_NO, None)
    assert turn.denied_concepts == [] and turn.refused_denials == ["Kubernetes"]


# --------------------------------------------------------------------------
# Delivery run 3 (2026-11-29): "Not the whole platform, the Django monolith
# remains" denied and demoted Django. The CLAUSE rule refuses it; a retraction
# stated in a sentence passes it and, the skill being held, is asked once
# (GB-22; was #485: demoted on its turn. MD-GB21: the clause rule decides first).

DJANGO_DELIVERED = (
    "I migrated two internal Frachtwerk services from Flask to FastAPI in 2024: async endpoints "
    "for webhook fan-out, with pydantic models shared with the consumer contract tests. Not the "
    "whole platform, the Django monolith remains, but I've shipped and operated FastAPI in production."
)


async def _seed_django(db):
    record = make_master_profile(profile_json={
        "personal_info": {"name": "Mara Test", "email": "mara@example.de"},
        "skills": [{"name": "Django", "category": "technical", "status": "confirmed"}],
        "work_experience": [{"id": W, "company": "Frachtwerk GmbH", "role": "Backend Engineer",
                             "start_date": "2019-01", "technologies": ["Django"]}],
    })
    db.add(record)
    await db.commit()


def _skill_status(meta_profile: dict, name: str):
    return [s.get("status") for s in meta_profile.get("skills") or [] if s.get("name") == name]


async def _profile_json(db) -> dict:
    from sqlalchemy import select

    from applire.models.profile import MasterProfile

    db.expire_all()
    return (await db.execute(select(MasterProfile))).scalars().one().profile_json or {}


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["interview", "testimony", "claims"])
@pytest.mark.parametrize("answer, stored", [
    (DJANGO_DELIVERED, False),
    ("Django haben wir nicht nur im Monolithen eingesetzt.", False),
    ("Ich habe bei Frachtwerk Flask-Services gebaut. Mit Django habe ich wirklich nie gearbeitet, "
     "das war ein anderes Team.", True),
    ("Nein.", True),
], ids=["delivered", "non_denying_nicht_nur", "retraction_in_a_longer_answer", "plain_no"])
async def test_seam_md_gb21_a_held_skill_passing_the_clause_rule_is_asked_not_written(db, door, answer, stored):
    # ``stored`` = the clause rule lets the denial through. GB-22: for a HELD
    # skill that means one question, nothing written on the turn (was #485:
    # denied and demoted at once); the answer is pinned in test_gb22_denial_check.py.
    await _seed_django(db)
    await _run(door, db, _Provider(_deny("Django")), answer, None)
    meta = await _meta(db)
    pj = await _profile_json(db)
    assert "Django" not in _denied(meta)
    assert _refused_concepts(meta) == ([] if stored else ["Django"])
    assert _skill_status(pj, "Django") == ["confirmed"]
    asked = [(c.get("context") or {}).get("concept") for c in (pj.get("metadata") or {}).get("pending_confirmations") or []
             if (c.get("context") or {}).get("kind") == "denial_check" and not c.get("resolved")]
    assert asked == (["Django"] if stored else [])

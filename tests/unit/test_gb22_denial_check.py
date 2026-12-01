# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GB-22 (founder ruling 2026-11-30; ADR-046 amended, family 9): a "no" to
something the profile holds is asked ONCE, with the profile's own words and
two buttons; only a confirmed no changes the profile.

Through the REAL session, reconcile engine, committer and SQLite; only the
provider (a scripted reconcile reply) and the question writer are doubles.
Doors: the web door (``routers.session.post_message``), the agent door through
``mcp.call_tool("send_message")`` (the agent answers with the typed key), and
the profile card (``POST /api/profile/confirmations/resolve`` and
``POST /api/profile/denial-checks/{id}/restore`` over the app). Synthetic
persona only.

Copy (RULING SG-2, capital Du / Dein):
  „Bist Du sicher? Dein Profil nennt X: „<quote>“. Hast Du mit X gearbeitet?"
  [Stimmt, nie mit X gearbeitet] [Doch, ich habe mit X gearbeitet]
RULING SG-3: „Doch" on an already contradictory entry withdraws the stored no
and makes the skill confirmed; the bare „Zurücknehmen" (G-5) keeps V-5b
(unconfirmed). Both are pinned below so the two acts stay apart.
"""
import copy
import importlib.util
import json
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from tests.support.profile_factory import HARNESS_USER_ID, make_master_profile, retire_live_profiles  # noqa: E402

W = "71111111-1111-4111-8111-111111111111"
P = "72222222-2222-4222-8222-222222222222"
CID = "cluster-backend"
QUOTE = "Senior Backend Engineer, Cargonaut GmbH: Python, Django, FastAPI"
Q_DE = f"Bist Du sicher? Dein Profil nennt Django: „{QUOTE}“. Hast Du mit Django gearbeitet?"
Q_EN = f"Are you sure? Your profile names Django: “{QUOTE}”. Have you worked with Django?"
NO_DE = "Stimmt, nie mit Django gearbeitet"
YES_DE = "Doch, ich habe mit Django gearbeitet"
ANSWER = "Mit Django habe ich nie gearbeitet, nur mit FastAPI."


def _profile(*, denied=(), skills=None):
    meta = {}
    if denied:
        meta["denied_concepts"] = [
            {"concept": c, "statement": f"Ich habe nie mit {c} gearbeitet.", "source": "interview",
             "date": "2026-11-01"} for c in denied
        ]
    return {
        "personal_info": {"name": "Daniel Beispiel", "email": "daniel@example.de"},
        "work_experience": [{
            "id": W, "company": "Cargonaut GmbH", "role": "Senior Backend Engineer", "start_date": "2020-01",
            "responsibilities": ["Betreut die Tracking-API"], "achievements": [],
            "technologies": ["Python", "Django", "FastAPI"],
        }],
        "projects": [{"id": P, "name": "Tracking API", "description": "Sendungsverfolgung",
                      "technologies": ["Django", "PostgreSQL"]}],
        "skills": skills if skills is not None else [
            {"id": "s-django", "name": "Django", "category": "technical", "status": "confirmed"},
            {"id": "s-k8s", "name": "Kubernetes", "category": "technical", "status": "confirmed"},
            {"id": "s-py", "name": "Python", "category": "technical", "status": "confirmed"},
        ],
        "metadata": meta,
    }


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


def _row(concept):
    return {"concept": concept, "surface_forms": [concept], "sources": ["required"], "fit_weight": 1.0,
            "status": "gap", "evidence": "", "claimable": False}


async def _seed(db, profile_json):
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from tests.support.owners_3c import link_job

    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex, raw_text="Backend Engineer. Django, Kubernetes.",
        role_title="Backend Engineer", required_skills=["Django", "Kubernetes"], nice_to_have_skills=[],
        keywords=[], seniority_level="Senior", company_culture_signals=[], language_requirement="Deutsch",
        jd_language="de",
    )
    await retire_live_profiles(db)
    profile = make_master_profile(profile_json=profile_json)
    db.add_all([job, profile])
    await db.flush()
    db.add(GapAnalysis(
        job_analysis_id=job.id, profile_id=profile.id, match_score=0.4, critical_gaps=[], minor_gaps=[],
        strengths=[], keyword_gaps=[], category_a=[], category_b=[], category_c=["Django", "Kubernetes"],
        keyword_ledger=[_row("Django"), _row("Kubernetes")],
        gap_clusters=[{"id": CID, "label": "Backend", "category": "C", "gaps": ["Django", "Kubernetes"],
                       "jd_skills": ["Django", "Kubernetes"], "jd_context": "", "coverage": "open",
                       "outcome": {"asked": 0, "covered": [], "declined": [], "session_ids": []}}],
    ))
    await db.commit()
    try:
        await link_job(db, job.id)
        await db.commit()
    except Exception:  # noqa: BLE001
        await db.rollback()
    return job


class _Provider:
    """The reconcile call answers ``reply``; every other call a harmless default."""

    def __init__(self, reply):
        self.reply = {"ops": [], "ambiguities": [], "denials": [], **reply}
        self.reconcile_calls = 0

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            self.reconcile_calls += 1
            return copy.deepcopy(self.reply)
        return {"approved": True}

    async def acomplete(self, prompt, **kw):
        return "unused"


def _writer():
    async def _gen(state, profile, provider, **kwargs):
        return {"question": "Erzähl mir von Deiner Arbeit mit Django.", "choices": []}
    return AsyncMock(side_effect=_gen)


async def _start(db, profile_json=None):
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    job = await _seed(db, profile_json or _profile())
    with patch("applire.services.session.question_generator_with_profile", new=_writer()):
        return await create_session(
            SessionCreateRequest(job_id=job.id, mode="targeted", target_gap=CID), db, _Provider({}),
            user_id=HARNESS_USER_ID,
        )


def _user():
    u = MagicMock()
    u.id = HARNESS_USER_ID
    return u


async def _web(db, sid, text, provider):
    from applire.routers.session import post_message
    from applire.schemas.session import SessionMessageRequest

    with (
        patch("applire.services.session.question_generator_with_profile", new=_writer()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        r = await post_message(sid, SessionMessageRequest(message=text), db, provider, _user())
    return r.model_dump(mode="json")


async def _agent(db, sid, text, provider):
    """The agent door as a stdio agent hits it: ``mcp.call_tool``."""
    from applire.mcp.server import mcp

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider", return_value=provider),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=HARNESS_USER_ID)),
        patch("applire.services.session.question_generator_with_profile", new=_writer()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        out = await mcp.call_tool("send_message", {"session_id": str(sid), "message": text})
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


DOORS = [_web, _agent]
#: What each door sends for a button: the web its label, the agent the typed key.
CONFIRM = {_web: NO_DE, _agent: "confirm_no"}
WORKED = {_web: YES_DE, _agent: "worked_with"}


async def _vault(db):
    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    return [r for r in rows if (r.profile_json or {}).get("work_experience")][-1].profile_json


async def _ledger(db):
    from applire.models.gap import GapAnalysis

    row = (await db.execute(select(GapAnalysis))).scalars().all()[-1]
    await db.refresh(row)
    return {e["concept"]: e for e in row.keyword_ledger}


def _open_checks(pj):
    return [c for c in (pj.get("metadata") or {}).get("pending_confirmations") or []
            if (c.get("context") or {}).get("kind") == "denial_check" and not c.get("resolved")]


def _skill(pj, name):
    return next(s for s in pj["skills"] if s["name"] == name)


def _techs(pj):
    return pj["work_experience"][0]["technologies"], pj["projects"][0]["technologies"]


def _denied(pj):
    return [d["concept"] for d in (pj.get("metadata") or {}).get("denied_concepts") or []]


# ── the ruled copy (SG-2) ─────────────────────────────────────────────────────


def test_the_ruled_question_and_buttons_in_both_languages():
    from applire.services.profile.reconcile import denial_check as dc
    from applire.services.profile.reconcile.confirmations import denial_check_confirmation
    from applire.schemas.profile import MasterProfileData

    profile = MasterProfileData.model_validate(_profile())
    places = dc.held_places(profile, "Django")
    assert [p["section"] for p in places] == ["work_experience", "projects", "skills"]
    ctx = dc._context(profile, "Django", places, state=dc.IN_FLIGHT, statement=ANSWER, source="interview")
    rc = denial_check_confirmation(context=ctx)
    assert rc.question_i18n == {"de": Q_DE, "en": Q_EN}
    assert rc.options_i18n == [
        {"de": NO_DE, "en": "Right, I never worked with Django"},
        {"de": YES_DE, "en": "No, I did work with Django"},
    ]
    assert rc.option_keys == ["confirm_no", "worked_with"]


# ── in flight: asked once, nothing changes on the turn ────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_a_no_to_a_held_item_is_asked_and_changes_nothing_on_its_turn(db, door):
    created = await _start(db)
    r = await door(db, created.session_id, ANSWER, _Provider({"denials": ["Django"]}))
    assert r["question"] == Q_DE
    assert r["choices"] == [NO_DE, YES_DE]
    prompt = r["pending_confirmations"][0]
    assert prompt["option_keys"] == ["confirm_no", "worked_with"]
    assert prompt["context"]["kind"] == "denial_check" and prompt["context"]["quote"] == QUOTE
    pj = await _vault(db)
    assert _skill(pj, "Django")["status"] == "confirmed"
    assert _techs(pj) == (["Python", "Django", "FastAPI"], ["Django", "PostgreSQL"])
    assert _denied(pj) == []
    assert len(_open_checks(pj)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_confirm_no_records_marks_denied_and_takes_x_out_of_every_list(db, door):
    created = await _start(db)
    await door(db, created.session_id, ANSWER, _Provider({"denials": ["Django"]}))
    await door(db, created.session_id, CONFIRM[door], _Provider({}))
    pj = await _vault(db)
    assert _denied(pj) == ["Django"]
    assert _skill(pj, "Django")["status"] == "denied", "marked, kept with history"
    assert _techs(pj) == (["Python", "FastAPI"], ["PostgreSQL"])
    assert _open_checks(pj) == []
    [rec] = pj["metadata"]["denial_checks"]
    assert rec["state"] == "confirmed_no" and rec["concept"] == "Django"
    assert sorted((t["section"], t["index"]) for t in rec["removed_technologies"]) == [
        ("projects", 0), ("work_experience", 1)]
    # The answer is the requirement ledger's write seam (ADR-059 cl. 3).
    assert (await _ledger(db))["Django"]["status"] == "denied"


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_worked_with_writes_nothing_and_the_answer_is_never_asked_again(db, door):
    created = await _start(db)
    await door(db, created.session_id, ANSWER, _Provider({"denials": ["Django"]}))
    await door(db, created.session_id, WORKED[door], _Provider({}))
    pj = await _vault(db)
    assert _skill(pj, "Django")["status"] == "confirmed"
    assert _techs(pj) == (["Python", "Django", "FastAPI"], ["Django", "PostgreSQL"])
    assert _denied(pj) == [] and _open_checks(pj) == []
    assert [r["state"] for r in pj["metadata"]["denial_checks"]] == ["taken_back"]
    assert (await _ledger(db))["Django"]["status"] != "denied"
    # The same sentence again: not asked twice, and its no is not recorded behind the person's back.
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.engine import reconcile
    from applire.services.profile.reconcile.ops import RequestConfirmation

    again = await reconcile(MasterProfileData.model_validate(pj), {"answer": ANSWER}, "interview",
                            _Provider({"denials": ["Django"]}))
    assert not [o for o in again.ops if isinstance(o, RequestConfirmation)]
    assert again.denials == []


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_an_answer_that_is_neither_button_is_reasked_once_then_left_open(db, door):
    """Closed forms: a button, else ONE re-ask; a second such answer writes
    nothing, the interview moves on and the question stays on the profile card."""
    created = await _start(db)
    await door(db, created.session_id, ANSWER, _Provider({"denials": ["Django"]}))
    r1 = await door(db, created.session_id, "Hmm, eher wenig", _Provider({}))
    assert Q_DE in r1["question"], "the same question, re-asked"
    assert r1["choices"] == [NO_DE, YES_DE]
    r2 = await door(db, created.session_id, "weiß ich nicht mehr", _Provider({}))
    assert Q_DE not in (r2["question"] or ""), "not asked a third time"
    pj = await _vault(db)
    assert _skill(pj, "Django")["status"] == "confirmed" and _denied(pj) == []
    assert len(_open_checks(pj)) == 1, "left open for the profile card"
    assert not pj["metadata"].get("denial_checks")


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_a_no_naming_two_held_things_asks_two_questions_one_after_another(db, door):
    created = await _start(db)
    r = await door(db, created.session_id, "Weder Django noch Kubernetes habe ich je benutzt.",
                   _Provider({"denials": ["Django", "Kubernetes"]}))
    assert r["question"] == Q_DE
    r2 = await door(db, created.session_id, CONFIRM[door], _Provider({}))
    assert r2["question"] == ("Bist Du sicher? Dein Profil nennt Kubernetes: „Kubernetes“. "
                              "Hast Du mit Kubernetes gearbeitet?")
    await door(db, created.session_id, WORKED[door].replace("Django", "Kubernetes"), _Provider({}))
    pj = await _vault(db)
    assert _denied(pj) == ["Django"]
    assert _skill(pj, "Django")["status"] == "denied" and _skill(pj, "Kubernetes")["status"] == "confirmed"


@pytest.mark.asyncio
async def test_a_no_to_an_item_the_profile_does_not_hold_is_recorded_on_its_turn(db):
    created = await _start(db)
    r = await _web(db, created.session_id, "Mit Rust habe ich nie gearbeitet.", _Provider({"denials": ["Rust"]}))
    assert "Bist Du sicher" not in (r["question"] or "")
    pj = await _vault(db)
    assert _denied(pj) == ["Rust"] and _open_checks(pj) == []


# ── already contradictory: the card of stored "no" answers (SG-6, SG-3) ───────


def _contradicted_profile():
    # A recorded "no Django" beside Django in a position's and a project's
    # technologies; the skill itself is held as denied by the persisted floor.
    return _profile(denied=("Django",), skills=[
        {"id": "s-django", "name": "Django", "category": "technical", "status": "denied"},
        {"id": "s-py", "name": "Python", "category": "technical", "status": "confirmed"},
    ])


async def _card_client(db):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers.profile import router

    app = FastAPI()
    app.include_router(router)

    async def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=HARNESS_USER_ID))
    app.dependency_overrides[get_auth_provider] = lambda: auth
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers={"Origin": "http://test"})


async def _seed_contradicted(db):
    """A stored contradiction gets its question on the next committed write."""
    from applire.services.profile import _get_latest
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import UpsertSkill

    await _seed(db, _contradicted_profile())
    record = await _get_latest(db, HARNESS_USER_ID)
    await commit_ops(db, [UpsertSkill(name="SQL", category="technical", said="SQL")],
                     CommitProvenance(source="manual_edit", intake="manual_edit", actor="candidate"),
                     record=record, grounding=None, snapshot=None)
    await db.commit()
    pj = await _vault(db)
    [check] = _open_checks(pj)
    return check


@pytest.mark.asyncio
async def test_a_stored_contradiction_is_parked_once_with_the_profiles_words(db):
    check = await _seed_contradicted(db)
    assert check["context"]["state"] == "contradicted"
    assert check["question_i18n"]["de"] == Q_DE
    # Another write does not park it twice.
    from applire.services.profile import _get_latest
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import UpsertSkill

    await commit_ops(db, [UpsertSkill(name="Go", category="technical", said="Go")],
                     CommitProvenance(source="manual_edit", intake="manual_edit", actor="candidate"),
                     record=await _get_latest(db, HARNESS_USER_ID), grounding=None, snapshot=None)
    await db.commit()
    assert len(_open_checks(await _vault(db))) == 1


@pytest.mark.asyncio
async def test_worked_with_on_a_contradicted_entry_withdraws_the_no_and_confirms_the_skill(db):
    """RULING SG-3: the button is the person's own statement that they worked with X."""
    check = await _seed_contradicted(db)
    async with await _card_client(db) as ac:
        r = await ac.post("/api/profile/confirmations/resolve",
                          json={"confirmation_id": check["confirmation_id"], "chosen_option": "worked_with"})
    assert r.status_code == 200, r.text
    pj = await _vault(db)
    assert _denied(pj) == []
    assert [w["concept"] for w in pj["metadata"]["withdrawn_denials"]] == ["Django"]
    assert _skill(pj, "Django")["status"] == "confirmed"
    assert _techs(pj) == (["Python", "Django", "FastAPI"], ["Django", "PostgreSQL"]), "technologies untouched"


@pytest.mark.asyncio
async def test_the_bare_take_back_on_the_card_keeps_v5b_unconfirmed(db):
    """RULING V-5b (kept by SG-3): „Zurücknehmen" revokes, it does not claim."""
    await _seed_contradicted(db)
    async with await _card_client(db) as ac:
        r = await ac.post("/api/profile/denials/withdraw", json={"concept": "Django"})
    assert r.status_code == 200, r.text
    pj = await _vault(db)
    assert _denied(pj) == []
    assert _skill(pj, "Django")["status"] == "unconfirmed"


@pytest.mark.asyncio
async def test_confirm_no_on_a_contradicted_entry_takes_x_out_and_restore_puts_it_back(db):
    check = await _seed_contradicted(db)
    async with await _card_client(db) as ac:
        r = await ac.post("/api/profile/confirmations/resolve",
                          json={"confirmation_id": check["confirmation_id"], "chosen_option": NO_DE})
        assert r.status_code == 200, r.text
        pj = await _vault(db)
        assert _denied(pj) == ["Django"], "the no stays"
        assert _techs(pj) == (["Python", "FastAPI"], ["PostgreSQL"])
        [rec] = pj["metadata"]["denial_checks"]
        assert rec["state"] == "confirmed_no" and rec["asked_as"] == "contradicted"

        r = await ac.post(f"/api/profile/denial-checks/{rec['id']}/restore")
        assert r.status_code == 200, r.text
        pj = await _vault(db)
        assert _techs(pj) == (["Python", "Django", "FastAPI"], ["Django", "PostgreSQL"]), "back at their places"
        assert _denied(pj) == []
        assert _skill(pj, "Django")["status"] == "unconfirmed", "restoring is not claiming (V-5b)"
        assert pj["metadata"]["denial_checks"][0]["state"] == "restored"

        again = await ac.post(f"/api/profile/denial-checks/{rec['id']}/restore")
        assert again.status_code == 409 and again.json()["detail"] == "denial_check_not_restorable"


@pytest.mark.asyncio
async def test_a_card_answer_that_is_neither_button_writes_nothing_and_stays_open(db):
    check = await _seed_contradicted(db)
    async with await _card_client(db) as ac:
        r = await ac.post("/api/profile/confirmations/resolve",
                          json={"confirmation_id": check["confirmation_id"], "chosen_option": "vielleicht"})
    assert r.status_code == 200, r.text
    pj = await _vault(db)
    assert _denied(pj) == ["Django"] and _techs(pj)[0] == ["Python", "Django", "FastAPI"]
    assert len(_open_checks(pj)) == 1


@pytest.mark.asyncio
async def test_a_model_emitted_ask_without_the_code_built_keys_writes_nothing(db):
    """MD-4: the option keys are the proof the ask is family 9."""
    check = await _seed_contradicted(db)
    from applire.models.profile import MasterProfile, authorized_profile_write
    from sqlalchemy.orm.attributes import flag_modified

    row = [r for r in (await db.execute(select(MasterProfile))).scalars().all()
           if (r.profile_json or {}).get("work_experience")][-1]
    pj = copy.deepcopy(row.profile_json)
    for c in pj["metadata"]["pending_confirmations"]:
        if c["confirmation_id"] == check["confirmation_id"]:
            c["option_keys"] = []
    with authorized_profile_write():  # the test stands in for a model-emitted ask
        row.profile_json = pj
        flag_modified(row, "profile_json")
    await db.commit()
    async with await _card_client(db) as ac:
        await ac.post("/api/profile/confirmations/resolve",
                      json={"confirmation_id": check["confirmation_id"], "chosen_option": NO_DE})
    pj = await _vault(db)
    assert _techs(pj)[0] == ["Python", "Django", "FastAPI"]
    assert not pj["metadata"].get("denial_checks")


# ── migration 0095: the stored contradictions at upgrade ──────────────────────


def _migration():
    path = _backend / "alembic" / "versions" / "0095_denial_check_and_import_retry.py"
    spec = importlib.util.spec_from_file_location("m0095", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_migration_chains_onto_0094():
    m = _migration()
    assert (m.revision, m.down_revision) == ("0095", "0094")


def test_the_migration_parks_what_the_app_parks_with_the_same_words_and_key():
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile import denial_check as dc

    m = _migration()
    pj = copy.deepcopy(_contradicted_profile())
    assert m.park(pj) == 1
    [mig] = pj["metadata"]["pending_confirmations"]
    [app] = dc.contradicted_contexts(MasterProfileData.model_validate(_contradicted_profile()))
    assert mig["context"]["answer_key"] == app["answer_key"]
    assert mig["context"]["quote"] == app["quote"] and mig["context"]["held_at"] == app["held_at"]
    assert mig["question_i18n"]["de"] == Q_DE and mig["option_keys"] == ["confirm_no", "worked_with"]
    # The parked item loads as the app's PendingConfirmation, and is not parked twice.
    MasterProfileData.model_validate(pj)
    assert m.park(pj) == 0
    assert dc.contradicted_contexts(MasterProfileData.model_validate(pj)) == []
    assert m.unpark(pj) == 1 and pj["metadata"]["pending_confirmations"] == []


def test_the_migration_matcher_is_a_subset_of_the_apps():
    """A hit of the migration's narrower matcher is always a hit of the app's."""
    from applire.services.profile.reconcile.stance import declared_denial_matches

    m = _migration()
    pairs = [("Postgres", "PostgreSQL"), ("k8s", "Kubernetes"), ("Node.js", "node"), ("Django", "django"),
             ("Django", "Django REST Framework"), ("AWS", "Amazon Web Services"), ("Scikit-learn", "sklearn")]
    for concept, held in pairs:
        if m._norm(held) in m._forms(concept):
            assert declared_denial_matches(held, [concept]), (concept, held)


def test_the_migration_runs_on_a_database():
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    m = _migration()
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE cv_import_jobs (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE master_profiles (id INTEGER PRIMARY KEY, profile_json JSON, deleted_at TIMESTAMP)"))
        conn.execute(sa.text("INSERT INTO master_profiles VALUES (1, :pj, NULL), (2, :pj, '2026-01-01')"),
                     {"pj": json.dumps(_contradicted_profile())})
        with Operations.context(MigrationContext.configure(conn)):
            m.upgrade()
        rows = dict(conn.execute(sa.text("SELECT id, profile_json FROM master_profiles")).fetchall())
        live, deleted = json.loads(rows[1]), json.loads(rows[2])
        assert len(_open_checks(live)) == 1 and _open_checks(deleted) == []
        assert "retried" in [c["name"] for c in sa.inspect(conn).get_columns("cv_import_jobs")]
        with Operations.context(MigrationContext.configure(conn)):
            m.downgrade()
        rows = dict(conn.execute(sa.text("SELECT id, profile_json FROM master_profiles")).fetchall())
        assert _open_checks(json.loads(rows[1])) == []
        assert "retried" not in [c["name"] for c in sa.inspect(conn).get_columns("cv_import_jobs")]


@pytest.mark.asyncio
async def test_the_profile_review_walks_a_parked_check_with_one_reask(db):
    """The statement doors (testimony, claims) and the card's open questions are
    answered in the profile review (``run_interview`` without a job at the agent
    door): neither button → one re-ask; the typed key then decides."""
    from applire.services.session import create_profile_review_session, send_message

    await _seed_contradicted(db)
    # No UI language stored: the review speaks the conversation default (EN).
    created = await create_profile_review_session(db, _Provider({}), user_id=HARNESS_USER_ID)
    assert created.first_question == Q_EN
    assert created.choices == ["Right, I never worked with Django", "No, I did work with Django"]
    r1 = await send_message(created.session_id, "keine Ahnung", db, _Provider({}), user_id=HARNESS_USER_ID)
    assert Q_EN in (r1.question or "")
    await send_message(created.session_id, "confirm_no", db, _Provider({}), user_id=HARNESS_USER_ID)
    pj = await _vault(db)
    assert _techs(pj) == (["Python", "FastAPI"], ["PostgreSQL"])
    assert [r["state"] for r in pj["metadata"]["denial_checks"]] == ["confirmed_no"]


def test_a_confirmed_nos_history_record_grounds_nothing_and_reaches_no_prompt():
    """The record keeps the removed technology and the quote for the restore;
    neither may make the denied item "literally in the vault" nor reach a prompt."""
    from applire.services.keyword_ledger import _strip_denial_text, profile_literal_corpus
    from applire.services.prompt_view import PROMPT_EXCLUDED_METADATA_KEYS

    profile = {
        "skills": [{"name": "Python", "status": "confirmed"}],
        "metadata": {
            "denial_check_answered": ["kubernetes|confirm_no"],
            "denial_checks": [{
                "id": "r1", "concept": "Kubernetes", "answer": "confirm_no",
                "quote": "Platform Engineer, Beispiel AG: Kubernetes, Helm",
                "removed_technologies": [{"entry_id": "e1", "value": "Kubernetes"}],
            }],
        },
    }
    assert "kubernetes" not in profile_literal_corpus(profile)
    assert {"denial_check_answered", "denial_checks"} <= PROMPT_EXCLUDED_METADATA_KEYS
    assert "denial_checks" not in _strip_denial_text(profile)["metadata"]

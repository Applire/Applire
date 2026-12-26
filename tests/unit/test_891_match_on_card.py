# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#891 (ADR-035 amended 2026-12-26): an application carries the match value of its
current comparison, the number the gap view shows.

Both numbers are read through the real REST routes; the writers between the reads are
the real services with only the model doubled."""
from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker

sys.path.insert(0, str(Path(__file__).parent))

from applire.models.application import Application  # noqa: E402
from applire.models.flow import FlowSession  # noqa: E402
from applire.models.gap import GapAnalysis  # noqa: E402
from applire.models.gap_job import GapAnalysisJob  # noqa: E402
from applire.models.job import JobAnalysis  # noqa: E402
from applire.models.profile import MasterProfile, authorized_profile_write  # noqa: E402
from applire.ownership import owner_context  # noqa: E402
from applire.services import gap as gap_service  # noqa: E402
from test_853_no_example_session import _provider, db  # noqa: E402, F401 - db is a fixture
from test_859_ledger_new_evidence import _Provider  # noqa: E402
from test_890_closed_answers import _Q_API, _Q_ONE, _click, _start_fp, _take_back  # noqa: E402

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
CARD = ("match_score", "match_inputs_changed")


@pytest_asyncio.fixture
async def view(db):
    """Reads one application as the card, as the dossier and as the gap view."""
    from fastapi import FastAPI

    from applire.auth.deps import require_user
    from applire.db.session import get_db
    from applire.ownership import set_owner
    from applire.routers import application, job

    api = FastAPI()
    api.include_router(application.router)
    api.include_router(job.router)
    who = SimpleNamespace(id=None)

    async def user():
        set_owner(who.id)
        return SimpleNamespace(id=who.id)

    async def session():
        async with async_sessionmaker(db.bind, expire_on_commit=False)() as fresh:
            yield fresh  # what is stored, not what the test's session holds

    api.dependency_overrides[require_user] = user
    api.dependency_overrides[get_db] = session
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://t") as client:

        async def cards():
            r = await client.get("/api/applications")
            assert r.status_code == 200, r.text
            return {uuid.UUID(i["job_analysis_id"]): i for i in r.json()["items"]}

        async def card(job_id):
            listed = (await cards())[job_id]
            one = (await client.get(f"/api/applications/{listed['id']}")).json()
            keys = (*CARD, "comparison", "comparison_error")
            assert {k: one[k] for k in keys} == {k: listed[k] for k in keys}
            return listed

        async def gap_view(job_id):
            r = await client.get(f"/api/job/{job_id}/gaps")
            return r.json() if r.status_code == 200 else None

        async def same(job_id):
            """The card's number IS the gap view's; returns it."""
            c, g = await card(job_id), await gap_view(job_id)
            assert (c["match_score"], c["match_inputs_changed"]) == (g["match_score"], g["inputs_changed"])
            return c["match_score"]

        yield SimpleNamespace(who=who, client=client, cards=cards, card=card, gap_view=gap_view, same=same)


async def _application(db, job, owner, **kw):
    app = Application(user_id=owner, job_analysis_id=job.id, role_title=job.role_title, **kw)
    db.add(app)
    await db.commit()
    return app


async def _posting(db, owner, *, skills=("Rust",)):
    job = JobAnalysis(raw_text_hash=uuid.uuid4().hex, raw_text="x", role_title="Engineer",
                      required_skills=list(skills), nice_to_have_skills=[], keywords=[],
                      company_culture_signals=[], language_requirement="en")
    db.add(job)
    await db.commit()
    await _application(db, job, owner)
    return job


def _analysis(job, profile, score, *, minutes=0, **kw):
    kw.setdefault("gap_inputs_fingerprint", gap_service._gap_inputs_fingerprint(job, profile))
    return GapAnalysis(job_analysis_id=job.id, profile_id=profile.id, user_id=profile.user_id,
                       match_score=score, created_at=NOW + timedelta(minutes=minutes), **kw)


async def _job_run(db, job, owner, status, *, minutes=0, error_code=None):
    db.add(GapAnalysisJob(job_analysis_id=job.id, user_id=owner, status=status, error_code=error_code,
                          created_at=NOW + timedelta(minutes=minutes)))
    await db.commit()


@pytest_asyncio.fixture
async def person(db, view):
    from tests.support.profile_factory import make_master_profile

    profile = make_master_profile(profile_json={
        "personal_info": {"name": "Mara Test"}, "skills": [{"name": "Python", "category": "technical"}]})
    db.add(profile)
    await db.commit()
    view.who.id = profile.user_id
    return profile


async def _edit(db, profile, **personal_or_skill):
    pj = {**profile.profile_json}
    if "skill" in personal_or_skill:
        pj["skills"] = [*pj["skills"], {"name": personal_or_skill["skill"], "category": "technical"}]
    if "email" in personal_or_skill:
        pj["personal_info"] = {**pj["personal_info"], "email": personal_or_skill["email"]}
    with authorized_profile_write():
        profile.profile_json = pj
    await db.commit()


# ── states ───────────────────────────────────────────────────────────────────


async def test_without_a_comparison_there_is_no_number(db, view, person):
    job = await _posting(db, person.user_id)
    c = await view.card(job.id)
    assert (c["match_score"], c["match_inputs_changed"], c["comparison"]) == (None, False, None)
    assert await view.gap_view(job.id) is None


@pytest.mark.parametrize("score", [0.0, 0.584, 1.0])
async def test_the_card_serves_the_gap_views_number(db, view, person, score):
    job = await _posting(db, person.user_id)
    db.add(_analysis(job, person, score))
    await db.commit()
    assert await view.same(job.id) == score


async def test_the_newest_live_analysis_counts(db, view, person):
    job = await _posting(db, person.user_id)
    newest = _analysis(job, person, 0.9, minutes=9)
    db.add_all([_analysis(job, person, 0.7, minutes=5), newest, _analysis(job, person, 0.3)])
    await db.commit()
    assert await view.same(job.id) == 0.9
    newest.deleted_at = NOW
    await db.commit()
    assert await view.same(job.id) == 0.7


@pytest.mark.parametrize("status,said", [("pending", "waiting"), ("processing", "running")])
async def test_while_a_comparison_waits_or_runs_there_is_no_number(db, view, person, status, said):
    fresh, again = await _posting(db, person.user_id), await _posting(db, person.user_id)
    db.add(_analysis(again, person, 0.6))
    await _job_run(db, fresh, person.user_id, status)
    await _job_run(db, again, person.user_id, status, minutes=5)
    for job in (fresh, again):
        c = await view.card(job.id)
        assert (c["match_score"], c["match_inputs_changed"], c["comparison"]) == (None, False, said)


async def test_a_failed_comparison_says_why_and_an_older_result_stands(db, view, person):
    failed, older = await _posting(db, person.user_id), await _posting(db, person.user_id)
    db.add(_analysis(older, person, 0.6))
    for job in (failed, older):
        await _job_run(db, job, person.user_id, "failed", minutes=5, error_code="provider_key_required")
    c = await view.card(failed.id)
    assert (c["match_score"], c["comparison"], c["comparison_error"]) == (None, "failed", "provider_key_required")
    c = await view.card(older.id)
    assert (c["comparison"], c["comparison_error"]) == ("ready", None)
    assert await view.same(older.id) == 0.6


async def test_a_posting_without_weighted_requirements_has_a_comparison_and_no_number(db, view, person):
    job = await _posting(db, person.user_id, skills=())
    db.add(_analysis(job, person, None))
    await db.commit()
    c = await view.card(job.id)
    assert (c["match_score"], c["comparison"]) == (None, "ready")


async def test_a_changed_profile_or_posting_is_said_on_the_card_too(db, view, person):
    job, other = await _posting(db, person.user_id), await _posting(db, person.user_id)
    db.add_all([_analysis(job, person, 0.6), _analysis(other, person, 0.5)])
    await db.commit()
    await _edit(db, person, email="new@example.org")  # nothing a comparison reads
    assert await view.same(job.id) == 0.6
    assert (await view.card(job.id))["match_inputs_changed"] is False

    other.required_skills = ["Go"]
    await db.commit()
    assert await view.same(other.id) == 0.5 and (await view.card(other.id))["match_inputs_changed"] is True
    assert (await view.card(job.id))["match_inputs_changed"] is False

    await _edit(db, person, skill="Rust")
    assert await view.same(job.id) == 0.6 and (await view.card(job.id))["match_inputs_changed"] is True


async def test_an_analysis_from_before_the_fingerprints_reads_the_same_on_both(db, view, person):
    old, older = await _posting(db, person.user_id), await _posting(db, person.user_id)
    db.add_all([
        _analysis(old, person, 0.6, gap_inputs_fingerprint=None, input_fingerprint="other"),
        _analysis(older, person, 0.4, gap_inputs_fingerprint=None),
    ])
    await db.commit()
    await view.same(old.id), await view.same(older.id)
    assert (await view.card(old.id))["match_inputs_changed"] is True
    assert (await view.card(older.id))["match_inputs_changed"] is False


async def test_a_score_outlives_its_profile_without_a_claim_about_changes(db, view, person):
    job = await _posting(db, person.user_id)
    db.add(_analysis(job, person, 0.6))
    person.deleted_at = NOW
    await db.commit()
    assert await view.same(job.id) == 0.6


async def test_cancelled_removed_and_added_again(db, view, person):
    from applire.schemas.application import CreateApplicationRequest
    from applire.services.application import create_application, delete_application

    job = await _posting(db, person.user_id)
    db.add(_analysis(job, person, 0.6))
    [app] = (await db.execute(select(Application))).scalars()
    app_id = app.id
    app.user_status = "cancelled"
    await db.commit()
    assert await view.same(job.id) == 0.6
    with owner_context(person.user_id):
        await delete_application(app_id, person.user_id, db)
    assert await view.cards() == {}
    with owner_context(person.user_id):
        for _ in range(2):  # the same posting twice is one application
            await create_application(person.user_id, CreateApplicationRequest(job_analysis_id=job.id), db)
    assert len(await view.cards()) == 1
    assert (await view.gap_view(job.id) or {}).get("match_score") == (await view.card(job.id))["match_score"]


async def test_another_persons_score_for_the_same_posting_is_never_served(db, view, person, monkeypatch):
    """The ORM guard is defence in depth; switched off, the statement's own key holds."""
    from applire import ownership
    from applire.models.user import User

    monkeypatch.setattr(ownership, "GUARD_ENABLED", False)
    other = User(id=uuid.uuid4(), email="other@example.org")
    job = await _posting(db, person.user_id)
    foreign = _analysis(job, person, 0.9, minutes=5)
    foreign_profile = MasterProfile(user_id=other.id)
    with authorized_profile_write():
        foreign_profile.profile_json = {"personal_info": {}}
    db.add_all([other, foreign_profile])
    await db.commit()
    foreign.user_id, foreign.profile_id = other.id, foreign_profile.id
    db.add(foreign)
    await db.commit()
    assert (await view.card(job.id))["match_score"] is None
    assert await view.gap_view(job.id) is None
    db.add(_analysis(job, person, 0.2))
    await db.commit()
    assert await view.same(job.id) == 0.2


# ── after what changes the stored score ──────────────────────────────────────


async def test_the_numbers_agree_through_an_interview_and_a_generation(db, view):
    from applire.services.keyword_ledger import refresh_persist_and_rescore

    job, profile, row, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    view.who.id = profile.user_id
    await _application(db, job, profile.user_id)
    start = await view.same(job.id)

    await _click(db, created.session_id, "does_not_apply", writer)
    await view.same(job.id)
    await _take_back(db, created.session_id, "Kubernetes")
    assert await view.same(job.id) == start

    # A document reads the profile text the comparison has not read and raises a row.
    row.evidence_seen = gap_service.evidence_fingerprints(profile.profile_json)
    await db.commit()
    await _edit(db, profile, skill="FastAPI")
    provider = _Provider({"FastAPI": ("done", "FastAPI")})
    await refresh_persist_and_rescore(row, profile.profile_json, db, seam="cv generation",
                                      provider=provider, job=job)
    assert len(provider.calls) == 1
    raised = await view.same(job.id)
    assert raised > 0.25 and raised != start
    assert (await view.card(job.id))["match_inputs_changed"] is True


# ── the list is only read ────────────────────────────────────────────────────


async def _statements(db, call):
    seen: list[str] = []
    engine = db.bind.sync_engine

    def spy(conn, cursor, statement, *a):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", spy)
    try:
        await call()
    finally:
        event.remove(engine, "before_cursor_execute", spy)
    return seen


async def test_the_number_of_queries_does_not_grow_and_nothing_is_written(db, view, person):
    async def add(n):
        for _ in range(n):
            job = await _posting(db, person.user_id)
            flow = FlowSession(user_id=person.user_id, job_id=job.id, current_step="gap_analysis")
            db.add_all([flow, _analysis(job, person, 0.5)])
            await db.flush()
            app = (await db.execute(select(Application).where(Application.job_analysis_id == job.id))).scalar_one()
            app.flow_session_id = flow.id
        await db.commit()

    with patch("applire.providers.get_provider", side_effect=AssertionError("no model on a read")):
        await add(1)
        one = await _statements(db, view.cards)
        await add(49)
        fifty = await _statements(db, view.cards)
    assert len(await view.cards()) == 50
    assert len(one) == len(fifty) == 9, "\n\n".join(fifty)
    assert all(s.lstrip().upper().startswith("SELECT") for s in fifty)


async def test_an_agent_reads_the_same_number(db, view, person):
    from test_application_served_status import _call

    job = await _posting(db, person.user_id)
    db.add(_analysis(job, person, 0.584))
    await db.commit()
    await _edit(db, person, skill="Rust")
    card = await view.card(job.id)
    with patch("applire.mcp.server._current_user_id", return_value=person.user_id):
        one = await _call("get_application", {"application_id": card["id"]}, db)
        listed = await _call("list_applications", {}, db)
    listed = listed[0] if isinstance(listed, list) else listed
    for got in (one, listed):
        assert (got["match_score"], got["match_inputs_changed"]) == (0.584, True)

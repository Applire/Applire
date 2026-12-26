# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-109: the server starts the comparison once every file is read (#888),
and the step of the guided start is the server's (#887).

Real services and real REST routes on SQLite with the owner guard on; only the
model work is stubbed (``analyze_gaps``, ``upload_cv``, ``_apply_merge``).
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from applire.db.session import Base, get_db
from applire.models.application import Application
from applire.models.flow import FlowSession
from applire.models.gap import GapAnalysis
from applire.models.gap_job import GapAnalysisJob
from applire.models.import_job import CVImportJob
from applire.models.job import JobAnalysis
from applire.models.profile import MasterProfile, authorized_profile_write
from applire.models.session import InterviewSession
from applire.models.uploads import UploadRecord
from applire.models.user import User
from applire.models.user_settings import UserSettings
from applire.ownership import owner_context
from applire.providers.llm.mock import MockLLMProvider
from applire.schemas.profile import CVUploadResponse, MasterProfileData
from applire.services import comparisons, guided_start
from applire.services.profile import import_jobs
from applire.services.profile.import_status import get_import_status, requirement_counts

pytestmark = pytest.mark.asyncio

NOW = datetime.now(timezone.utc)


@pytest_asyncio.fixture
async def S(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _person(S, name="a") -> uuid.UUID:
    async with S() as db:
        user = User(email=f"{name}-{uuid.uuid4().hex[:6]}@example.org")
        db.add(user)
        await db.commit()
        return user.id


async def _profile(S, uid, *, conflicts=()) -> None:
    from applire.services.profile.commit import create_profile_record

    data = MasterProfileData.model_validate(
        {
            "personal_info": {"name": "Jana Berger"},
            "metadata": {"pending_conflicts": list(conflicts)},
        }
    )
    with owner_context(uid):
        async with S() as db:
            row = await create_profile_record(db, uid)
            with authorized_profile_write():
                row.profile_json = data.model_dump(mode="json")
            await db.commit()


async def _posting(S, uid, *, step="jd_analysis", title="Projektleitung") -> uuid.UUID:
    """A posting, the person's application and its flow."""
    async with S() as db:
        with owner_context(uid):
            job = JobAnalysis(
                role_title=title, raw_text=title, raw_text_hash=uuid.uuid4().hex,
                required_skills=[], nice_to_have_skills=[], keywords=[],
                company_culture_signals=[], language_requirement="",
            )
            db.add(job)
            await db.flush()
            app = Application(user_id=uid, job_analysis_id=job.id, role_title=title)
            db.add(app)
            await db.flush()
            flow = FlowSession(
                user_id=uid, job_id=job.id, current_step=step, application_id=app.id
            )
            db.add(flow)
            await db.flush()
            app.flow_session_id = flow.id
            await db.commit()
            return job.id


async def _file(S, uid, status, *, result=None, minutes=0, name="cv.pdf") -> uuid.UUID:
    async with S() as db:
        with owner_context(uid):
            job = CVImportJob(
                user_id=uid, filename=name, status=status, result=result,
                created_at=NOW + timedelta(minutes=minutes),
            )
            db.add(job)
            await db.commit()
            return job.id


async def _held(S, uid, *, name="other.pdf") -> tuple[uuid.UUID, uuid.UUID]:
    async with S() as db:
        with owner_context(uid):
            up = UploadRecord(
                user_id=uid, original_filename=name, content_hash="x", mime_type="application/pdf",
                file_path="p", byte_size=1, gate_status="name_divergence",
                staged_extraction={"personal_info": {"name": "Maria Klein"}},
            )
            db.add(up)
            await db.commit()
            sid = up.id
    result = {
        "status": "GATED", "staged_id": str(sid), "gate": "name_divergence",
        "account_name": "Jana Berger", "cv_name": "Maria Klein",
    }
    return await _file(S, uid, "ready", result=result, name=name), sid


async def _want(S, uid, jid):
    async with S() as db:
        with owner_context(uid):
            return await comparisons.want_comparison(db, job_analysis_id=jid, user_id=uid)


async def _rows(S, uid, Model):
    async with S() as db:
        with owner_context(uid):
            return list((await db.execute(select(Model).where(Model.user_id == uid))).scalars())


async def _status(S, uid):
    async with S() as db:
        with owner_context(uid):
            return await get_import_status(db, user_id=uid)


@pytest.fixture
def model(monkeypatch, S):
    """Stands in for the model: stores an analysis like the real one does."""
    calls: list[uuid.UUID] = []
    ledger = [
        {"concept": "A", "status": "direct", "fit_weight": 1.0, "claimable": True},
        {"concept": "B", "status": "partial", "fit_weight": 0.5, "claimable": True},
        {"concept": "C", "status": "gap", "fit_weight": 1.0, "claimable": False},
    ]
    state = SimpleNamespace(calls=calls, during=None, fail=None)

    async def analyze(job_id, db, provider, *, user_id=None, answer_scope=None):
        from applire.services.profile import get_profile_for_user
        from applire.services.profile.import_guard import refuse_if_erased

        calls.append(job_id)
        if state.during:
            await state.during()
        if state.fail:
            raise state.fail
        await refuse_if_erased(db)
        profile = await get_profile_for_user(db, user_id)
        if profile is None:
            raise LookupError("no profile")
        row = GapAnalysis(
            user_id=user_id, job_analysis_id=job_id, profile_id=profile.id,
            critical_gaps=[], minor_gaps=[], strengths=[], keyword_gaps=[],
            keyword_ledger=ledger, match_score=0.5,
        )
        db.add(row)
        await db.commit()
        return row

    monkeypatch.setattr("applire.services.gap.analyze_gaps", analyze)
    monkeypatch.setattr("applire.services.gap_jobs.get_provider", lambda: object())
    return state


# --- when it runs -----------------------------------------------------------


@pytest.mark.parametrize("open_state", ["pending", "processing", "held"])
async def test_it_waits_for_every_open_file_and_starts_after_the_last(S, model, open_state):
    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    await _file(S, uid, "ready", result={"status": "COMPLETE"})
    if open_state == "held":
        fid, sid = await _held(S, uid)
    else:
        fid = await _file(S, uid, open_state)
    await _want(S, uid, jid)
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert model.calls == []
    assert (await _status(S, uid)).comparisons[0].state == "waiting"

    async with S() as db:
        with owner_context(uid):
            if open_state == "held":
                await import_jobs.answer_held_file(db, fid, action="discard", user_id=uid)
            else:
                (await db.get(CVImportJob, fid)).status = "ready"
                await db.commit()
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert model.calls == [jid]
    [flow] = await _rows(S, uid, FlowSession)
    [analysis] = await _rows(S, uid, GapAnalysis)
    assert (flow.current_step, flow.gap_analysis_id) == ("gap_analysis", analysis.id)


async def test_a_failed_file_does_not_hold_it_back(S, model):
    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    await _file(S, uid, "failed")
    await _want(S, uid, jid)
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert model.calls == [jid]


async def test_without_a_profile_it_keeps_waiting(S, model):
    uid = await _person(S)
    jid = await _posting(S, uid)
    await _want(S, uid, jid)
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert model.calls == []
    await _profile(S, uid)
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert model.calls == [jid]


@pytest.mark.parametrize("how", ["interview", "cancelled", "deleted"])
async def test_an_automatic_one_is_dropped_once_nobody_needs_it(S, model, how):
    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid, step="interview" if how == "interview" else "jd_analysis")
    await _want(S, uid, jid)
    async with S() as db:
        with owner_context(uid):
            app = (await db.execute(select(Application))).scalar_one()
            if how == "cancelled":
                app.user_status = "cancelled"
            if how == "deleted":
                app.deleted_at = NOW
            await db.commit()
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert model.calls == []
    assert (await _rows(S, uid, GapAnalysisJob))[0].deleted_at is not None


async def test_the_same_row_asked_for_by_the_person_runs_past_that_step(S, model):
    from applire.services.gap_jobs import create_gap_job

    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid, step="interview")
    first = await _want(S, uid, jid)
    async with S() as db:
        with owner_context(uid):
            asked = await create_gap_job(db, job_analysis_id=jid, user_id=uid)
    assert asked.id == first.id
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert model.calls == [jid]
    assert (await _rows(S, uid, FlowSession))[0].current_step == "interview"


# --- exactly once -----------------------------------------------------------


async def test_many_triggers_at_once_run_it_once(S, model):
    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    model.during = lambda: asyncio.sleep(0.05)
    await asyncio.gather(*(_want(S, uid, jid) for _ in range(2)))
    await asyncio.gather(
        *(comparisons.run_due_comparisons(uid, session_factory=S) for _ in range(6))
    )
    assert model.calls == [jid]
    assert await _want(S, uid, jid) is None  # analysed: a second tab stores nothing


@pytest.mark.parametrize("when", ["pending", "running"])
async def test_a_hand_started_one_joins_the_automatic_one(S, rest, model, when):
    """The person presses the button while the automatic row waits or runs."""
    from applire.services.comparisons import _run_due

    await _profile(S, rest.uid)
    jid = await _posting(S, rest.uid)
    row = await _want(S, rest.uid, jid)
    asked = []

    async def press():
        asked.append((await rest.client.post(f"/api/job/{jid}/gap-jobs")).json())

    if when == "running":
        model.during = press
    else:
        await press()
    await _run_due(rest.uid, S)
    await _run_due(rest.uid, S)  # what the second request's own kick does
    assert [a["gap_job_id"] for a in asked] == [str(row.id)]
    assert model.calls == [jid]
    assert len(await _rows(S, rest.uid, GapAnalysis)) == 1


@pytest.mark.parametrize("stale", [True, False])
async def test_a_slow_run_never_lands_on_a_newer_result(S, monkeypatch, stale):
    """The real ``analyze_gaps``: while it works, the profile changes and an
    analysis of the new profile is stored. The old one is not put on top."""
    from applire.services import gap

    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    provider = MockLLMProvider()
    real = provider.aparse_json
    first = True

    async def slow(*a, **k):
        nonlocal first
        if first:
            first = False
            async with S() as other:
                row = (await other.execute(select(MasterProfile))).scalar_one()
                old = row.profile_json
                with authorized_profile_write():
                    row.profile_json = {**old, "professional_summary": {"text": "new"}}
                await other.commit()
                await gap.analyze_gaps(jid, other, provider, user_id=uid)
                if not stale:  # changed back: this run's input is the current one
                    with authorized_profile_write():
                        row.profile_json = old
                    await other.commit()
        return await real(*a, **k)

    monkeypatch.setattr(provider, "aparse_json", slow)
    with owner_context(uid):
        async with S() as db:
            result = await gap.analyze_gaps(jid, db, provider, user_id=uid)
            latest = await gap._latest_gap_analysis(jid, db, user_id=uid)
    assert latest.id == result.id
    assert len(await _rows(S, uid, GapAnalysis)) == (1 if stale else 2)


async def test_other_people_are_not_touched(S, model):
    a, b = await _person(S, "a"), await _person(S, "b")
    for uid in (a, b):
        await _profile(S, uid)
    ja, jb = await _posting(S, a), await _posting(S, b)
    await _file(S, b, "processing")
    await _want(S, a, ja)
    await _want(S, b, jb)
    await comparisons.run_due_comparisons(a, session_factory=S)
    assert model.calls == [ja]
    assert [f.state for f in (await _status(S, a)).files] == []
    assert [f.state for f in (await _status(S, b)).files] == ["reading"]


# --- restart ----------------------------------------------------------------


async def test_a_restart_names_the_lost_files_and_starts_the_comparison_again(S, model):
    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    for status in ("pending", "processing"):
        await _file(S, uid, status)
    held, _ = await _held(S, uid)
    async with S() as db:
        with owner_context(uid):
            (await db.get(CVImportJob, held)).status = "processing"  # being taken over
            db.add(GapAnalysisJob(user_id=uid, job_analysis_id=jid, status="processing", attempts=1))
            await db.commit()
    await comparisons.recover_at_start(session_factory=S)
    seen = {(f.state, f.error_code) for f in (await _status(S, uid)).files}
    assert seen == {("failed", "interrupted"), ("question", "interrupted")}
    async with S() as db:
        with owner_context(uid):
            await import_jobs.answer_held_file(db, held, action="discard", user_id=uid)
    # nobody calls it: the loop finds it
    stop = asyncio.Event()
    loop = asyncio.create_task(
        comparisons.run_comparison_loop(stop, interval=0.02, session_factory=S)
    )
    for _ in range(200):
        await asyncio.sleep(0.02)
        if (await _rows(S, uid, FlowSession))[0].current_step == "gap_analysis":
            break
    stop.set()
    await loop
    assert model.calls == [jid]
    assert (await _rows(S, uid, FlowSession))[0].current_step == "gap_analysis"


async def test_a_job_that_keeps_ending_the_process_is_given_up(S):
    assert comparisons.MAX_ATTEMPTS == 3
    uid = await _person(S)
    jid = await _posting(S, uid)
    async with S() as db:
        with owner_context(uid):
            db.add(GapAnalysisJob(
                user_id=uid, job_analysis_id=jid, status="processing",
                attempts=comparisons.MAX_ATTEMPTS,
            ))
            await db.commit()
    await comparisons.recover_at_start(session_factory=S)
    [job] = await _rows(S, uid, GapAnalysisJob)
    assert (job.status, job.error_code) == ("failed", "gap_failed")


# --- its own admission ------------------------------------------------------


@pytest.mark.parametrize("why", ["log_consent_required", "disabled"])
async def test_it_is_admitted_on_its_own(S, model, monkeypatch, why):
    from applire.services import allowance

    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    await _want(S, uid, jid)
    if why == "disabled":
        async with S() as db:
            (await db.get(User, uid)).disabled_at = NOW
            await db.commit()
    else:
        async def refuse(db, user, action, ref=None):
            raise allowance.AdmissionRefused("log_consent_required")

        monkeypatch.setattr(allowance, "admit", refuse)
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert model.calls == []
    [job] = await _rows(S, uid, GapAnalysisJob)
    assert job.status == "failed"
    assert job.error_code == ("account_unavailable" if why == "disabled" else why)


async def test_the_callers_payer_decision_never_reaches_the_run(S, model):
    from applire.services import allowance
    from applire.services.profile import import_guard

    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    await _want(S, uid, jid)
    foreign = allowance.PayerDecision("user", "model_work", uuid.uuid4(), key="k")
    token = allowance._decision.set(foreign)
    seen, exempt = [], []

    async def during():
        seen.append(allowance.current_decision())
        exempt.append(import_guard._exempt.get())

    model.during = during
    try:
        async with import_guard.merge_scope(uid):  # as inside an import
            await comparisons.run_due_comparisons(uid, session_factory=S)
    finally:
        allowance._decision.reset(token)
    # ...nor its exemption from "no profile change while an import runs".
    assert exempt == [frozenset()]
    assert seen[0].owner_id == uid and seen[0].payer == "instance"


async def test_an_erased_person_gets_no_analysis_back(S, model):
    from applire.services.profile import import_guard

    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    await _want(S, uid, jid)

    async def during():
        import_guard.note_erasure(uid)

    model.during = during
    await comparisons.run_due_comparisons(uid, session_factory=S)
    assert await _rows(S, uid, GapAnalysis) == []


async def test_the_real_analysis_asks_before_it_stores():
    """The seam in ``gap._run_analysis`` itself: the check stands before the add."""
    import inspect

    from applire.services import gap

    source = inspect.getsource(gap._run_analysis)
    assert source.index("await refuse_if_erased(db)") < source.index("db.add(record)")


# --- the end of an import starts it ------------------------------------------


async def test_the_last_import_starts_it_with_nobody_watching(S, model, monkeypatch):
    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)

    async def read(**kw):
        return CVUploadResponse(
            profile_id=uuid.uuid4(), status="COMPLETE", completeness_score=0.8, expires_at=NOW
        )

    monkeypatch.setattr("applire.services.profile.upload_cv", read)
    for name in ("get_provider", "get_storage", "get_ocr_extractor"):
        monkeypatch.setattr(f"applire.services.profile.import_jobs.{name}", lambda: None)
    with owner_context(uid):
        async with S() as db:
            files = [
                await import_jobs.create_import_job(db, filename=f"{i}.pdf", user_id=uid)
                for i in range(3)
            ]
        await _want(S, uid, jid)
        for f in files:
            assert model.calls == []
            await import_jobs.run_import_job_background(
                f.id, b"x", f.filename, "application/pdf", None, uid, session_factory=S
            )
    assert model.calls == [jid]
    status = await _status(S, uid)
    assert (status.read, status.total, status.active) == (3, 3, False)
    [done] = status.comparisons
    assert done.state == "ready"
    assert (done.requirements_total, done.requirements_covered, done.requirements_open) == (3, 2, 1)


# --- the held file ----------------------------------------------------------


async def _run_merge(S, uid, fid, monkeypatch, outcome):
    async def merge(db, staged_id, *, action, user_id=None, provider=None, **k):
        if isinstance(outcome, Exception):
            raise outcome
        (await db.get(UploadRecord, staged_id)).gate_status = "resolved_merged"
        await db.commit()
        return SimpleNamespace(conflicts=[], second_names=[])

    monkeypatch.setattr("applire.services.profile.resolve_staged_extraction", merge)
    monkeypatch.setattr("applire.services.profile.import_jobs.get_provider", lambda: None)
    with owner_context(uid):
        async with S() as db:
            sid = await import_jobs.answer_held_file(db, fid, action="merge", user_id=uid)
        assert (await _status(S, uid)).files[-1].state == "waiting"
        async with S() as db:  # the second tab
            with pytest.raises(import_jobs.ImportFileNotOpen):
                await import_jobs.answer_held_file(db, fid, action="merge", user_id=uid)
        await import_jobs.run_held_merge_background(fid, sid, uid, session_factory=S)


async def test_a_held_file_taken_over_counts_as_read_and_starts_the_comparison(S, model, monkeypatch):
    uid = await _person(S)
    await _profile(S, uid)
    jid = await _posting(S, uid)
    fid, sid = await _held(S, uid)
    [question] = (await _status(S, uid)).files
    assert (question.state, question.gate) == ("question", "name_divergence")
    assert (question.account_name, question.cv_name) == ("Jana Berger", "Maria Klein")
    assert question.staged_id == sid
    await _want(S, uid, jid)
    await _run_merge(S, uid, fid, monkeypatch, "ok")
    assert [f.state for f in (await _status(S, uid)).files] == ["read"]
    assert model.calls == [jid]


async def test_a_take_over_that_fails_puts_the_question_back(S, model, monkeypatch):
    from applire.exceptions import LLMTimeoutError

    uid = await _person(S)
    await _profile(S, uid)
    fid, _ = await _held(S, uid)
    await _run_merge(S, uid, fid, monkeypatch, LLMTimeoutError("slow"))
    [f] = (await _status(S, uid)).files
    assert (f.state, f.error_code) == ("question", "llm_timeout")


@pytest.mark.parametrize("gate,state", [("resolved_merged", ["read"]), ("resolved_discarded", [])])
async def test_an_answer_through_another_door_is_seen(S, gate, state):
    uid = await _person(S)
    _, sid = await _held(S, uid)
    async with S() as db:
        with owner_context(uid):
            (await db.get(UploadRecord, sid)).gate_status = gate
            await db.commit()
    assert [f.state for f in (await _status(S, uid)).files] == state


# --- the batch --------------------------------------------------------------


async def test_a_replacement_settles_the_failed_file_and_a_new_upload_starts_a_new_batch(S):
    uid = await _person(S)
    await _file(S, uid, "ready", result={"status": "COMPLETE"}, minutes=-9)
    failed = await _file(S, uid, "failed", minutes=-8)
    with owner_context(uid):
        async with S() as db:
            with pytest.raises(import_jobs.ImportFileNotOpen):
                await import_jobs.close_batch(db, user_id=uid)
            new = await import_jobs.create_import_job(
                db, filename="b.pdf", user_id=uid, replaces=failed
            )
            with pytest.raises(import_jobs.ImportFileNotOpen):  # twice
                await import_jobs.create_import_job(
                    db, filename="b.pdf", user_id=uid, replaces=failed
                )
        assert [f.state for f in (await _status(S, uid)).files] == ["read", "waiting"]
        async with S() as db:
            (await db.get(CVImportJob, new.id)).status = "ready"
            await db.commit()
            await import_jobs.create_import_job(db, filename="c.pdf", user_id=uid)
        assert [f.filename for f in (await _status(S, uid)).files] == ["c.pdf"]


async def test_only_this_batchs_open_contradictions_are_counted(S):
    uid = await _person(S)

    def c(cid, field="title"):
        return {"conflict_id": cid, "section": "work_experience", "field": field,
                "existing_value": "a", "incoming_value": "b", "source": "cv_upload"}

    await _profile(S, uid, conflicts=[c("1", "end_date"), c("2"), c("old")])
    await _file(S, uid, "ready", result={
        "status": "DRAFT",
        "conflicts": [{"conflict_id": i} for i in ("1", "2", "already-settled")],
    })
    status = await _status(S, uid)
    assert (status.conflicts, status.conflicts_on_end_date) == (2, True)


# --- numbers and steps ------------------------------------------------------


async def test_the_numbers_are_the_gap_views():
    """Shared with ``frontend/lib/__tests__/requirement-counts-parity.test.ts``."""
    cases = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "requirement_counts.json").read_text()
    )
    from applire.schemas.gap import KeywordLedgerEntry

    for case in cases:
        analysis = SimpleNamespace(
            keyword_ledger=[KeywordLedgerEntry(**e) for e in case["analysis"]["keyword_ledger"]],
            **{k: case["analysis"][k] for k in ("category_a", "category_b", "category_c")},
        )
        assert list(requirement_counts(analysis)) == [
            case["total"], case["covered"], case["open"]
        ], case["name"]


@pytest.mark.parametrize(
    "stored,profile,files,started,waits,comparing,step",
    [
        (None, False, False, False, False, False, "files"),
        (None, True, False, False, False, False, None),       # a profile from before
        (None, True, True, False, False, False, None),        # …that gets another file
        ("job", False, True, False, False, False, "job"),
        ("job", True, True, False, False, False, "job"),      # read meanwhile
        ("job", True, False, False, False, False, "job"),     # back days later
        ("job", False, False, False, False, False, "files"),  # every file left out
        ("job", True, True, True, True, False, None),         # an agent started one
        ("job", False, False, True, True, False, "files"),
        ("job_without_cv", False, False, False, False, False, "job_without_cv"),
        ("job_without_cv", False, False, True, True, False, "job_without_cv"),
        ("job_without_cv", False, False, True, False, False, None),  # they answer them
        ("job_without_cv", True, False, True, True, False, None),
        ("reading", True, True, True, True, True, "reading"),
        ("reading", True, True, True, False, False, None),    # the result is there
        ("reading", False, True, True, True, False, "reading"),  # a file failed
        ("reading", False, False, True, True, False, "files"),
        ("reading", False, False, True, False, False, None),  # turned to the questions
        ("reading", False, False, False, False, False, "files"),  # application deleted
        ("reading", False, True, False, False, False, None),
        ("done", False, True, False, False, False, None),     # only the profile
        ("done", False, False, False, False, False, "files"),  # erased, or nothing read
        ("done", True, False, True, True, False, None),
        ("done", False, False, True, True, False, "files"),   # the questions did not start
        ("done", False, False, True, False, False, None),     # the interview builds it
        (None, False, False, True, True, False, "files"),     # started by an agent
        (None, False, True, True, True, False, None),
    ],
)
async def test_the_step(stored, profile, files, started, waits, comparing, step):
    assert guided_start.derive_step(
        stored, has_profile=profile, has_files=files, has_started_application=started,
        posting_waits=waits, comparison_open=comparing,
    ) == step


# --- every REST door that starts an application -----------------------------


@pytest_asyncio.fixture
async def rest(S, monkeypatch):
    from applire.auth.deps import admit_model_work, require_user
    from applire.ownership import set_owner
    from applire.routers import application, flow, job, profile

    uid = await _person(S)
    app = FastAPI()
    for r in (application, flow, job, profile):
        app.include_router(r.router)

    async def user():
        set_owner(uid)
        return SimpleNamespace(id=uid)

    async def db():
        async with S() as session:
            yield session

    app.dependency_overrides[require_user] = user
    app.dependency_overrides[admit_model_work] = lambda: None
    app.dependency_overrides[get_db] = db
    kicked: list[uuid.UUID] = []

    async def due(user_id, **k):
        kicked.append(user_id)

    for mod in ("applire.services.comparisons", "applire.routers.job", "applire.routers.profile"):
        monkeypatch.setattr(f"{mod}.run_due_comparisons", due)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        yield SimpleNamespace(client=client, uid=uid, kicked=kicked)


async def _untracked_posting(S, uid):
    """A posting the person analysed (their application row), no workflow yet."""
    jid = await _posting(S, uid)
    async with S() as db:
        with owner_context(uid):
            app = (await db.execute(select(Application))).scalar_one()
            app.flow_session_id = None
            await db.delete((await db.execute(select(FlowSession))).scalar_one())
            await db.commit()
            return jid, app.id


async def _assert_wanted(S, rest, jid):
    [row] = await _rows(S, rest.uid, GapAnalysisJob)
    assert (row.job_analysis_id, row.status, row.automatic) == (jid, "pending", True)
    assert rest.kicked == [rest.uid]


async def test_door_create_application(S, rest):
    jid, _ = await _untracked_posting(S, rest.uid)
    r = await rest.client.post(
        "/api/applications", json={"job_analysis_id": str(jid), "start_workflow": True}
    )
    assert r.status_code == 201, r.text
    await _assert_wanted(S, rest, jid)


async def test_door_create_application_without_workflow_starts_nothing(S, rest):
    jid, _ = await _untracked_posting(S, rest.uid)
    r = await rest.client.post("/api/applications", json={"job_analysis_id": str(jid)})
    assert r.status_code == 201
    assert await _rows(S, rest.uid, GapAnalysisJob) == [] and rest.kicked == []


async def test_door_start_workflow(S, rest):
    jid, app_id = await _untracked_posting(S, rest.uid)
    r = await rest.client.post(f"/api/applications/{app_id}/start")
    assert r.status_code == 200, r.text
    await _assert_wanted(S, rest, jid)


async def test_door_create_flow(S, rest):
    jid, _ = await _untracked_posting(S, rest.uid)
    r = await rest.client.post("/api/flow", json={"job_id": str(jid)})
    assert r.status_code == 201, r.text
    await _assert_wanted(S, rest, jid)


async def test_door_analyze_with_start_workflow(S, rest, monkeypatch):
    from applire.schemas.job import JobAnalysisResponse

    jid, _ = await _untracked_posting(S, rest.uid)

    async def analyze(*a, **k):
        return JobAnalysisResponse(
            id=jid, role_title="x", required_skills=[], nice_to_have_skills=[], keywords=[],
            company_culture_signals=[], language_requirement="", raw_text_hash="h",
        )

    monkeypatch.setattr("applire.routers.job.analyze_jd", analyze)
    monkeypatch.setattr("applire.routers.job.get_provider", lambda: object())
    r = await rest.client.post("/api/job/analyze", json={"text": "posting", "start_workflow": True})
    assert r.status_code == 200, r.text
    [flow] = await _rows(S, rest.uid, FlowSession)
    assert r.json()["flow_session_id"] == str(flow.id)
    await _assert_wanted(S, rest, jid)


async def test_door_gap_jobs_says_that_it_waits(S, rest):
    jid = await _posting(S, rest.uid)
    await _file(S, rest.uid, "processing")
    r = await rest.client.post(f"/api/job/{jid}/gap-jobs")
    assert r.status_code == 202, r.text
    assert (r.json()["status"], r.json()["waits_for_files"]) == ("pending", True)
    [row] = await _rows(S, rest.uid, GapAnalysisJob)
    assert row.automatic is True  # goes when the person turns to the questions


async def test_door_gap_jobs_refuses_what_can_only_fail(S, rest):
    """No profile and nothing being read, also on the empty row the questions begin on."""
    from applire.services.profile.commit import create_profile_record

    jid = await _posting(S, rest.uid)
    for stub in (False, True):
        if stub:
            async with S() as db:
                with owner_context(rest.uid):
                    await create_profile_record(db, rest.uid)
                    await db.commit()
        r = await rest.client.post(f"/api/job/{jid}/gap-jobs")
        assert (r.status_code, r.json()["detail"]["error_code"]) == (409, "profile_required")
    assert await _rows(S, rest.uid, GapAnalysisJob) == []


async def test_the_guided_start_over_rest(S, rest, monkeypatch):
    """Files, posting, reading: the step is the same on every visit, and the
    turn-offs end it."""
    async def no_run(*a, **k):
        return None

    monkeypatch.setattr("applire.routers.profile.run_import_job_background", no_run)

    async def step():
        return (await rest.client.get("/api/profile/import-status")).json()["guided_step"]

    assert await step() == "files"
    r = await rest.client.post("/api/profile/guided-start", json={"choice": "without_cv"})
    assert r.json()["guided_step"] == await step() == "job_without_cv"
    r = await rest.client.post("/api/profile/guided-start", json={"choice": "with_cv"})
    assert r.json()["guided_step"] == "files"
    r = await rest.client.post(
        "/api/profile/import-jobs", files={"file": ("cv.pdf", b"x", "application/pdf")}
    )
    assert r.status_code == 202, r.text
    assert await step() == await step() == "job"
    jid, _ = await _untracked_posting(S, rest.uid)
    await rest.client.post(
        "/api/applications", json={"job_analysis_id": str(jid), "start_workflow": True}
    )
    assert await step() == "reading"
    assert [s.guided_start for s in await _rows(S, rest.uid, UserSettings)] == ["reading"]


async def test_settle_and_answer_refuse_foreign_and_wrong_files(S, rest):
    other = await _person(S, "other")
    foreign = await _file(S, other, "failed")
    mine = await _file(S, rest.uid, "ready", result={"status": "COMPLETE"})
    post = rest.client.post
    assert (await post(f"/api/profile/import-jobs/{foreign}/settle")).status_code == 404
    assert (await post(f"/api/profile/import-jobs/{mine}/settle")).status_code == 409
    r = await post(f"/api/profile/import-jobs/{mine}/answer", json={"action": "discard"})
    assert (r.status_code, r.json()["detail"]["error_code"]) == (409, "no_open_question")
    failed = await _file(S, rest.uid, "failed")
    assert (await post(f"/api/profile/import-jobs/{failed}/settle")).status_code == 204
    assert (await post("/api/profile/import-status/close")).status_code == 204
    assert (await _status(S, rest.uid)).files == []


# --- without a profile -------------------------------------------------------
# Every state of the files against every state of the posting, through the real
# routes: the served words (step of the start, state of the card), and that both ways
# on lead out: the questions, and a CV. (``rest`` stubs the kick, so the runner is
# called by its own name.)

FILES = ["none", "failed", "held", "left_out", "being_read"]
OPEN = {"held", "being_read"}
POSTINGS = ["none", "noted", "started", "files_step", "questions"]

#: (files, posting) -> the step of the start; stored steps as the person's own way sets
#: them. ``None``: the dashboard, whose cards name the way on.
STEP = {
    ("none", "none"): "files",
    ("none", "noted"): "files",
    ("none", "started"): "files",
    ("none", "files_step"): "files",
    ("failed", "none"): "job",
    ("failed", "noted"): "job",
    ("failed", "started"): "reading",
    ("failed", "files_step"): "reading",
}
for _p in POSTINGS[:4]:
    STEP["left_out", _p] = STEP["none", _p]
    STEP["held", _p] = STEP["being_read", _p] = STEP["failed", _p]


def card(files: str, posting: str) -> str | None:
    if files not in OPEN:
        return "no_profile"
    return None if posting == "noted" else "waiting"


@pytest.fixture
def ways(rest, monkeypatch):
    from applire.routers import session

    async def no_run(*a, **k):
        return None

    monkeypatch.setattr("applire.routers.profile.run_import_job_background", no_run)
    app = rest.client._transport.app
    app.include_router(session.router)
    app.dependency_overrides[session._get_provider] = MockLLMProvider
    return rest


async def _state(S, uid, files, posting):
    jid = app_id = None
    if posting == "noted":
        jid, app_id = await _untracked_posting(S, uid)
    elif posting != "none":
        jid = await _posting(S, uid, step={"files_step": "cv_import"}.get(posting, "jd_analysis"))
        app_id = (await _rows(S, uid, Application))[0].id
        await _want(S, uid, jid)
    fid = None
    if files == "held":
        fid, _ = await _held(S, uid)
    elif files != "none":
        fid = await _file(S, uid, {"being_read": "processing"}.get(files, "failed"))
    if fid is not None:
        started = posting not in ("none", "noted")
        async with S() as db:
            with owner_context(uid):
                await guided_start._store(db, uid, "reading" if started else "job")
    return jid, app_id, fid


async def _served(client):
    status = (await client.get("/api/profile/import-status")).json()
    items = (await client.get("/api/applications")).json()["items"]
    return status, items


async def _to_questions(client, waiting):
    """What "Keinen Lebenslauf zur Hand?" does with a posting that waits."""
    flow = waiting["flow_id"]
    if flow is None:
        r = await client.post(f"/api/applications/{waiting['application_id']}/start")
        assert r.status_code == 200, r.text
        flow = r.json()["flow_session_id"]
    r = await client.post("/api/session", json={"job_id": waiting["job_id"], "mode": "guided"})
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/api/flow/{flow}/advance",
        json={"step": "interview", "artifact_id": r.json()["session_id"]},
    )
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("posting", POSTINGS)
@pytest.mark.parametrize("files", FILES)
async def test_every_state_names_a_way_that_leads_out(S, model, ways, files, posting):
    client, uid = ways.client, ways.uid
    jid, app_id, fid = await _state(S, uid, files, posting)
    if files == "left_out":
        assert (await client.post(f"/api/profile/import-jobs/{fid}/settle")).status_code == 204
    if posting == "questions":
        status, _ = await _served(client)
        await _to_questions(client, status["waiting_postings"][0])

    status, items = await _served(client)
    assert status["guided_step"] == STEP.get((files, posting))
    if posting == "none":
        assert items == [] and status["waiting_postings"] == []
        if files in OPEN:
            return  # the import card asks or reads; the posting screen is open meanwhile
        r = await client.post("/api/profile/guided-start", json={"choice": "without_cv"})
        assert r.json()["guided_step"] == "job_without_cv"
        return

    assert items[0]["comparison"] == card(files, posting)
    assert items[0]["comparison_error"] is None
    assert all(c["state"] == items[0]["comparison"] for c in status["comparisons"])
    if posting == "questions":
        assert items[0]["workflow_status"] == "interviewing" and items[0]["flow_session_id"]
        assert status["waiting_postings"] == []
        return
    assert [w["application_id"] for w in status["waiting_postings"]] == [str(app_id)]

    # Nothing is stored that can only fail, however often it is asked for.
    before = len(await _rows(S, uid, GapAnalysisJob))
    r = await client.post(f"/api/job/{jid}/gap-jobs")
    assert r.status_code == (202 if files in OPEN else 409), r.text
    if files not in OPEN:
        assert len(await _rows(S, uid, GapAnalysisJob)) == before
    await comparisons._run_due(uid, S)
    assert model.calls == []
    assert not [j for j in await _rows(S, uid, GapAnalysisJob) if j.status == "failed"]


@pytest.mark.parametrize("posting", ["noted", "started", "files_step"])
@pytest.mark.parametrize("files", FILES)
async def test_the_questions_lead_out(S, model, ways, files, posting):
    jid, app_id, fid = await _state(S, ways.uid, files, posting)
    if files in OPEN:  # the start offers the questions once no file is open
        if posting == "noted":  # what the card's button does first
            await ways.client.post(f"/api/applications/{app_id}/start")
        await ways.client.post(f"/api/job/{jid}/gap-jobs")
        async with S() as db:
            with owner_context(ways.uid):
                (await db.get(CVImportJob, fid)).status = "failed"
                await db.commit()
    status, _ = await _served(ways.client)
    await _to_questions(ways.client, status["waiting_postings"][0])
    # Their first answer fills the profile; no comparison cuts in.
    await _profile(S, ways.uid)
    await comparisons._run_due(ways.uid, S)
    assert model.calls == []
    [flow] = await _rows(S, ways.uid, FlowSession)
    assert flow.current_step == "interview"


@pytest.mark.parametrize("posting", ["noted", "started", "files_step"])
@pytest.mark.parametrize("files", ["none", "failed", "left_out"])
async def test_a_cv_leads_to_the_comparison(S, model, ways, files, posting):
    client, uid = ways.client, ways.uid
    jid, app_id, fid = await _state(S, uid, files, posting)
    if files == "left_out":
        await client.post(f"/api/profile/import-jobs/{fid}/settle")
    if posting == "noted":
        assert (await client.post(f"/api/applications/{app_id}/start")).status_code == 200
    r = await client.post(
        "/api/profile/import-jobs", files={"file": ("cv.pdf", b"x", "application/pdf")}
    )
    assert r.status_code == 202, r.text
    status, items = await _served(client)
    assert (status["guided_step"], items[0]["comparison"]) == ("reading", "waiting")
    async with S() as db:
        with owner_context(uid):
            for f in (await _rows(S, uid, CVImportJob)):
                if f.status == "pending":
                    (await db.get(CVImportJob, f.id)).status = "ready"
            await db.commit()
    await _profile(S, uid)
    await comparisons._run_due(uid, S)
    assert model.calls == [jid]
    status, items = await _served(client)
    assert (status["guided_step"], items[0]["comparison"]) == (None, "ready")
    assert status["waiting_postings"] == []


async def _upload(client):
    r = await client.post(
        "/api/profile/import-jobs", files={"file": ("cv.pdf", b"x", "application/pdf")}
    )
    assert r.status_code == 202, r.text


async def _uploads_end(S, uid, status="ready"):
    async with S() as db:
        with owner_context(uid):
            for f in (await db.execute(select(CVImportJob))).scalars():
                if f.status == "pending":
                    f.status = status
            await db.commit()


@pytest.mark.parametrize("answered", [False, True])
@pytest.mark.parametrize("end", ["read", "failed", "held_then_left_out"])
async def test_a_file_after_the_profile_questions_have_begun(S, model, ways, answered, end):
    """RP-2: the questions begun and left, then a CV: compared once it is read, the
    open question stays. A file that brings nothing changes nothing."""
    client, uid = ways.client, ways.uid
    jid, _, _ = await _state(S, uid, "none", "started")
    status, _ = await _served(client)
    await _to_questions(client, status["waiting_postings"][0])
    await comparisons._run_due(uid, S)  # the start's own row is dropped here
    if answered:
        await _profile(S, uid)
        assert (await _served(client))[1][0]["comparison"] is None  # start is offered
    before = [(s.id, s.status, s.state) for s in await _rows(S, uid, InterviewSession)]

    if end == "held_then_left_out":
        fid, _ = await _held(S, uid)
        async with S() as db:
            with owner_context(uid):
                await guided_start.on_upload(db, uid)
    else:
        await _upload(client)
    await comparisons._run_due(uid, S)
    status, items = await _served(client)
    assert model.calls == [] and items[0]["comparison"] == "waiting"
    assert [c["state"] for c in status["comparisons"]] == ["waiting"]
    if end == "held_then_left_out":
        r = await client.post(f"/api/profile/import-jobs/{fid}/answer", json={"action": "discard"})
        assert r.status_code < 300, r.text
    await _uploads_end(S, uid, "ready" if end == "read" else "failed")
    if end == "read" and not answered:
        await _profile(S, uid)
    expected = "ready" if end == "read" else None if answered else "no_profile"
    if end != "read":  # said at once, not only when the queue has looked
        status, items = await _served(client)
        assert (status["comparisons"], items[0]["comparison"]) == ([], expected)
    await comparisons._run_due(uid, S)

    status, items = await _served(client)
    assert model.calls == ([jid] if end == "read" else [])
    assert items[0]["comparison"] == expected
    assert items[0]["workflow_status"] == "interviewing"
    [flow] = await _rows(S, uid, FlowSession)
    assert flow.current_step == "interview"
    assert [(s.id, s.status, s.state) for s in await _rows(S, uid, InterviewSession)] == before
    if expected is None:  # what the card's button does
        assert (await client.post(f"/api/job/{jid}/gap-jobs")).status_code == 202
        await comparisons._run_due(uid, S)
        assert model.calls == [jid]


@pytest.mark.parametrize("known_by", ["the flow", "the analysis"])
async def test_an_interview_after_a_comparison_is_not_touched(S, model, ways, known_by):
    uid = ways.uid
    await _profile(S, uid)
    jid = await _posting(S, uid)
    await _want(S, uid, jid)
    await comparisons._run_due(uid, S)
    async with S() as db:
        with owner_context(uid):
            flow = (await db.execute(select(FlowSession))).scalar_one()
            flow.current_step = "interview"
            if known_by == "the flow":  # the row itself may be gone
                (await db.execute(select(GapAnalysis))).scalar_one().deleted_at = NOW
            else:
                flow.gap_analysis_id = None
            await db.commit()
    jobs = len(await _rows(S, uid, GapAnalysisJob))
    await _upload(ways.client)
    await _uploads_end(S, uid)
    await comparisons._run_due(uid, S)
    assert model.calls == [jid]
    assert len(await _rows(S, uid, GapAnalysisJob)) == jobs


async def test_a_card_of_a_second_application_keeps_its_own_way(S, ways):
    """The questions run for one posting; the other one still names its way on."""
    await _posting(S, ways.uid, title="Erste")
    await _posting(S, ways.uid, title="Zweite")
    status, _ = await _served(ways.client)
    first = next(w for w in status["waiting_postings"] if w["role_title"] == "Erste")
    await _to_questions(ways.client, first)
    status, items = await _served(ways.client)
    assert [w["role_title"] for w in status["waiting_postings"]] == ["Zweite"]
    assert {i["role_title"]: i["comparison"] for i in items} == {
        "Erste": "no_profile", "Zweite": "no_profile",
    }

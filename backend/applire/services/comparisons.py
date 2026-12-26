# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server starts the comparison once every file is read (ADR-109).

A ``gap_analysis_jobs`` row is the record of a wanted comparison: ``pending``
means wanted and not started, whatever it waits for. :func:`run_due_comparisons`
runs what is due for one person; it is called when an import ends, a held file
is answered or a job is stored, and by :func:`run_comparison_loop` for whatever
those calls missed (another process, a restart).

The run is a new action, not the tail of the request that happened to trigger
it: it has its own context, its own owner and its own admission (ADR-096).
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from applire.constants import UPLOAD_TTL_DAYS
from applire.db.session import AsyncSessionLocal
from applire.models.application import Application, UserStatus
from applire.models.flow import FlowSession
from applire.models.gap import GapAnalysis
from applire.models.gap_job import GapAnalysisJob, GapJobStatus
from applire.models.import_job import CVImportJob, CVImportStatus
from applire.models.user import User
from applire.ownership import owner_context, unscoped
from applire.services.guided_start import in_profile_questions, waits, wants_comparison

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AsyncSession]

#: How often processes may start one job (a job that ends the process must not
#: keep the instance from coming up).
MAX_ATTEMPTS = 3
LOOP_SECONDS = 15.0
#: Comparisons the loop runs at the same time, all people together.
LOOP_PARALLEL = 4

_LIVE = (GapJobStatus.pending.value, GapJobStatus.processing.value)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def want_comparison(
    db: AsyncSession, *, job_analysis_id: uuid.UUID, user_id: uuid.UUID
) -> GapAnalysisJob | None:
    """Store the automatic comparison of a started application (cl. 1).

    ``None`` when the person already has an analysis of this posting. A live
    job is returned as it is: at most one per person and posting."""
    from applire.services.gap_jobs import create_gap_job

    analysed = await db.scalar(
        select(GapAnalysis.id)
        .where(
            GapAnalysis.user_id == user_id,
            GapAnalysis.job_analysis_id == job_analysis_id,
            GapAnalysis.deleted_at.is_(None),
        )
        .limit(1)
    )
    if analysed is not None:
        return None
    return await create_gap_job(
        db, job_analysis_id=job_analysis_id, user_id=user_id, automatic=True
    )


class ProfileRequired(Exception):
    """No profile, and no file that could become one: there is nothing to compare."""

    code = "profile_required"


async def ask_for_comparison(
    db: AsyncSession, *, job_analysis_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[GapAnalysisJob, bool]:
    """The person asks for it by hand: the job, and whether it waits for files.

    Raises :class:`ProfileRequired` instead of storing a job that can only fail."""
    from applire.services.gap_jobs import create_gap_job
    from applire.services.profile import get_profile_for_user, has_content
    from applire.services.profile.import_jobs import has_open_import_files

    files_open = await has_open_import_files(db, user_id=user_id)
    automatic = False
    if not has_content(await get_profile_for_user(db, user_id)):
        if not files_open:
            raise ProfileRequired
        # While the files are read the person may still turn to the questions. The
        # job of a started application then goes with it, as an automatic one does.
        flow = await _flow_of(db, job_analysis_id, user_id)
        automatic = waits(flow) or in_profile_questions(flow)
    job = await create_gap_job(
        db, job_analysis_id=job_analysis_id, user_id=user_id, automatic=automatic
    )
    return job, files_open


async def _flow_of(
    db: AsyncSession, job_analysis_id: uuid.UUID, user_id: uuid.UUID
) -> FlowSession | None:
    return (
        await db.execute(
            select(FlowSession).where(
                FlowSession.user_id == user_id,
                FlowSession.job_id == job_analysis_id,
                FlowSession.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()


async def start_comparison(
    db: AsyncSession, background_tasks: BackgroundTasks, *, user_id: uuid.UUID, job_id: uuid.UUID
) -> None:
    """The one line of a REST door that starts an application's workflow."""
    from applire.services import guided_start

    await guided_start.on_workflow_started(db, user_id)
    if await want_comparison(db, job_analysis_id=job_id, user_id=user_id) is not None:
        background_tasks.add_task(run_due_comparisons, user_id)


async def run_due_comparisons(
    user_id: uuid.UUID, *, session_factory: SessionFactory = AsyncSessionLocal
) -> None:
    """Run every comparison that is due for this person, oldest first. Never raises."""
    # An empty context: neither the payer decision of the request or import that
    # called this, nor its exemption from the import guard, may reach the run.
    await asyncio.create_task(_run_due(user_id, session_factory), context=contextvars.Context())


async def _run_due(user_id: uuid.UUID, session_factory: SessionFactory) -> None:
    from applire.services.gap_jobs import run_gap_job_background
    from applire.services.profile import import_guard

    try:
        with owner_context(user_id):
            while True:
                async with session_factory() as db:
                    job = await _claim_next(db, user_id)
                    if job is None:
                        return
                    if not await _admitted(db, job, user_id):
                        continue
                with import_guard.erasure_watch(user_id):
                    await run_gap_job_background(
                        job.id, job.job_analysis_id, user_id, session_factory=session_factory
                    )
                async with session_factory() as db:
                    await _advance_flow(db, job.id, user_id)
    except Exception:  # noqa: BLE001 — called from background work, nobody to catch
        logger.exception("run_due_comparisons failed")


async def _claim_next(db: AsyncSession, user_id: uuid.UUID) -> GapAnalysisJob | None:
    """The oldest due job, moved to ``processing`` by this call alone (cl. 2, 3)."""
    from applire.services.profile import get_profile_for_user, has_content
    from applire.services.profile.import_jobs import has_open_import_files

    jobs = list(
        (
            await db.execute(
                select(GapAnalysisJob)
                .where(
                    GapAnalysisJob.user_id == user_id,
                    GapAnalysisJob.status == GapJobStatus.pending.value,
                    GapAnalysisJob.deleted_at.is_(None),
                )
                .order_by(GapAnalysisJob.created_at.asc())
            )
        ).scalars()
    )
    if not jobs or await has_open_import_files(db, user_id=user_id):
        return None
    has_profile = has_content(await get_profile_for_user(db, user_id))
    for job in jobs:
        if job.automatic:
            if not await _still_wanted(db, job, user_id):
                job.status = GapJobStatus.expired.value
                job.deleted_at = _now()
                await db.commit()
                continue
        if not has_profile:
            continue
        claimed = await db.execute(
            update(GapAnalysisJob)
            .where(
                GapAnalysisJob.id == job.id,
                GapAnalysisJob.user_id == user_id,
                GapAnalysisJob.status == GapJobStatus.pending.value,
                GapAnalysisJob.deleted_at.is_(None),
            )
            .values(
                status=GapJobStatus.processing.value,
                attempts=GapAnalysisJob.attempts + 1,
            )
            .execution_options(synchronize_session=False)
        )
        await db.commit()
        if claimed.rowcount == 1:
            return job
    return None


async def _still_wanted(db: AsyncSession, job: GapAnalysisJob, user_id: uuid.UUID) -> bool:
    from applire.services.profile.import_jobs import current_batch

    flow = await _flow_of(db, job.job_analysis_id, user_id)
    if not wants_comparison(flow, [st for _, st in await current_batch(db, user_id=user_id)]):
        return False
    if flow.application_id is None:
        return True
    app = (
        await db.execute(
            select(Application).where(
                Application.id == flow.application_id, Application.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    return (
        app is not None
        and app.deleted_at is None
        and app.user_status != UserStatus.cancelled.value
    )


async def _admitted(db: AsyncSession, job: GapAnalysisJob, user_id: uuid.UUID) -> bool:
    """The comparison's own door (cl. 6): account, consent, key, limits."""
    from applire.services.allowance import AdmissionRefused, admit

    code: str | None = None
    user = await db.get(User, user_id)
    if user is None or user.deleted_at is not None or user.disabled_at is not None:
        code = "account_unavailable"
    else:
        try:
            await admit(db, user, "model_work")
        except AdmissionRefused as exc:
            code = exc.code
    if code is None:
        return True
    logger.info("comparison %s not admitted (%s)", job.id, code)
    await _fail(db, job.id, user_id, code)
    return False


async def _fail(db: AsyncSession, gap_job_id: uuid.UUID, user_id: uuid.UUID, code: str) -> None:
    await db.execute(
        update(GapAnalysisJob)
        .where(GapAnalysisJob.id == gap_job_id, GapAnalysisJob.user_id == user_id)
        .values(status=GapJobStatus.failed.value, error_code=code, finished_at=_now())
        .execution_options(synchronize_session=False)
    )
    await db.commit()


async def _advance_flow(db: AsyncSession, gap_job_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """cl. 7: what the browser did when it saw the finished analysis."""
    from applire.schemas.flow import AdvanceFlowRequest
    from applire.services import guided_start
    from applire.services.flow.orchestrator import (
        ArtifactNotFoundError,
        InvalidTransitionError,
        advance_flow,
    )

    job = await db.get(GapAnalysisJob, gap_job_id)
    if job is None or job.user_id != user_id or job.result_gap_analysis_id is None:
        return
    flow = await _flow_of(db, job.job_analysis_id, user_id)
    if waits(flow):
        try:
            await advance_flow(
                flow.id,
                AdvanceFlowRequest(step="gap_analysis", artifact_id=job.result_gap_analysis_id),
                db,
                user_id=user_id,
            )
        except (InvalidTransitionError, ArtifactNotFoundError) as exc:
            # The person moved on, or removed the analysis, in the same moment.
            logger.info("comparison %s: flow not advanced (%s)", gap_job_id, exc)
            await db.rollback()
    await guided_start.on_comparison_ready(db, user_id)


async def recover_at_start(*, session_factory: SessionFactory = AsyncSessionLocal) -> None:
    """cl. 5: nothing survives the process that ran it. Called once, before serving."""
    now = _now()
    async with session_factory() as db:
        with unscoped("comparison-queue"):
            imports = (
                await db.execute(
                    select(CVImportJob).where(
                        CVImportJob.status.in_(
                            (CVImportStatus.pending.value, CVImportStatus.processing.value)
                        ),
                        CVImportJob.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
            for job in imports:
                if job.result is not None:  # a held file being taken over: ask again
                    job.status = CVImportStatus.ready.value
                    job.error_code = "interrupted"
                else:
                    job.status = CVImportStatus.failed.value
                    job.error_code = "interrupted"
                    job.expires_at = now + timedelta(days=UPLOAD_TTL_DAYS)
            running = (
                await db.execute(
                    select(GapAnalysisJob).where(
                        GapAnalysisJob.status == GapJobStatus.processing.value,
                        GapAnalysisJob.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
            for gap_job in running:
                if gap_job.attempts >= MAX_ATTEMPTS:
                    gap_job.status = GapJobStatus.failed.value
                    gap_job.error_code = "gap_failed"
                    gap_job.finished_at = now
                else:
                    gap_job.status = GapJobStatus.pending.value
            await db.commit()
    if imports or running:
        logger.warning(
            "restart: %d import(s) had not finished, %d comparison(s) start again",
            len(imports), len(running),
        )


async def people_with_pending(session_factory: SessionFactory) -> list[uuid.UUID]:
    async with session_factory() as db:
        with unscoped("comparison-queue"):
            rows = await db.execute(
                select(GapAnalysisJob.user_id)
                .where(
                    GapAnalysisJob.status == GapJobStatus.pending.value,
                    GapAnalysisJob.deleted_at.is_(None),
                )
                .distinct()
            )
            return list(rows.scalars())


async def run_comparison_loop(
    stop: asyncio.Event,
    *,
    interval: float = LOOP_SECONDS,
    session_factory: SessionFactory = AsyncSessionLocal,
) -> None:
    """cl. 4: every ``interval`` seconds, whatever is pending. One per web process."""
    running: dict[uuid.UUID, asyncio.Task] = {}
    slots = asyncio.Semaphore(LOOP_PARALLEL)

    async def _one(user_id: uuid.UUID) -> None:
        async with slots:
            await run_due_comparisons(user_id, session_factory=session_factory)

    try:
        while not stop.is_set():
            for uid in [u for u, t in running.items() if t.done()]:
                del running[uid]
            try:
                for uid in await people_with_pending(session_factory):
                    if uid not in running:
                        running[uid] = asyncio.create_task(_one(uid))
            except Exception as exc:  # noqa: BLE001 — the next round tries again
                logger.warning("comparison loop: %s", type(exc).__name__)
            try:
                await asyncio.wait_for(stop.wait(), interval)
            except asyncio.TimeoutError:
                pass
    finally:
        for task in running.values():
            task.cancel()
        await asyncio.gather(*running.values(), return_exceptions=True)

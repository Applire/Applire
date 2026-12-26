# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one composer of the import status (ADR-109 cl. 8). Reads only."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from applire.models.application import Application, UserStatus
from applire.models.flow import FlowSession
from applire.models.gap import GapAnalysis
from applire.models.gap_job import GapAnalysisJob, GapJobStatus
from applire.models.import_job import CVImportJob
from applire.models.job import JobAnalysis
from applire.models.profile import MasterProfile
from applire.schemas.gap import GapAnalysisResponse
from applire.schemas.import_status import (
    ComparisonStatus,
    ImportFileStatus,
    ImportStatusResponse,
    WaitingPosting,
)
from applire.services import guided_start
from applire.services.posting_labels import effective_posting_labels
from applire.services.profile.import_jobs import OPEN_FILE_STATES, current_batch, staged_id_of
from applire.services.profile.owner import resolve_owner

_COMPARISON_STATE = {
    GapJobStatus.pending.value: "waiting",
    GapJobStatus.processing.value: "running",
    GapJobStatus.ready.value: "ready",
    GapJobStatus.failed.value: "failed",
}


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def requirement_counts(analysis: GapAnalysisResponse) -> tuple[int, int, int]:
    """(total, covered, open) as the gap view counts them.

    The same rule as ``frontend/lib/match-utils.ts::requirementCounts``; both are
    held to ``tests/fixtures/requirement_counts.json``. ``covered`` is shown plus
    likely shown; what the person said they do not have is in neither number."""
    fit = [e for e in analysis.keyword_ledger if (e.fit_weight or 0) > 0]
    if fit:
        still_open = sum(1 for e in fit if e.status == "gap" and not e.floored_by_denial)
        covered = sum(1 for e in fit if e.status in ("direct", "partial"))
        return len(fit), covered, still_open
    a, b, c = len(analysis.category_a), len(analysis.category_b), len(analysis.category_c)
    return a + b + c, a + b, c


async def get_import_status(
    db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> ImportStatusResponse:
    from applire.services.profile import get_profile_for_user, has_content

    owner = resolve_owner(user_id)
    batch = await current_batch(db, user_id=owner)
    profile = await get_profile_for_user(db, owner)
    files = [_file(job, state) for job, state in batch]
    comparisons = await _comparisons(db, owner, batch)
    has_profile = has_content(profile)
    if not has_profile and not any(state in OPEN_FILE_STATES for _, state in batch):
        for c in comparisons:
            if c.state == "waiting":
                c.state = "no_profile"
    applications = await guided_start.open_applications(db, owner)
    conflicts = _open_conflicts([job for job, _ in batch], profile)
    return ImportStatusResponse(
        files=files,
        read=sum(1 for f in files if f.state == "read"),
        total=len(files),
        active=any(f.state in ("waiting", "reading") for f in files),
        needs_answer=any(f.state in ("question", "failed") for f in files),
        comparisons=comparisons,
        conflicts=len(conflicts),
        conflicts_on_end_date=any(c.get("field") == "end_date" for c in conflicts),
        undated_positions=sum(
            int((job.result or {}).get("undated_positions") or 0)
            for job, state in batch
            if state == "read"
        ),
        waiting_postings=[]
        if has_profile
        else [
            WaitingPosting(
                application_id=app.id,
                job_id=posting.id,
                flow_id=flow.id if flow is not None else None,
                role_title=effective_posting_labels(posting, app)[0],
            )
            for app, posting, flow in applications
            if flow is None or guided_start.waits(flow)
        ],
        guided_step=guided_start.derive_step(
            await guided_start.stored_step(db, owner),
            has_profile=has_profile,
            has_files=bool(files),
            has_started_application=any(a.flow_session_id for a, _, _ in applications),
            posting_waits=any(guided_start.waits(flow) for _, _, flow in applications),
            comparison_open=any(c.state in ("waiting", "running") for c in comparisons),
        ),
    )


def _file(job: CVImportJob, state: str) -> ImportFileStatus:
    held = (job.result or {}) if state == "question" else {}
    return ImportFileStatus(
        import_id=job.id,
        filename=job.filename,
        state=state,
        error_code=job.error_code if state in ("question", "failed") else None,
        retried=bool(job.retried) if state in ("question", "failed") else False,
        gate=held.get("gate"),
        account_name=held.get("account_name"),
        cv_name=held.get("cv_name"),
        staged_id=staged_id_of(job) if held else None,
        created_at=job.created_at,
    )


def _open_conflicts(jobs: list[CVImportJob], profile: MasterProfile | None) -> list[dict]:
    """The contradictions these files raised that nobody has settled yet."""
    if profile is None:
        return []
    raised = {
        c.get("conflict_id")
        for job in jobs
        for c in (job.result or {}).get("conflicts") or []
        if isinstance(c, dict)
    }
    return [
        c
        for c in ((profile.profile_json or {}).get("metadata") or {}).get("pending_conflicts") or []
        if isinstance(c, dict) and c.get("conflict_id") in raised and not c.get("resolved")
    ]


async def _comparisons(
    db: AsyncSession, owner: uuid.UUID, batch: list[tuple[CVImportJob, str]]
) -> list[ComparisonStatus]:
    """Live comparisons, and those that ended since the first file of the batch."""
    since = min((_aware(j.created_at) for j, _ in batch), default=None)
    rows = (
        await db.execute(
            select(GapAnalysisJob, JobAnalysis, Application, FlowSession)
            .join(JobAnalysis, JobAnalysis.id == GapAnalysisJob.job_analysis_id)
            .outerjoin(
                Application,
                (Application.job_analysis_id == GapAnalysisJob.job_analysis_id)
                & (Application.user_id == owner),
            )
            .outerjoin(
                FlowSession,
                (FlowSession.job_id == GapAnalysisJob.job_analysis_id)
                & (FlowSession.user_id == owner)
                & (FlowSession.deleted_at.is_(None)),
            )
            .where(
                GapAnalysisJob.user_id == owner,
                GapAnalysisJob.deleted_at.is_(None),
                GapAnalysisJob.status.in_(tuple(_COMPARISON_STATE)),
            )
            .order_by(GapAnalysisJob.created_at.desc())
        )
    ).all()
    out: dict[uuid.UUID, ComparisonStatus] = {}
    for gap_job, posting, app, flow in rows:
        if gap_job.job_analysis_id in out:
            continue  # an older run of the same posting
        if app is not None and (
            app.deleted_at is not None or app.user_status == UserStatus.cancelled.value
        ):
            continue
        state = _COMPARISON_STATE[gap_job.status]
        if (
            state == "waiting"
            and gap_job.automatic
            and flow
            and not guided_start.wants_comparison(flow, [st for _, st in batch])
        ):
            continue  # nobody needs it any more: the queue drops it
        if state in ("ready", "failed"):
            ended = gap_job.finished_at
            if since is None or ended is None or _aware(ended) < since:
                continue
        role, company = effective_posting_labels(posting, app)
        item = ComparisonStatus(
            job_id=gap_job.job_analysis_id,
            flow_id=flow.id if flow is not None else None,
            role_title=role,
            company_name=company,
            state=state,
            error_code=gap_job.error_code if state == "failed" else None,
        )
        if state == "ready":
            # The newest analysis, as the gap view reads it: an answer given since
            # moves the numbers here too.
            analysis = await db.scalar(
                select(GapAnalysis)
                .where(
                    GapAnalysis.user_id == owner,
                    GapAnalysis.job_analysis_id == gap_job.job_analysis_id,
                    GapAnalysis.deleted_at.is_(None),
                )
                .order_by(GapAnalysis.created_at.desc())
                .limit(1)
            )
            if analysis is None:
                continue
            item.requirements_total, item.requirements_covered, item.requirements_open = (
                requirement_counts(GapAnalysisResponse.model_validate(analysis))
            )
        out[gap_job.job_analysis_id] = item
    return list(reversed(out.values()))

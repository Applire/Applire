# Copyright (C) 2024-2026 Tobias Rosenbaum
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

"""Application service — Iteration 17

Manages the Application entity lifecycle:
  create     — add job to pipeline, optional immediate workflow start
  list       — user's full pipeline, filterable by status
  get        — single application detail
  patch      — update user-managed fields (rejects workflow_status writes)
  delete     — soft-delete application + attached FlowSession
  start      — create FlowSession for a tracking application (deferred activation)
  sync_status — called by Flow Orchestrator after each advance_flow() to keep
                workflow_status consistent (write-time sync, not read-time)
"""

import uuid
from collections.abc import Collection
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

from sqlalchemy import case, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from applire.constants import CANCELLED_APPLICATION_TTL_DAYS as _CANCELLED_TTL_DAYS
from applire.models.application import (
    Application,
    STEP_TO_WORKFLOW_STATUS,
    UserStatus,
    WorkflowStatus,
    _APPLICATION_TTL_DAYS,
)
from applire.models.cover_letter import GeneratedCoverLetter
from applire.models.cv import GeneratedCV
from applire.models.flow import FlowSession
from applire.models.gap_job import GapAnalysisJob, GapJobStatus
from applire.models.job import JobAnalysis
from applire.models.profile import MasterProfile
from applire.models.session import InterviewSession
from applire.schemas.application import (
    ApplicationListResponse,
    ApplicationResponse,
    CreateApplicationRequest,
    DuplicateOfHint,
    PatchApplicationRequest,
    StaleCVGained,
    StaleCVInfo,
)
from applire.schemas.application_mark_hired import MarkHiredResponse
from applire.schemas.profile import MasterProfileData

# Import flow helpers — these are pure functions with no import of application.py.
# The orchestrator imports sync_workflow_status lazily (inside advance_flow body)
# to avoid a circular import at module level.
from applire.services.current_comparison import current_analyses, set_match_scores
from applire.services.flow.orchestrator import _compute_actions, _resolve_user_type
from applire.services.owner_resolution import resolve_user_id as _resolve_user_id
from applire.services.profile_freshness import CV_FEEDING_SECTIONS
from applire.services.profile_freshness import is_new_limit as _is_new_limit
from applire.services.profile_freshness import limits_moved_since


class ConflictError(Exception):
    """Raised when an operation violates a uniqueness or state constraint."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def get_application_for_job(
    job_analysis_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> Application | None:
    """The live application row for (user, job), or None.

    E054 / ADR-038 amendment 2026-08-23: document-language resolution
    (``resolve_document_language``) needs the application's
    ``language_override``; generation entry points and NULL-pin read paths
    load it through this one helper.
    """
    result = await db.execute(
        select(Application).where(
            Application.user_id == user_id,
            Application.job_analysis_id == job_analysis_id,
            Application.deleted_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


async def create_application(
    user_id: uuid.UUID,
    request: CreateApplicationRequest,
    db: AsyncSession,
) -> ApplicationResponse:
    """Add a job to the user's pipeline (idempotent get-or-create).

    Denormalizes company_name / role_title from JobAnalysis if not supplied.
    If start_workflow=True, creates a FlowSession atomically in the same
    transaction (same code path as POST /api/applications/{id}/start).

    One Application per (user_id, job_analysis_id) is enforced at the DB level
    (uq_application_user_job, which deliberately ignores deleted_at). Rather than
    leak that constraint as a hard 409, a repeat submission for the same
    (user, job) reuses the existing Application — reactivating it if it was
    soft-deleted. This makes the natural retry after a failed build resume
    cleanly instead of dead-ending the user.
    """
    # ADR-092 cl. 5c (S-17, RD-2): the shared posting is reachable only through
    # the caller's own link, which analyze creates — a posting id the caller never
    # analysed answers like a missing one (S-10), so an id learnt elsewhere cannot
    # attach someone else's pasted posting to this pipeline.
    from applire.ownership import OwnedNotFound
    from applire.services.job import get_job_for_user

    try:
        job = await get_job_for_user(db, request.job_analysis_id, user_id)
    except OwnedNotFound:
        raise LookupError(f"JobAnalysis {request.job_analysis_id} not found") from None

    # Idempotent reuse: an Application for this (user, job) may already exist —
    # including a soft-deleted one, which still occupies the unique slot.
    existing_result = await db.execute(
        select(Application).where(
            Application.user_id == user_id,
            Application.job_analysis_id == request.job_analysis_id,
        )
    )
    app = existing_result.scalar_one_or_none()

    if app is not None:
        if app.deleted_at is not None:
            app.deleted_at = None  # reactivate a previously removed application
        if app.user_status == UserStatus.cancelled.value:
            # Re-adding the job is an explicit re-engagement (duplicate-JD
            # "continue" path) — restore, or the application would silently
            # vanish when the cancelled grace window ends (US222).
            app.user_status = UserStatus.tracking.value
        # Strawberry RD-2: analyze already created this row (the caller's link to
        # the shared posting), so "create" is now the NORMAL path onto an existing
        # row — the values the caller sends here (the pasted posting's source URL,
        # a corrected title) must land, not be dropped as on a mere retry.
        for field in ("company_name", "role_title", "notes", "deadline", "source_url"):
            value = getattr(request, field)
            if value is not None and (not isinstance(value, str) or value.strip()):
                setattr(app, field, value)
        _touch(app)
    else:
        app = Application(
            user_id=user_id,
            job_analysis_id=request.job_analysis_id,
            company_name=request.company_name or job.company_name,
            role_title=request.role_title or job.role_title,
            notes=request.notes,
            deadline=request.deadline,
            # MD-31: the caller's own URL or none — never the shared posting's
            # (the first analyser's URL, which may carry their tracking token).
            source_url=request.source_url,
        )
        db.add(app)
        await db.flush()  # get app.id before potential workflow creation

    # _start_workflow is itself idempotent: it reuses the existing FlowSession
    # for this (user, job) if one is already present.
    if request.start_workflow:
        await _start_workflow(app, user_id, db)

    await db.commit()
    await db.refresh(app)
    # A-6 (Hazelnut b3 fix round): the create door answers with the SERVED view
    # (derived `workflow_status`, `cover_letter_ready`, `workflow_running`,
    # `flow_current_step`) — the same one read as `list_applications` /
    # `get_application` serve, never the stored column (E12-788:L21).
    return await get_application(app.id, user_id, db)


async def list_applications(
    user_id: uuid.UUID,
    db: AsyncSession,
    workflow_status: WorkflowStatus | None = None,
    user_status: UserStatus | None = None,
    q: str | None = None,
) -> ApplicationListResponse:
    stmt = (
        select(Application)
        .where(
            Application.user_id == user_id,
            Application.deleted_at.is_(None),
        )
        .order_by(Application.updated_at.desc())
    )
    # E12-788:L21: the workflow_status filter applies to the SERVED value
    # (derived below), so it runs after the enrichment, not in SQL.
    if user_status is not None:
        stmt = stmt.where(Application.user_status == user_status.value)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            (Application.role_title.ilike(like))
            | (Application.company_name.ilike(like))
            | (Application.notes.ilike(like))
        )

    result = await db.execute(stmt)
    apps = result.scalars().all()

    # Batch-load FlowSessions to avoid N+1 — Application has no ORM relationship,
    # only the FK column flow_session_id.
    flow_ids = [app.flow_session_id for app in apps if app.flow_session_id is not None]
    if flow_ids:
        flow_result = await db.execute(
            select(FlowSession).where(
                FlowSession.id.in_(flow_ids), FlowSession.user_id == user_id
            )
        )
        flow_map: dict[uuid.UUID, FlowSession] = {
            f.id: f for f in flow_result.scalars().all()
        }
    else:
        flow_map = {}

    items = []
    for app in apps:
        data = ApplicationResponse.model_validate(app)
        if app.flow_session_id is not None:
            flow = flow_map.get(app.flow_session_id)
            if flow is not None:
                data.flow_current_step = flow.current_step
        items.append(data)
    await _enrich(items, db, user_id)
    if workflow_status is not None:
        items = [i for i in items if i.workflow_status == workflow_status]
    return ApplicationListResponse(items=items, total=len(items))


async def get_application(
    application_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession
) -> ApplicationResponse:
    app = await _get_or_404(application_id, user_id, db)
    data = ApplicationResponse.model_validate(app)
    if app.flow_session_id is not None:
        flow = await db.get(FlowSession, app.flow_session_id)
        if flow is not None and flow.user_id == user_id:
            data.flow_current_step = flow.current_step
    await _enrich([data], db, user_id)
    return data


async def patch_application(
    application_id: uuid.UUID,
    user_id: uuid.UUID,
    request: PatchApplicationRequest,
    db: AsyncSession,
) -> ApplicationResponse:
    app = await _get_or_404(application_id, user_id, db)

    provided = request.model_dump(exclude_unset=True)

    # Never clearable: an explicit null is ignored, a value is applied.
    if request.user_status is not None:
        app.user_status = request.user_status.value
    if request.company_name is not None:
        app.company_name = request.company_name
    if request.role_title is not None:
        app.role_title = request.role_title

    # Clearable dossier fields: an explicit null in the body clears the value
    # (the UI's "remove deadline/note/source" action — E039/US217).
    # language_override (E054, ADR-038 amendment clause 5) is deliberately in
    # THIS class: explicit null = back to automatic detection.
    for field in ("notes", "applied_at", "deadline", "source_url", "language_override"):
        if field in provided:
            setattr(app, field, provided[field])

    # Agent collector #676: the first transition to `applied` records WHEN — on
    # every door. The stamp used to live only in the browser
    # (`patchApplicationStatus(..., {stampAppliedAt})`), so
    # `update_application(user_status="applied")` left `applied_at` null
    # (ADR-058 clause 2 / ADR-066: a business rule lives in the service, not in
    # one door). Same rule as `mark_application_hired`: stamp only when null, and
    # an `applied_at` the caller sent (a date or an explicit null) wins.
    if (
        request.user_status == UserStatus.applied
        and "applied_at" not in provided
        and app.applied_at is None
    ):
        app.applied_at = datetime.now(timezone.utc)

    # Submitted pins (E039/US219): value = pin, explicit null = unpin. A pin must
    # reference a live artifact generated for THIS application's job — otherwise
    # the "sent version" recall (Branch G) would show a document from another
    # application, and the retention exemption (ADR-005) would protect the wrong row.
    if "submitted_cv_id" in provided:
        if provided["submitted_cv_id"] is not None:
            await _validate_pin(
                GeneratedCV, provided["submitted_cv_id"], "submitted_cv_id", app, db
            )
        app.submitted_cv_id = provided["submitted_cv_id"]
    if "submitted_cover_letter_id" in provided:
        if provided["submitted_cover_letter_id"] is not None:
            await _validate_pin(
                GeneratedCoverLetter,
                provided["submitted_cover_letter_id"],
                "submitted_cover_letter_id",
                app,
                db,
            )
        app.submitted_cover_letter_id = provided["submitted_cover_letter_id"]

    # Stale-CV nudge dismissal (E039/US221): stamp-only — the indicator re-arms
    # by itself when a NEWER enrichment lands, so there is no un-dismiss.
    if request.dismiss_stale_cv:
        app.stale_cv_dismissed_at = datetime.now(timezone.utc)

    _touch(app)
    await db.commit()
    await db.refresh(app)
    data = ApplicationResponse.model_validate(app)
    await _enrich([data], db, user_id)
    return data


async def delete_application(
    application_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession
) -> None:
    """Soft-delete the application and its attached FlowSession (if any)."""
    app = await _get_or_404(application_id, user_id, db)
    now = datetime.now(timezone.utc)
    app.deleted_at = now

    if app.flow_session_id is not None:
        flow = await db.get(FlowSession, app.flow_session_id)
        if flow is not None and flow.user_id == user_id:
            flow.deleted_at = now

    await db.commit()


async def start_application_workflow(
    application_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> ApplicationResponse:
    """Create a FlowSession for a tracking application (deferred activation path).

    Returns HTTP 409 semantics via ConflictError if workflow already started.
    """
    app = await _get_or_404(application_id, user_id, db)

    if app.user_status == UserStatus.cancelled.value:
        # User-facing message — no internal identifiers (router surfaces str(exc)
        # verbatim as the API `detail`).
        raise ConflictError(
            "This application was cancelled. Restore it before starting the workflow."
        )

    if app.flow_session_id is not None:
        raise ConflictError(
            "This application's workflow has already been started."
        )

    await _start_workflow(app, user_id, db)
    _touch(app)
    await db.commit()
    await db.refresh(app)
    return await get_application(app.id, user_id, db)  # A-6: the served view


async def sync_workflow_status(
    application_id: uuid.UUID,
    new_step: str,
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> None:
    """Called by advance_flow() after a successful step transition.

    Maps the FlowSession step to a WorkflowStatus and updates the Application.
    The caller (orchestrator) is responsible for the db.commit(). Keyed on the
    owner too (ADR-092 cl. 6; ``None`` → the user owner context, ruling 3d-1).
    """
    uid = _resolve_user_id(user_id, "application.sync_workflow_status")
    new_ws = STEP_TO_WORKFLOW_STATUS.get(new_step, WorkflowStatus.analyzing)
    now = datetime.now(timezone.utc)
    await db.execute(
        update(Application)
        .where(
            Application.id == application_id,
            Application.user_id == uid,
            Application.deleted_at.is_(None),
        )
        .values(
            workflow_status=new_ws.value,
            updated_at=now,
            # A cancelled application keeps its short clock (US222) — a flow
            # advance must not stretch the announced removal date to two years.
            expires_at=case(
                (
                    Application.user_status == UserStatus.cancelled.value,
                    Application.expires_at,
                ),
                else_=now + timedelta(days=_APPLICATION_TTL_DAYS),
            ),
        )
    )



# --- E12-788:L21 (founder 2026-10-22): the SERVED workflow status --------------
#
# `workflow_status` is stored by `sync_workflow_status` from the flow step — a
# ledger the agent's à-la-carte path never advances (`analyze_gaps` /
# `generate_cv` without `advance_flow`), so a finished CV and letter sat under
# "analyzing" for a whole run (Kaile probe 2026-09-20). The read model now
# derives what the artifacts PROVE and serves the higher of the two. One
# derivation for every reader (REST list/get/patch, MCP list/get —
# ADR-058 door parity); the stored column and its writer are unchanged.
# `flow_current_step` is NOT lifted: it is the flow's resume pointer and the
# frontend routes on it.

_WORKFLOW_RANK: dict[str, int] = {
    WorkflowStatus.none.value: 0,
    WorkflowStatus.analyzing.value: 1,
    WorkflowStatus.interviewing.value: 2,
    WorkflowStatus.cv_generating.value: 3,
    WorkflowStatus.completed.value: 4,
}
_DOC_RUNNING = frozenset({"pending", "generating"})
_GAP_JOB_RUNNING = frozenset({GapJobStatus.pending.value, GapJobStatus.processing.value})


def _served_workflow_status(
    stored: str,
    *,
    has_gap_analysis: bool = False,
    has_interview: bool = False,
    cv_statuses: frozenset[str] | set[str] = frozenset(),
) -> str:
    """The higher of the stored (flow-step) status and the artifact ladder.

    Ladder: a gap analysis → analyzing · an interview session → interviewing ·
    a CV being generated → cv_generating · a READY CV → completed. A failed or
    expired CV proves nothing and does not lift; a letter alone does not lift
    either ("completed" reads "CV ready"). Never lowers the stored value.
    """
    derived = WorkflowStatus.none.value
    if has_gap_analysis:
        derived = WorkflowStatus.analyzing.value
    if has_interview:
        derived = WorkflowStatus.interviewing.value
    if cv_statuses & _DOC_RUNNING:
        derived = WorkflowStatus.cv_generating.value
    if "ready" in cv_statuses:
        derived = WorkflowStatus.completed.value
    if _WORKFLOW_RANK.get(derived, 0) > _WORKFLOW_RANK.get(stored, 0):
        return derived
    return stored


#: While an automatic comparison is still wanted (ADR-109).
_BEFORE_THE_QUESTIONS = (WorkflowStatus.none, WorkflowStatus.analyzing)


async def _enrich(
    items: list[ApplicationResponse], db: AsyncSession, user_id: uuid.UUID
) -> None:
    """Everything an application is served with beyond its own row. The number of
    queries does not depend on the number of applications."""
    from applire.services.profile import get_profile_for_user, has_content  # lazy: import cycle
    from applire.services.profile.import_jobs import has_open_import_files

    if not items:
        return
    # ADR-092 cl. 2: the OWNER's vault (F6 read path), not "the newest live row".
    profile = await get_profile_for_user(db, user_id)
    await _enrich_submitted_cv_meta(items, db, user_id)
    await _enrich_stale_cv(items, db, user_id, profile)
    analyses = await current_analyses(db, {i.job_analysis_id for i in items}, user_id)
    await _enrich_workflow_from_artifacts(items, db, user_id, analyses)
    if not has_content(profile) and not await has_open_import_files(db, user_id=user_id):
        for item in items:
            if item.comparison not in ("running", "ready") and item.workflow_status in (
                *_BEFORE_THE_QUESTIONS, WorkflowStatus.interviewing
            ):
                item.comparison, item.comparison_error = "no_profile", None
    await set_match_scores(items, analyses, profile, db)


async def _no_longer_wanted(
    db: AsyncSession, user_id: uuid.UUID, job_ids: set[uuid.UUID]
) -> set[uuid.UUID]:
    """Of these postings with a pending automatic comparison, those whose application
    has moved on without needing it (the queue's own rule)."""
    if not job_ids:
        return set()
    from applire.services.guided_start import wants_comparison
    from applire.services.profile.import_jobs import current_batch  # lazy: import cycle

    states = [state for _, state in await current_batch(db, user_id=user_id)]
    flows = await db.execute(
        select(FlowSession).where(
            FlowSession.user_id == user_id,
            FlowSession.job_id.in_(job_ids),
            FlowSession.deleted_at.is_(None),
        )
    )
    return {f.job_id for f in flows.scalars() if not wants_comparison(f, states)}


async def _enrich_workflow_from_artifacts(
    items: list[ApplicationResponse], db: AsyncSession, user_id: uuid.UUID, gap_jobs: Collection[uuid.UUID]
) -> None:
    """Fill the served `workflow_status`, `cover_letter_ready` and
    `workflow_running` for a page of applications — four batched, owner-keyed
    queries for the whole page (no N+1), live rows only. ``gap_jobs``: the postings
    that have an analysis."""
    job_ids = {i.job_analysis_id for i in items}
    if not job_ids:
        return

    async def _rows(stmt):
        return (await db.execute(stmt)).all()

    gap_job_status: dict[uuid.UUID, str] = {}
    gap_job_error: dict[uuid.UUID, str | None] = {}
    automatic: set[uuid.UUID] = set()
    for job_id, st, error_code, by_server in await _rows(
        select(
            GapAnalysisJob.job_analysis_id,
            GapAnalysisJob.status,
            GapAnalysisJob.error_code,
            GapAnalysisJob.automatic,
        )
        .where(
            GapAnalysisJob.user_id == user_id,
            GapAnalysisJob.job_analysis_id.in_(job_ids),
            GapAnalysisJob.deleted_at.is_(None),
        )
        .order_by(GapAnalysisJob.created_at.asc())
    ):
        gap_job_status[job_id] = st  # the newest one stands
        gap_job_error[job_id] = error_code
        (automatic.add if by_server else automatic.discard)(job_id)
    gap_running = {j for j, st in gap_job_status.items() if st in _GAP_JOB_RUNNING}
    interview_jobs = {
        r[0]
        for r in await _rows(
            select(InterviewSession.job_analysis_id).where(
                InterviewSession.user_id == user_id,
                InterviewSession.job_analysis_id.in_(job_ids),
                InterviewSession.deleted_at.is_(None),
            )
        )
    }
    cv_status: dict[uuid.UUID, set[str]] = {}
    for job_id, st in await _rows(
        select(GeneratedCV.job_analysis_id, GeneratedCV.status).where(
            GeneratedCV.user_id == user_id,
            GeneratedCV.job_analysis_id.in_(job_ids),
            GeneratedCV.deleted_at.is_(None),
        )
    ):
        cv_status.setdefault(job_id, set()).add(st)
    letter_status: dict[uuid.UUID, set[str]] = {}
    for job_id, st in await _rows(
        select(GeneratedCoverLetter.job_analysis_id, GeneratedCoverLetter.status).where(
            GeneratedCoverLetter.user_id == user_id,
            GeneratedCoverLetter.job_analysis_id.in_(job_ids),
            GeneratedCoverLetter.deleted_at.is_(None),
        )
    ):
        letter_status.setdefault(job_id, set()).add(st)

    dropped = await _no_longer_wanted(
        db, user_id, {j for j in automatic if gap_job_status[j] == GapJobStatus.pending.value}
    )
    for item in items:
        jid = item.job_analysis_id
        cvs = cv_status.get(jid, set())
        letters = letter_status.get(jid, set())
        item.workflow_status = WorkflowStatus(
            _served_workflow_status(
                item.workflow_status.value,
                has_gap_analysis=jid in gap_jobs,
                has_interview=jid in interview_jobs,
                cv_statuses=cvs,
            )
        )
        item.cover_letter_ready = "ready" in letters
        # ADR-109: a live job first, then the analysis, then a failed job.
        gap_status = gap_job_status.get(jid)
        if jid in dropped:
            gap_status = None  # nobody needs it any more: the queue drops it
        if gap_status in _GAP_JOB_RUNNING:
            item.comparison = "running" if gap_status == GapJobStatus.processing.value else "waiting"
        elif jid in gap_jobs:
            item.comparison = "ready"
        elif gap_status == GapJobStatus.failed.value:
            item.comparison = "failed"
            item.comparison_error = gap_job_error[jid]
        item.workflow_running = bool(
            jid in gap_running or (cvs & _DOC_RUNNING) or (letters & _DOC_RUNNING)
        )

async def mark_application_hired(
    application_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> MarkHiredResponse:
    """Idempotent: marks the application as hired and returns the redirect URL."""
    app_row = await _get_or_404(application_id, user_id, db)

    app_row.user_status = UserStatus.hired.value
    if app_row.applied_at is None:
        app_row.applied_at = datetime.now(timezone.utc)
    # Re-arms the standard inactivity clock — relevant when the application was
    # cancelled and running on the short clock (US222).
    _touch(app_row)
    await db.commit()

    return MarkHiredResponse(
        application_id=str(app_row.id),
        user_status=app_row.user_status,
        redirect_url=(
            f"/profile/upload?action=add-role"
            f"&source=application&application_id={app_row.id}"
        ),
    )


async def find_duplicate_application(
    user_id: uuid.UUID,
    *,
    job_analysis_id: uuid.UUID,
    source_url: str | None,
    raw_text: str,
    db: AsyncSession,
) -> DuplicateOfHint | None:
    """Check a freshly analyzed JD against the USER'S pipeline (E039/US220).

    Journey Branch F: senior roles get reposted across boards — recognise the
    job Emma already has instead of letting a phantom application appear.
    Conservative first cut (journey OQ #10 owns any fuzzy threshold later):

      1. "job"        — the analyzed JD resolved to a job_analysis row the user
                        already has an application for (analyze_jd's global
                        URL/text-hash dedup collapses exact reposts upstream)
      2. "source_url" — normalized URL equality against the sibling job's URL
                        or the application's dossier source_url (text-tab capture)
      3. "text"       — whitespace/case-normalized JD-text equality

    Per-user boundary (epic 4.1 🔒): the query starts from `applications`
    (user-scoped) and reaches job_analyses only through the user's own rows —
    the shared/global job_analyses table is never scanned across users.
    """
    result = await db.execute(
        select(Application, JobAnalysis)
        .join(JobAnalysis, Application.job_analysis_id == JobAnalysis.id)
        .where(
            Application.user_id == user_id,
            Application.deleted_at.is_(None),
        )
        .order_by(Application.updated_at.desc())
    )
    rows = result.all()
    if not rows:
        return None

    norm_url = _normalize_source_url(source_url)
    norm_text = _normalize_jd_text(raw_text)

    for app, sibling_job in rows:
        if app.job_analysis_id == job_analysis_id:
            matched_on = "job"
        elif norm_url is not None and norm_url in (
            _normalize_source_url(sibling_job.source_url),
            _normalize_source_url(app.source_url),
        ):
            matched_on = "source_url"
        elif norm_text and norm_text == _normalize_jd_text(sibling_job.raw_text):
            matched_on = "text"
        else:
            continue
        return DuplicateOfHint(
            application_id=app.id,
            job_analysis_id=app.job_analysis_id,
            company_name=app.company_name,
            role_title=app.role_title,
            analyzed_at=app.created_at,
            matched_on=matched_on,
        )
    return None


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

# Query params that identify a click, not a job — stripped before URL comparison.
_TRACKING_PARAMS = {"gclid", "fbclid", "ref", "source", "src", "cid"}


def _normalize_source_url(url: str | None) -> str | None:
    """Conservative URL identity: scheme, www., trailing slash, fragment and
    tracking params are noise; the rest of the query stays (board job ids often
    live there)."""
    if not url or not url.strip():
        return None
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    if not host:
        return url.strip().lower().rstrip("/")
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
        ]
    )
    base = f"{host}{parts.path.rstrip('/')}"
    return f"{base}?{query}" if query else base


def _normalize_jd_text(text: str | None) -> str:
    """Near-exact text identity: case and whitespace runs are repost noise."""
    if not text:
        return ""
    return " ".join(text.lower().split())


async def _validate_pin(
    model: type,
    artifact_id: uuid.UUID,
    field: str,
    app: Application,
    db: AsyncSession,
) -> None:
    """A submitted pin must reference an existing, non-deleted artifact generated
    for the application's job (E039/US219)."""
    artifact = await db.get(model, artifact_id)
    # ADR-092 cl. 6: another user's document is "not an existing document" —
    # the same answer as a missing id (S-10), never a pin across owners.
    if artifact is None or artifact.deleted_at is not None or artifact.user_id != app.user_id:
        raise ValueError(f"{field} does not reference an existing generated document.")
    if artifact.job_analysis_id != app.job_analysis_id:
        raise ValueError(
            f"{field} must reference a document generated for this application's job."
        )


async def _enrich_submitted_cv_meta(
    items: list[ApplicationResponse], db: AsyncSession, user_id: uuid.UUID
) -> None:
    """Fill submitted_cv_created_at for pinned items (E039/US219 read model).

    One batched query for the whole page — the dashboard list must not go N+1.
    The timestamp is the sent badge's "version" identity; ordinals would
    renumber whenever retention purges an older unpinned CV.
    """
    pinned_ids = {i.submitted_cv_id for i in items if i.submitted_cv_id is not None}
    if not pinned_ids:
        return
    result = await db.execute(
        select(GeneratedCV.id, GeneratedCV.created_at).where(
            GeneratedCV.id.in_(pinned_ids), GeneratedCV.user_id == user_id
        )
    )
    created_map = {row.id: row.created_at for row in result}
    for item in items:
        if item.submitted_cv_id is not None:
            item.submitted_cv_created_at = created_map.get(item.submitted_cv_id)


# No re-tailor nudge once the pipeline has ended — there is nothing left to send.
_STALE_CV_TERMINAL_STATUSES = {
    UserStatus.rejected.value,
    UserStatus.hired.value,
    UserStatus.cancelled.value,
}


def _as_utc(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes and legacy trail entries may lack an
    offset — treat both as UTC so comparisons never mix aware and naive."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _parse_trail_timestamp(value) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if isinstance(value, str):
        try:
            return _as_utc(datetime.fromisoformat(value))
        except ValueError:
            return None
    return None


# `CV_FEEDING_SECTIONS` and `_is_new_limit` live in `services/profile_freshness.py`
# (Hazelnut build 7, F-2 (2)): the CV page's "profile updated" strip and this
# nudge read ONE rule (ADR-066). Imported at the top under the old names.


async def _enrich_stale_cv(
    items: list[ApplicationResponse], db: AsyncSession, user_id: uuid.UUID, profile_row: MasterProfile | None
) -> None:
    """Fill the stale_cv read model (E039/US221, journey Branch H).

    An application is stale when its newest READY generated CV predates the
    newest Master-Profile enrichment record — the profile grew after tailoring.
    The `gained` delta aggregates the enrichment changes newer than that CV so
    the nudge can explain WHAT grew. Dismissal (stale_cv_dismissed_at) mutes
    the hint until an even newer enrichment lands. Batched for the dashboard:
    one CV query for the whole page.
    """
    candidates = [
        i for i in items if i.user_status not in _STALE_CV_TERMINAL_STATUSES
    ]
    if not candidates:
        return

    profile_json = profile_row.profile_json if profile_row is not None else None
    if not profile_json:
        return
    trail = (profile_json.get("metadata") or {}).get("enrichment_history") or []
    records: list[tuple[datetime, list[dict], list[dict], str | None, datetime | None]] = []
    for rec in trail:
        ts = _parse_trail_timestamp(rec.get("timestamp"))
        if ts is None:
            continue
        raw = [c for c in (rec.get("changes") or []) if isinstance(c, dict)]
        # N3: only the changes a CV is written from; a record with none of
        # them (a notice period saved from the letter form) is not growth.
        changes = [c for c in raw if c.get("section") in CV_FEEDING_SECTIONS]
        # B3-12: a newly recorded limit arms its own hint.
        limits = [c for c in raw if _is_new_limit(c)]
        if changes or limits:
            # A-5 (MD7-10): the document whose own surface made this write.
            origin = rec.get("document_id")
            # A-8: an undo record puts only CVs newer than the undone merge behind.
            since = (
                _parse_trail_timestamp(rec.get("reverts_since"))
                if rec.get("source") == "undo"
                else None
            )
            records.append((ts, changes, limits, str(origin) if origin is not None else None, since))
    if not records:
        return

    job_ids = {i.job_analysis_id for i in candidates}
    cv_result = await db.execute(
        select(
            GeneratedCV.id,
            GeneratedCV.job_analysis_id,
            GeneratedCV.created_at,
            GeneratedCV.template,
            GeneratedCV.target_pages,
        )
        .where(
            # The posting is shared (S-17): only the CALLER's CVs for it count.
            GeneratedCV.user_id == user_id,
            GeneratedCV.job_analysis_id.in_(job_ids),
            GeneratedCV.status == "ready",
            GeneratedCV.deleted_at.is_(None),
        )
        .order_by(GeneratedCV.created_at.desc())
    )
    latest_by_job: dict[uuid.UUID, tuple] = {}
    for row in cv_result:
        latest_by_job.setdefault(row.job_analysis_id, row)  # first = newest

    for item in candidates:
        latest = latest_by_job.get(item.job_analysis_id)
        if latest is None:
            continue
        cv_created_at = _as_utc(latest.created_at)
        # A-5: a write this CV's own surface made (review card, section assist,
        # section edit → profile) is already in it — never "the profile grew".
        # RULING F-2: a limit taken back since is no news for this CV.
        moved = limits_moved_since(trail, cv_created_at)
        relevant = [
            (r[0], r[1], [c for c in r[2] if moved(c)], r[3], r[4]) for r in records
            if (r[1] or r[0] <= cv_created_at or any(moved(c) for c in r[2]))
            and r[3] != str(latest.id) and not (r[4] is not None and cv_created_at < r[4])
        ]
        if not relevant:
            continue
        enriched_at = max(r[0] for r in relevant)
        if enriched_at <= cv_created_at:
            continue
        dismissed_at = _as_utc(item.stale_cv_dismissed_at)
        if dismissed_at is not None and enriched_at <= dismissed_at:
            continue

        section_counts: dict[str, int] = {}
        new_limits = 0
        for ts, changes, limits, _, _ in relevant:
            if ts <= cv_created_at:
                continue
            new_limits += len(limits)
            for change in changes:
                section = change["section"]
                section_counts[section] = section_counts.get(section, 0) + 1
        item.stale_cv = StaleCVInfo(
            latest_cv_id=latest.id,
            latest_cv_created_at=cv_created_at,
            latest_cv_template=latest.template,
            profile_enriched_at=enriched_at,
            target_pages=latest.target_pages,
            gained=[
                StaleCVGained(section=s, count=c)
                for s, c in sorted(section_counts.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
            # B3-12: one hint; the limit wins when both are newer than the CV.
            reason="new_limit" if new_limits else "profile_grew",
        )


async def _get_or_404(
    application_id: uuid.UUID, user_id: uuid.UUID, db: AsyncSession
) -> Application:
    # Scoped to the owning user like list/create/start — a foreign id yields the
    # same 404 as a missing one, so existence is not leaked across users.
    result = await db.execute(
        select(Application).where(
            Application.id == application_id,
            Application.user_id == user_id,
            Application.deleted_at.is_(None),
        )
    )
    app = result.scalar_one_or_none()
    if app is None:
        raise LookupError(f"Application {application_id} not found")
    return app


async def _start_workflow(
    app: Application,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> None:
    """Shared logic for create(start_workflow=True) and start_application_workflow().

    Creates a FlowSession (or reactivates a soft-deleted one), links it to the
    Application, and sets workflow_status to 'analyzing'.
    The caller is responsible for db.commit().

    uq_flow_session_user_job enforces one session per (user_id, job_id).  If a
    session already exists (e.g. from a previously deleted application for the
    same job), we reuse it rather than attempting a duplicate INSERT.
    """
    # Check for any existing session for this (user_id, job_id) — including
    # soft-deleted ones, which still occupy the unique constraint slot.
    existing_result = await db.execute(
        select(FlowSession).where(
            FlowSession.user_id == user_id,
            FlowSession.job_id == app.job_analysis_id,
        )
    )
    existing = existing_result.scalar_one_or_none()

    if existing is not None:
        # Reactivate and relink the existing session.
        existing.deleted_at = None
        existing.application_id = app.id
        existing.updated_at = datetime.now(timezone.utc)
        flow = existing
    else:
        user_type = await _resolve_user_type(db, user_id)
        available_actions = _compute_actions("jd_analysis", user_type)
        flow = FlowSession(
            user_id=user_id,
            job_id=app.job_analysis_id,
            current_step="jd_analysis",
            user_type=user_type,
            available_actions=available_actions,
            application_id=app.id,
        )
        db.add(flow)
        await db.flush()  # populate flow.id

    app.flow_session_id = flow.id
    app.workflow_status = WorkflowStatus.analyzing.value


def _touch(app: Application) -> None:
    """Reset the GDPR inactivity timer on any update.

    A cancelled application runs on the SHORT clock (US222, ADR-005 amendment
    2026-07-13): touches while cancelled re-arm CANCELLED_APPLICATION_TTL_DAYS,
    not the standard inactivity TTL — otherwise a dossier edit would stretch
    the announced removal date back to two years. Restoring (any other status,
    set before this call) re-arms the standard clock. TTL 0 = disabled.
    """
    now = datetime.now(timezone.utc)
    app.updated_at = now
    if app.user_status == UserStatus.cancelled.value and _CANCELLED_TTL_DAYS > 0:
        app.expires_at = now + timedelta(days=_CANCELLED_TTL_DAYS)
    else:
        app.expires_at = now + timedelta(days=_APPLICATION_TTL_DAYS)

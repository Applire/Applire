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

"""Async CV-import job service (E036 follow-up — async import).

A CV upload runs heavy segmented LLM work (extraction + reconcile + enrichment) that, on
a slow/output-capped model, exceeds the request/proxy timeout → 504 → CV dropped. These
helpers let the upload return immediately (``create_import_job``) and run the work in a
background task (``run_import_job_background``, reusing the same ``upload_cv`` service),
polled via ``get_import_job``. Mirrors the async CV-generation lifecycle (services/cv.py).
"""

import asyncio
import json
import logging
import uuid
import weakref
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from applire import ownership
from applire.constants import UPLOAD_TTL_DAYS
from applire.redaction import scrub_secrets
from applire.db.session import AsyncSessionLocal
from applire.exceptions import (
    LLMRateLimitError,
    OCRUnavailableError,
    LLMTimeoutError,
    LLMTruncatedError,
    ReconcileFailedError,
)
from applire.models.import_job import CVImportJob, CVImportStatus
from applire.ocr import get_ocr_extractor
from applire.providers import get_provider
from applire.schemas.profile import ConflictSummary, CVUploadResponse
from applire.services.profile import import_guard
from applire.storage import get_storage
from applire.services.profile.owner import resolve_owner

logger = logging.getLogger(__name__)

# PQ F1: import jobs are now all POSTed up-front by the onboarding flow (so a mid-import
# refresh can't lose queued files). Without serialization, two background jobs for the
# same user would interleave the profile merge (_apply_merge is read-latest → write) and
# one CV's data would be lost. This per-user lock makes job processing mutually exclusive;
# asyncio.Lock wakes waiters FIFO, and the client POSTs files sequentially, so jobs run in
# creation order. In-process only — Community runs a single worker; a multi-worker
# deployment would need a DB-level queue instead. A job waiting on the lock stays
# ``pending`` (truthful status for pollers); on process restart the lock table is empty,
# so orphaned rows can never deadlock new imports.
# The table is keyed by event loop (weakly, so a closed loop's locks are collected):
# an asyncio.Lock is bound to the loop it was created on, and background tasks always
# run on the server's single loop in production — the loop key only matters for tests,
# which spin up a fresh loop per test.
_user_import_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[uuid.UUID | None, asyncio.Lock]]" = (
    weakref.WeakKeyDictionary()
)


def _import_lock_for(user_id: uuid.UUID) -> asyncio.Lock:
    """Per-user lock. There is no shared ``None`` slot any more (ADR-092 cl. 4):
    every job has an owner, and two users' imports never serialise on each other."""
    if user_id is None:
        raise ownership.OwnerContextMissing("an import job runs for a user (ADR-092 cl. 4)")
    loop = asyncio.get_running_loop()
    locks = _user_import_locks.setdefault(loop, {})
    lock = locks.get(user_id)
    if lock is None:
        lock = locks.setdefault(user_id, asyncio.Lock())
    return lock


def classify_import_error(exc: BaseException) -> str:
    """Map an import failure to a STABLE machine code (parity with
    cv.classify_generation_error / ADR-047 §4 honest-failure UX). The raw exception text
    stays internal; the API surfaces only this code, localized by the frontend."""
    from applire.services.allowance import AdmissionRefused

    if isinstance(exc, AdmissionRefused):
        return exc.code  # ADR-096 cl. 11
    from applire.services.profile.commit import (
        ProfileErasedDuringImportError,
        ProfileMovedDuringImportError,
    )

    if isinstance(exc, ProfileErasedDuringImportError):
        # TF-5 — the profile was deleted while the file merged; nothing written.
        return exc.error_code
    if isinstance(exc, ProfileMovedDuringImportError):
        # TF-5 — the profile moved twice during the merge; nothing was written.
        return exc.error_code
    if isinstance(exc, OCRUnavailableError):
        # #789 L12 — an image/scan on an instance whose OCR backend cannot run.
        return "ocr_unavailable"
    if isinstance(exc, LLMTruncatedError):
        return "llm_truncated"
    if isinstance(exc, ReconcileFailedError):
        # R2-13 (Hazelnut build 4) — the merge call failed after its one retry;
        # nothing was written. A timeout / rate limit underneath keeps its own
        # code (the operator's dashboard reads it); anything else (an
        # unreadable reply, an outage) is `not_saved`.
        cause = exc.__cause__
        if isinstance(cause, LLMTimeoutError):
            return "llm_timeout"
        if isinstance(cause, LLMRateLimitError):
            return "rate_limited"
        return "not_saved"
    if isinstance(exc, LLMTimeoutError):
        return "llm_timeout"
    if isinstance(exc, LLMRateLimitError):
        return "rate_limited"
    # JSONDecodeError and ValidationError are ValueError subclasses — order matters.
    if isinstance(exc, (json.JSONDecodeError, ValidationError, ValueError)):
        return "invalid_document"
    return "import_failed"


#: The only ``source`` hint the import door understands (#789 L31). A ZIP is a LinkedIn
#: export by construction; a PDF is ambiguous (a CV or a LinkedIn "Save to PDF" print),
#: so it takes the LinkedIn adapter only when the caller says so.
LINKEDIN_SOURCE = "linkedin"


def _looks_like_zip(filename: str, content_type: str) -> bool:
    """Same detection as ``routers/profile.py::_is_zip`` (filename or MIME)."""
    return filename.lower().endswith(".zip") or content_type in (
        "application/zip",
        "application/x-zip-compressed",
    )


def _looks_like_pdf(filename: str, content_type: str) -> bool:
    """Same detection as ``routers/profile.py::_is_pdf`` (filename or MIME)."""
    return filename.lower().endswith(".pdf") or content_type == "application/pdf"


def _looks_like_json(filename: str, content_type: str) -> bool:
    """A LinkedIn JSON export (ruling V-4 = A: the retired ``POST /import`` took it as
    a ``linkedin_json`` form field; the async job takes it as a ``.json`` file with
    ``?source=linkedin``)."""
    return filename.lower().endswith(".json") or content_type == "application/json"


async def _import_from_linkedin_json_bytes(file_bytes: bytes, db, provider, *, storage, filename, user_id):
    """The JSON export's adapter: parse, then the existing ``import_from_linkedin``.
    Invalid JSON raises ``JSONDecodeError`` → ``invalid_document``."""
    from applire.services import profile as profile_service

    parsed = json.loads(file_bytes.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("a LinkedIn JSON export must be an object")
    return await profile_service.import_from_linkedin(
        parsed, db, provider, storage=storage, filename=filename, user_id=user_id
    )


def _as_cv_upload_response(result: object) -> CVUploadResponse:
    """Adapt a LinkedIn door's return to the job's one result shape.

    ``import_from_linkedin_zip`` / ``_pdf`` answer a held merge as the GATED
    ``CVUploadResponse`` (passed through) but a merged one as a ``ProfileImportResponse``
    (a profile read model: no ``status``, no ``expires_at``). The poll endpoint serves
    ``CVUploadResponse`` only, so the merged shape is mapped the way ``upload_cv`` maps
    its merge outcome: DRAFT below 0.5 completeness or with open conflicts, else
    COMPLETE; the receipt fields (``merge_status``, ``not_applied``, ``matched``) carry
    over unchanged. ``expires_at`` is the stored source file's retention horizon (the
    ``UploadRecord`` default, ``UPLOAD_TTL_DAYS``).
    """
    if isinstance(result, CVUploadResponse):
        return result
    completeness = (
        result.completeness_score if result.completeness_score is not None else result.completeness
    )
    open_conflicts = [c for c in result.merge_conflicts if not getattr(c, "resolved", False)]
    return CVUploadResponse(
        profile_id=result.id,
        status="DRAFT" if (completeness < 0.5 or bool(open_conflicts)) else "COMPLETE",
        completeness_score=completeness,
        conflicts=[
            ConflictSummary(
                conflict_id=c.conflict_id, section=c.section, field=c.field, source=c.source
            )
            for c in open_conflicts
        ],
        expires_at=datetime.now(timezone.utc) + timedelta(days=UPLOAD_TTL_DAYS),
        merge_status=result.merge_status,
        not_applied=result.not_applied,
        not_applied_loss_count=result.not_applied_loss_count,
        matched=result.matched,
        restated=result.restated,  # D-B3V6
        kept_separate=result.kept_separate,  # FS-6
        second_names=result.second_names,  # R2-12
        extraction_review=getattr(result, "extraction_review", None),  # 783:L41
    )


class ImportFileNotFound(LookupError):
    """No such file of this person's (unknown and foreign read the same)."""


class ImportFileNotOpen(Exception):
    """The file is not in the state this answer is for (already answered,
    being read, not failed). ``code`` is the stable machine code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


#: Rows of failed and held files live as long as the upload (ADR-109 cl. 9).
def _question_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=UPLOAD_TTL_DAYS)


def staged_id_of(job: CVImportJob) -> uuid.UUID | None:
    """The parked upload of a job whose result the pre-merge gate held."""
    result = job.result or {}
    if result.get("status") != "GATED" or not result.get("staged_id"):
        return None
    return uuid.UUID(str(result["staged_id"]))


async def gate_states(db: AsyncSession, jobs: list[CVImportJob]) -> dict[uuid.UUID, str]:
    """Job id -> ``question`` | ``merged`` | ``gone`` for every held file.

    Read from the upload's own gate record, which every door answers through
    (ADR-109 cl. 9), never from the job's copy of the result."""
    from applire.models.uploads import UploadRecord
    from applire.services.profile import _OPEN_GATES

    staged = {sid: j.id for j in jobs if (sid := staged_id_of(j)) is not None}
    if not staged:
        return {}
    owner = jobs[0].user_id
    rows = (
        await db.execute(
            select(UploadRecord.id, UploadRecord.gate_status, UploadRecord.expires_at).where(
                UploadRecord.id.in_(list(staged)), UploadRecord.user_id == owner
            )
        )
    ).all()
    out = {job_id: "gone" for job_id in staged.values()}
    now = datetime.now(timezone.utc)
    for upload_id, gate, expires_at in rows:
        if gate in _OPEN_GATES and _aware(expires_at) > now:
            out[staged[upload_id]] = "question"
        elif gate == "resolved_merged":
            out[staged[upload_id]] = "merged"
    return out


async def current_batch(
    db: AsyncSession, *, user_id: uuid.UUID | None
) -> list[tuple[CVImportJob, str]]:
    """The files the import status shows, oldest first, each with its state:
    ``waiting`` | ``reading`` | ``question`` | ``read`` | ``failed`` (ADR-109 cl. 8)."""
    jobs = list(
        (
            await db.execute(
                select(CVImportJob)
                .where(
                    CVImportJob.user_id == resolve_owner(user_id),
                    CVImportJob.deleted_at.is_(None),
                    CVImportJob.settled_at.is_(None),
                    CVImportJob.expires_at > datetime.now(timezone.utc),
                )
                .order_by(CVImportJob.created_at.asc())
            )
        ).scalars()
    )
    gates = await gate_states(db, jobs)
    out: list[tuple[CVImportJob, str]] = []
    for job in jobs:
        if job.status == CVImportStatus.pending.value:
            state = "waiting"
        elif job.status == CVImportStatus.processing.value:
            state = "reading"
        elif job.status == CVImportStatus.failed.value:
            state = "failed"
        elif job.status == CVImportStatus.ready.value:
            gate = gates.get(job.id)
            if gate == "gone":  # left out, or its upload expired
                continue
            state = "question" if gate == "question" else "read"
        else:
            continue
        out.append((job, state))
    return out


#: States a comparison waits for (ADR-109 cl. 2). A failed file is not one.
OPEN_FILE_STATES = frozenset({"waiting", "reading", "question"})


async def has_open_import_files(db: AsyncSession, *, user_id: uuid.UUID | None) -> bool:
    return any(s in OPEN_FILE_STATES for _, s in await current_batch(db, user_id=user_id))


async def create_import_job(
    db: AsyncSession,
    *,
    filename: str,
    user_id: uuid.UUID | None,
    replaces: uuid.UUID | None = None,
) -> CVImportJob:
    """Create a pending import job and return it (the upload's immediate handle).

    ``replaces`` names the failed file this one stands in for: it is settled in
    the same transaction. An upload into a batch with nothing open starts a new
    batch: the finished files of the old one are settled."""
    owner = resolve_owner(user_id)
    batch = await current_batch(db, user_id=owner)
    now = datetime.now(timezone.utc)
    if replaces is not None:
        await _open_file(db, replaces, owner, status=CVImportStatus.failed, code="not_failed")
        for old, _ in batch:
            if old.id == replaces:
                old.settled_at = now
    elif all(state == "read" for _, state in batch):
        for old, _ in batch:
            old.settled_at = now
    job = CVImportJob(
        filename=(filename or "upload")[:512],
        user_id=owner,
        status=CVImportStatus.pending.value,
    )
    db.add(job)
    await db.flush()
    # ADR-096 cl. 7: one profile import is counted with the job row it belongs to.
    from applire.services.allowance import debit_for_door

    await debit_for_door(db, job.user_id, "profile_import", ref=str(job.id))
    await db.commit()
    await db.refresh(job)
    return job


async def get_import_job(
    db: AsyncSession, import_id: uuid.UUID, *, user_id: uuid.UUID | None = None
) -> CVImportJob | None:
    """Fetch an import job, scoped to its owner (IDOR guard). Returns None for an
    unknown/deleted job or a job owned by a different user."""
    job = (
        await db.execute(
            select(CVImportJob).where(
                CVImportJob.id == import_id, CVImportJob.user_id == resolve_owner(user_id)
            )
        )
    ).scalar_one_or_none()
    if job is None or job.deleted_at is not None:
        return None
    return job


async def _open_file(
    db: AsyncSession, import_id: uuid.UUID, owner: uuid.UUID, *, status: CVImportStatus, code: str
) -> CVImportJob:
    job = await get_import_job(db, import_id, user_id=owner)
    if job is None:
        raise ImportFileNotFound(str(import_id))
    if job.settled_at is not None or job.status != status.value:
        raise ImportFileNotOpen(code)
    return job


async def settle_failed_file(
    db: AsyncSession, import_id: uuid.UUID, *, user_id: uuid.UUID | None
) -> None:
    """"Ohne diese Datei weiter": the person goes on without a failed file."""
    job = await _open_file(
        db, import_id, resolve_owner(user_id), status=CVImportStatus.failed, code="not_failed"
    )
    job.settled_at = datetime.now(timezone.utc)
    await db.commit()


async def close_batch(db: AsyncSession, *, user_id: uuid.UUID | None) -> None:
    """The finished card is closed. Refused while a file is open or failed."""
    batch = await current_batch(db, user_id=user_id)
    if any(state != "read" for _, state in batch):
        raise ImportFileNotOpen("files_open")
    now = datetime.now(timezone.utc)
    for job, _ in batch:
        job.settled_at = now
    await db.commit()


async def answer_held_file(
    db: AsyncSession, import_id: uuid.UUID, *, action: str, user_id: uuid.UUID | None
) -> uuid.UUID | None:
    """The person's answer to a held file (founder ruling R2-4).

    ``discard`` is done here. ``merge`` is model work of minutes: the job goes
    back to ``pending`` and the parked upload's id is returned for
    :func:`run_held_merge_background`. One UPDATE decides between two tabs."""
    from applire.services.profile import resolve_staged_extraction

    owner = resolve_owner(user_id)
    job = await _open_file(
        db, import_id, owner, status=CVImportStatus.ready, code="no_open_question"
    )
    if (await gate_states(db, [job])).get(job.id) != "question":
        raise ImportFileNotOpen("no_open_question")
    staged_id = staged_id_of(job)
    if action == "discard":
        await resolve_staged_extraction(db, staged_id, action="discard", user_id=owner)
        return None
    claimed = await db.execute(
        update(CVImportJob)
        .where(
            CVImportJob.id == import_id,
            CVImportJob.user_id == owner,
            CVImportJob.status == CVImportStatus.ready.value,
        )
        .values(status=CVImportStatus.pending.value, error_code=None, retried=False)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    if claimed.rowcount != 1:
        raise ImportFileNotOpen("no_open_question")
    return staged_id


async def run_held_merge_background(
    import_id: uuid.UUID,
    staged_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
) -> None:
    """Take a held file over, in its turn with the person's other files. A merge
    that fails puts the question back with its reason. Never raises."""
    from applire.services.comparisons import run_due_comparisons

    import_guard.hold(user_id)
    try:
        with ownership.owner_context(user_id):
            async with _import_lock_for(user_id):
                with import_guard.erasure_watch(user_id, import_id):
                    await _merge_held_file(import_id, staged_id, user_id, session_factory)
    finally:
        import_guard.release(user_id)
    await run_due_comparisons(user_id, session_factory=session_factory)


async def _merge_held_file(
    import_id: uuid.UUID,
    staged_id: uuid.UUID,
    user_id: uuid.UUID,
    session_factory: Callable[[], AsyncSession],
) -> None:
    from applire.services.profile import (
        StagedExtractionAlreadyResolved,
        resolve_staged_extraction,
    )

    async with session_factory() as db:
        job = await db.get(CVImportJob, import_id)
        if job is None:
            return
        job.status = CVImportStatus.processing.value
        await db.commit()
        code: str | None = None
        retried = False
        merged = None
        try:
            merged = await resolve_staged_extraction(
                db, staged_id, action="merge", user_id=user_id, provider=get_provider()
            )
        except StagedExtractionAlreadyResolved:
            await db.rollback()  # answered through another door meanwhile
        except Exception as exc:  # noqa: BLE001 — background task, last line of defence
            await db.rollback()
            code = classify_import_error(exc)
            retried = bool(getattr(exc, "retried", False))
            logger.warning("held file %s was not taken over (%s)", import_id, code)
        job = await db.get(CVImportJob, import_id, populate_existing=True)
        if job is None:
            return
        job.status = CVImportStatus.ready.value
        job.error_code = code
        job.retried = retried
        if merged is not None:
            job.result = {
                **(job.result or {}),
                "conflicts": [c.model_dump(mode="json") for c in merged.conflicts],
                "second_names": [n.model_dump(mode="json") for n in merged.second_names],  # R2-12
            }
        await db.commit()


#: Statuses that mean "this import is still running" (queued or being processed).
ACTIVE_IMPORT_STATUSES = (CVImportStatus.pending.value, CVImportStatus.processing.value)


async def list_import_jobs(
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    active: bool = True,
    limit: int = 50,
) -> list[CVImportJob]:
    """List import jobs for a user, oldest first (creation = processing order).

    With ``active=True`` (the dashboard's "import still in progress" indicator, PQ F1)
    only pending/processing jobs are returned, and jobs past their TTL are excluded so
    an orphaned job (e.g. a server restart mid-import) can't pin the indicator forever.

    Owner-keyed like ``get_import_job`` (S-10): a user sees their own jobs only —
    the old "plus userless ones" arm is gone (ADR-092 cl. 4, 0074 NOT NULL).
    """
    stmt = select(CVImportJob).where(
        CVImportJob.deleted_at.is_(None), CVImportJob.user_id == resolve_owner(user_id)
    )
    if active:
        stmt = stmt.where(
            CVImportJob.status.in_(ACTIVE_IMPORT_STATUSES),
            CVImportJob.expires_at > datetime.now(timezone.utc),
        )
    stmt = stmt.order_by(CVImportJob.created_at.asc()).limit(limit)
    result = await db.execute(stmt)
    return list(result.scalars().all())



def unrecovered_failed_imports(jobs: list, records: list) -> list:
    """C9 (UX audit round 3, Emma) — the failed imports "Letzte Uploads" must show.

    A failed import job left no ``UploadRecord`` (its transaction rolled back), so
    the history listed only the files that were read and the failed one was
    invisible. A failed job is shown until the same file name was read later: an
    ``UploadRecord`` with that name created after the job, or a later job with that
    name that is still running or done. A fact about rows (ADR-062 cl. 1); newest
    first, one row per file name.
    """
    def _key(name: object) -> str:
        return str(name or "").strip().casefold()

    later_reads: dict[str, list] = {}
    for r in records:
        later_reads.setdefault(_key(getattr(r, "original_filename", "")), []).append(r.created_at)
    for j in jobs:
        if getattr(j, "status", None) in (*ACTIVE_IMPORT_STATUSES, CVImportStatus.ready.value):
            later_reads.setdefault(_key(j.filename), []).append(j.created_at)

    out: list = []
    seen: set[str] = set()
    failed = [j for j in jobs if getattr(j, "status", None) == CVImportStatus.failed.value]
    for job in sorted(failed, key=lambda j: j.created_at, reverse=True):
        key = _key(job.filename)
        if key in seen:
            continue
        seen.add(key)
        if any(_aware(t) > _aware(job.created_at) for t in later_reads.get(key, [])):
            continue
        out.append(job)
    return out


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


async def list_failed_imports(
    db: AsyncSession, *, user_id: uuid.UUID | None, records: list, limit: int = 20
) -> list[CVImportJob]:
    """The user's failed imports not read since (see :func:`unrecovered_failed_imports`),
    within the jobs' retention horizon."""
    stmt = (
        select(CVImportJob)
        .where(
            CVImportJob.deleted_at.is_(None),
            CVImportJob.user_id == resolve_owner(user_id),
            CVImportJob.expires_at > datetime.now(timezone.utc),
        )
        .order_by(CVImportJob.created_at.desc())
        .limit(limit)
    )
    jobs = list((await db.execute(stmt)).scalars().all())
    jobs = [j for j in jobs if isinstance(j, CVImportJob)]
    return unrecovered_failed_imports(jobs, records)

async def run_import_job_background(
    import_id: uuid.UUID,
    file_bytes: bytes,
    filename: str,
    content_type: str,
    job_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    source: str | None = None,
    *,
    session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
) -> None:
    """Run the heavy CV import in the background and record the outcome on the job.

    #789 L31 — the LinkedIn export is dispatched here, inside the one job model: a ZIP
    always runs ``import_from_linkedin_zip``; a PDF runs ``import_from_linkedin_pdf``
    only with ``source="linkedin"`` (otherwise it is a CV and runs ``upload_cv``). Same
    per-user lock, same poll endpoint, same ``CVUploadResponse``-shaped result.

    Opens its own DB session (the request session is gone), marks the job ``processing``,
    delegates to the existing ``upload_cv`` service, then stores the CVUploadResponse and
    marks ``ready`` — or, on any failure, marks ``failed`` with a stable error_code and
    keeps the raw text internal. Never raises (a background task has no caller to catch).

    Jobs for the same user are serialized (PQ F1): the per-user lock is taken BEFORE any
    DB session is opened, so a queued job holds no connection while it waits and its
    status stays ``pending`` until it is actually picked up.
    """
    # Imported here to avoid a circular import (services.profile.__init__ imports this module).
    from applire.services import profile as profile_service

    upload_cv = profile_service.upload_cv
    if _looks_like_zip(filename, content_type):
        adapter: Callable | None = profile_service.import_from_linkedin_zip
    elif source == LINKEDIN_SOURCE and _looks_like_pdf(filename, content_type):
        adapter = profile_service.import_from_linkedin_pdf
    elif source == LINKEDIN_SOURCE and _looks_like_json(filename, content_type):
        adapter = _import_from_linkedin_json_bytes
    else:
        adapter = None

    user_id = resolve_owner(user_id)
    # ADR-063 amended 2026-12-23 (TF-5): while this job waits for its turn and
    # runs, no other write reaches the person's profile (its own merge is
    # exempt inside `_apply_merge`). Counted, so queued jobs keep it held.
    import_guard.hold(user_id)
    try:
        with ownership.owner_context(user_id):
            async with _import_lock_for(user_id):
                with import_guard.erasure_watch(user_id, import_id):
                    await _process_import_job(
                        import_id,
                        file_bytes,
                        filename,
                        content_type,
                        job_id,
                        user_id,
                        upload_cv=upload_cv,
                        linkedin_adapter=adapter,
                        session_factory=session_factory,
                    )
    finally:
        import_guard.release(user_id)
    # ADR-109 cl. 4: the last file of the batch starts what waited for it. After
    # the lock and the guard, so the person can edit their profile meanwhile.
    from applire.services.comparisons import run_due_comparisons

    await run_due_comparisons(user_id, session_factory=session_factory)


async def _process_import_job(
    import_id: uuid.UUID,
    file_bytes: bytes,
    filename: str,
    content_type: str,
    job_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    *,
    upload_cv: Callable,
    linkedin_adapter: Callable | None = None,
    session_factory: Callable[[], AsyncSession],
) -> None:
    """The actual import work — runs with the per-user lock held (see caller)."""
    async with session_factory() as db:
        job = await db.get(CVImportJob, import_id)
        if job is None:
            logger.warning("run_import_job_background: job %s vanished", import_id)
            return

        job.status = CVImportStatus.processing.value
        await db.commit()

        try:
            if linkedin_adapter is not None:
                result = _as_cv_upload_response(
                    await linkedin_adapter(
                        file_bytes,
                        db,
                        get_provider(),
                        storage=get_storage(),
                        filename=filename,
                        user_id=user_id,
                    )
                )
            else:
                result = await upload_cv(
                    file_bytes=file_bytes,
                    filename=filename,
                    content_type=content_type,
                    db=db,
                    provider=get_provider(),
                    storage=get_storage(),
                    ocr_extractor=get_ocr_extractor(),
                    job_id=job_id,
                    user_id=user_id,
                )
        except Exception as exc:  # noqa: BLE001 — background task is the last line of defence
            # Discard any failed transaction so the job-status write below succeeds, then
            # re-fetch the job (it may be expired after rollback).
            await db.rollback()
            code = classify_import_error(exc)
            logger.warning(
                "run_import_job_background: import %s failed (%s)", import_id, code
            )
            job = await db.get(CVImportJob, import_id)
            if job is not None:
                job.status = CVImportStatus.failed.value
                job.error_code = code
                job.error_message = scrub_secrets(str(exc))[:500]
                # RULING SG-9 — the merge timed out twice (one automatic retry).
                job.retried = bool(getattr(exc, "retried", False))
                job.expires_at = _question_expiry()
                await db.commit()
            return

        job.result = result.model_dump(mode="json")
        job.status = CVImportStatus.ready.value
        job.error_code = None
        if result.status == "GATED":
            # The question is shown as long as the parked upload can answer it.
            job.expires_at = result.expires_at
        await db.commit()

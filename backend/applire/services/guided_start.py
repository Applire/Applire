# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The step of the guided start (ADR-109 cl. 10, founder ruling R2-1).

What is stored is only what cannot be read from anything else: that this person
began without a profile, and how far they said they are. The step a page shows
is derived from it and from what exists now, so it is the same after a reload,
on another device and after the files were read meanwhile.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Literal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from applire.models.application import Application, UserStatus
from applire.models.flow import FlowSession
from applire.models.job import JobAnalysis
from applire.models.user_settings import UserSettings

Step = Literal["files", "job", "job_without_cv", "reading"]
Choice = Literal["profile_only", "without_cv", "with_cv"]

JOB = "job"
JOB_WITHOUT_CV = "job_without_cv"
READING = "reading"
DONE = "done"

#: Flow steps before the comparison and the questions.
START_STEPS = frozenset({"jd_analysis", "cv_import"})


def derive_step(
    stored: str | None,
    *,
    has_profile: bool,
    has_files: bool,
    has_started_application: bool,
    posting_waits: bool,
    comparison_open: bool,
) -> Step | None:
    """``None`` = no guided start: the dashboard.

    ``posting_waits``: a started application before its comparison or questions.
    Without a profile it can go nowhere but to the files or the questions, so the
    start stays open for it, however the person came here."""
    if stored == READING:
        if has_profile:
            return "reading" if comparison_open else None
        if posting_waits:
            return "reading" if has_files else "files"
    if has_profile:
        return "job" if stored == JOB and not has_started_application else None
    if has_started_application and not posting_waits:
        return None  # the questions build the profile
    if stored == JOB_WITHOUT_CV:
        return "job_without_cv"
    if not has_files:
        return "files"
    if posting_waits or stored in (DONE, READING):
        return None  # the dashboard shows the files and what waits for them
    return "job" if stored == JOB else "files"


async def stored_step(db: AsyncSession, user_id: uuid.UUID) -> str | None:
    return await db.scalar(
        select(UserSettings.guided_start).where(UserSettings.user_id == user_id)
    )


async def _store(db: AsyncSession, user_id: uuid.UUID, value: str | None) -> None:
    for attempt in (1, 2):
        row = (
            await db.execute(select(UserSettings).where(UserSettings.user_id == user_id))
        ).scalar_one_or_none()
        if row is None:
            row = UserSettings(user_id=user_id)
            db.add(row)
        row.guided_start = value
        try:
            await db.commit()
            return
        except IntegrityError:  # another request created the row
            await db.rollback()
            if attempt == 2:
                raise


async def open_applications(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Application, JobAnalysis, FlowSession | None]]:
    """The applications the person still pursues, newest first."""
    rows = await db.execute(
        select(Application, JobAnalysis, FlowSession)
        .join(JobAnalysis, JobAnalysis.id == Application.job_analysis_id)
        .outerjoin(
            FlowSession,
            (FlowSession.id == Application.flow_session_id)
            & (FlowSession.user_id == user_id)
            & (FlowSession.deleted_at.is_(None)),
        )
        .where(
            Application.user_id == user_id,
            Application.deleted_at.is_(None),
            Application.user_status != UserStatus.cancelled.value,
        )
        .order_by(Application.created_at.desc(), Application.id.desc())
    )
    return [(app, posting, flow) for app, posting, flow in rows]


def waits(flow: FlowSession | None) -> bool:
    """Started, and neither compared nor asked about yet."""
    return flow is not None and flow.current_step in START_STEPS


def in_profile_questions(flow: FlowSession | None) -> bool:
    """In the questions that build a profile without a CV: every comparison is
    recorded on its flow, so an interview without one is this one."""
    return (
        flow is not None and flow.current_step == "interview" and flow.gap_analysis_id is None
    )


def wants_comparison(flow: FlowSession | None, file_states: Iterable[str]) -> bool:
    """Whether the server's own comparison is still wanted (ADR-109). The person who
    answers the profile questions gets it once they give a file after all: their
    answers alone are not the profile yet, and a file that failed adds nothing."""
    return waits(flow) or (
        in_profile_questions(flow) and any(state != "failed" for state in file_states)
    )


async def on_upload(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Files of a person without a profile: the posting is next, or, if one waits,
    its comparison. An application in the profile questions gets its comparison too,
    also when the first answers have made a profile."""
    from applire.services.comparisons import want_comparison
    from applire.services.profile import get_profile_for_user, has_content

    applications = await open_applications(db, user_id)
    for _, posting, flow in applications:
        if in_profile_questions(flow):
            await want_comparison(db, job_analysis_id=posting.id, user_id=user_id)
    if has_content(await get_profile_for_user(db, user_id)):
        return
    waiting = [posting.id for _, posting, flow in applications if waits(flow)]
    if waiting:
        for job_id in waiting:
            await want_comparison(db, job_analysis_id=job_id, user_id=user_id)
        await _store(db, user_id, READING)
    elif not any(app.flow_session_id for app, _, _ in applications):
        await _store(db, user_id, JOB)


async def on_workflow_started(db: AsyncSession, user_id: uuid.UUID) -> None:
    stored = await stored_step(db, user_id)
    if stored == JOB:
        await _store(db, user_id, READING)
    elif stored == JOB_WITHOUT_CV:
        await _store(db, user_id, DONE)


async def on_comparison_ready(db: AsyncSession, user_id: uuid.UUID) -> None:
    if await stored_step(db, user_id) == READING:
        await _store(db, user_id, DONE)


async def choose(db: AsyncSession, user_id: uuid.UUID, choice: Choice) -> None:
    """The person's own turn-offs: only the profile, no CV at hand, a CV after all."""
    await _store(
        db,
        user_id,
        {"profile_only": DONE, "without_cv": JOB_WITHOUT_CV, "with_cv": None}[choice],
    )

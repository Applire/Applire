# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which comparison of a posting is the current one (ADR-035 amended 2026-12-26, #891).

The gap view and the application list show one number. It is ``match_score`` of the
row this module names; nothing here computes, grades or writes.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from applire.models.gap import GapAnalysis
from applire.models.job import JobAnalysis
from applire.models.profile import MasterProfile
from applire.schemas.application import ApplicationResponse

#: Newest first. The id settles two rows of the same instant the same way everywhere.
_NEWEST_FIRST = (GapAnalysis.created_at.desc(), GapAnalysis.id.desc())


def current_analysis_stmt(job_id: uuid.UUID, user_id: uuid.UUID) -> Select:
    """The owner's current analysis of one posting. The posting is shared, the
    analysis is not (ADR-092 cl. 3)."""
    return (
        select(GapAnalysis)
        .where(
            GapAnalysis.job_analysis_id == job_id,
            GapAnalysis.user_id == user_id,
            GapAnalysis.deleted_at.is_(None),
        )
        .order_by(*_NEWEST_FIRST)
        .limit(1)
    )


async def current_analyses(
    db: AsyncSession, job_ids: Collection[uuid.UUID], user_id: uuid.UUID
) -> dict:
    """The same row for many postings, in one query, without the ledger."""
    ranked = (
        select(
            GapAnalysis.job_analysis_id,
            GapAnalysis.match_score,
            GapAnalysis.gap_inputs_fingerprint,
            GapAnalysis.input_fingerprint,
            func.row_number()
            .over(partition_by=GapAnalysis.job_analysis_id, order_by=_NEWEST_FIRST)
            .label("place"),
        )
        .where(
            GapAnalysis.job_analysis_id.in_(job_ids),
            GapAnalysis.user_id == user_id,
            GapAnalysis.deleted_at.is_(None),
        )
        .subquery()
    )
    rows = await db.execute(select(ranked).where(ranked.c.place == 1))
    return {row.job_analysis_id: row for row in rows}


async def set_match_scores(
    items: list[ApplicationResponse],
    analyses: dict,
    profile: MasterProfile | None,
    db: AsyncSession,
) -> None:
    """Fill ``match_score`` and ``match_inputs_changed``. ``comparison`` must be set:
    while one waits or runs, the older result is not served."""
    from applire.services.gap import analysis_inputs_changed  # lazy: import cycle

    shown = [
        i for i in items
        if i.comparison == "ready" and analyses[i.job_analysis_id].match_score is not None
    ]
    if not shown:
        return
    postings: dict[uuid.UUID, JobAnalysis] = {}
    if profile is not None:
        rows = await db.execute(
            select(JobAnalysis)
            .options(defer(JobAnalysis.raw_text), defer(JobAnalysis.embedding))
            .where(JobAnalysis.id.in_({i.job_analysis_id for i in shown}))
        )
        postings = {job.id: job for job in rows.scalars()}
    for item in shown:
        row = analyses[item.job_analysis_id]
        item.match_score = row.match_score
        job = postings.get(item.job_analysis_id)
        if job is not None and profile is not None:
            item.match_inputs_changed = analysis_inputs_changed(row, job, profile)

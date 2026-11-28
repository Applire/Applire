# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gate-blockers RULING H-5 (founder, 2026-11-28): a document whose application has
no flow (the agent door's ``create_application`` defaults to ``start_workflow=false``)
opens from My Documents too — "Öffnen" starts the application's guided flow on the
click (``POST /applications/{id}/start``) and opens the document. The row therefore
names its application; starting it is pure bookkeeping (no work scheduled, no provider
call), and another person's application stays unknown (404)."""
from __future__ import annotations

import sys
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_sprint29_documents import _USER_A, _acting_user, _seed_cv, _seed_letter_only, db  # noqa: E402,F401


async def _without_flow(db, cv_or_letter):
    from sqlalchemy import select

    from applire.models.application import Application
    from applire.models.flow import FlowSession

    app = (await db.execute(select(Application).where(
        Application.job_analysis_id == cv_or_letter.job_analysis_id))).scalar_one()
    flow = await db.get(FlowSession, app.flow_session_id) if app.flow_session_id else None
    app.flow_session_id = None
    if flow is not None:
        await db.delete(flow)
    await db.commit()
    return app


@pytest.mark.asyncio
async def test_a_cv_row_without_a_flow_names_its_application(db):
    from applire.services.documents import list_documents

    cv = await _seed_cv(db, _USER_A, "Leiter Operations", "Rheinwerk")
    app = await _without_flow(db, cv)
    (row,) = (await list_documents(user_id=_USER_A, db=db)).items
    assert row.flow_id is None
    assert row.application_id == app.id


@pytest.mark.asyncio
async def test_a_letter_row_without_a_flow_names_its_application(db):
    from applire.services.documents import list_documents

    _cv, letter = await _seed_letter_only(db, _USER_A, "QA Lead", "Varena")
    app = await _without_flow(db, letter)
    (row,) = (await list_documents(user_id=_USER_A, db=db)).items
    assert row.kind == "cover_letter" and row.flow_id is None
    assert row.application_id == app.id


@pytest.mark.asyncio
async def test_starting_the_flow_schedules_nothing_and_lands_where_a_named_document_opens(db):
    """The start creates the flow at its first step and links it; nothing else runs."""
    from applire.models.flow import FlowSession
    from applire.services.application import start_application_workflow

    cv = await _seed_cv(db, _USER_A, "Leiter Operations", "Rheinwerk")
    app = await _without_flow(db, cv)
    with patch("applire.providers.llm.get_provider", side_effect=AssertionError("no provider call")):
        served = await start_application_workflow(app.id, _USER_A, db)
    flow = await db.get(FlowSession, served.flow_session_id)
    assert flow.current_step == "jd_analysis"
    assert flow.generated_cv_id is None and flow.generated_cover_letter_id is None


@pytest.mark.asyncio
async def test_another_persons_application_stays_unknown(db):
    from applire.services.application import start_application_workflow

    cv = await _seed_cv(db, _USER_A, "Leiter Operations", "Rheinwerk")
    app = await _without_flow(db, cv)
    with pytest.raises(LookupError):
        await start_application_workflow(app.id, uuid.uuid4(), db)


@pytest.mark.asyncio
async def test_the_letter_status_names_its_posting_and_template(db):
    """The letter page opens a letter named in its URL only for the flow's posting."""
    from applire.services.cover_letter import get_cover_letter_status

    _cv, letter = await _seed_letter_only(db, _USER_A, "QA Lead", "Varena")
    status = await get_cover_letter_status(letter.id, db, "http://x")
    assert status.job_id == letter.job_analysis_id
    assert status.template == letter.template

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet F-8 (MD-G9 D-4, read side): a saved edit's re-check is visible on the read
door. ``GET /api/cv/{id}/ats-report`` and ``GET /api/cover-letter/{id}/ats-report``
answer ``audit_pending: true`` while the saved version's re-check is queued or
running (the download doors answer 409 ``audit_pending`` meanwhile) and ``false``
once it settled — read through the routes' response model, which drops an
undeclared key. A re-check that did not run settles to ``false`` with the hold
served ("not re-checked"), never to a clean card. No provider call."""
from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

sys.path.insert(0, str(Path(__file__).parent))

from test_c_mdg9_holds import GREEN, _reaudit_cv  # noqa: E402
from test_cv_docx_endpoint import client, db, ready_cv  # noqa: E402,F401
from test_sorbet_l_letter_open_points import red_letter  # noqa: E402,F401

from applire.services import audit_state  # noqa: E402


@pytest_asyncio.fixture
async def letter_client(db):  # noqa: F811
    """The cover-letter router on the same session (the imported ``client`` serves the CV router)."""
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from applire.auth import get_auth_provider
    from applire.auth.no_auth import NoAuthProvider
    from applire.db.session import get_db
    from applire.routers.cover_letter import router as cl_router

    app = FastAPI()
    app.include_router(cl_router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_auth_provider] = lambda: NoAuthProvider()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def _cv_read(client, cv):  # noqa: F811
    r = await client.get(f"/api/cv/{cv.id}/ats-report")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_the_cv_read_door_says_pending_while_the_saved_edit_is_rechecked(client, db, ready_cv):  # noqa: F811
    await _reaudit_cv(db, ready_cv, truth=GREEN)
    body = await _cv_read(client, ready_cv)
    assert body["audit_pending"] is False
    ready_cv.section_overrides = {"summary": "I led a team of 40 engineers."}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    assert (await _cv_read(client, ready_cv))["audit_pending"] is True
    await _reaudit_cv(db, ready_cv, truth=GREEN)
    assert (await _cv_read(client, ready_cv))["audit_pending"] is False


@pytest.mark.asyncio
async def test_a_cv_recheck_that_did_not_run_settles_held_never_clean(client, db, ready_cv):  # noqa: F811
    from applire.services.allowance import AdmissionRefused

    await _reaudit_cv(db, ready_cv, truth=GREEN)
    ready_cv.section_overrides = {"summary": "I led a team of 40 engineers."}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    await _reaudit_cv(db, ready_cv, truth_raises=AdmissionRefused("log_consent_required"))
    body = await _cv_read(client, ready_cv)
    assert body["audit_pending"] is False
    (card,) = [c for c in body["report"]["checks"] if c["id"] == "terminal-review"]
    assert card["status"] == "fail"
    assert "audit.not_rechecked" in [n.get("key") for n in card["notes"]]


@pytest.mark.asyncio
async def test_the_letter_read_door_says_pending_while_the_saved_edit_is_rechecked(letter_client, db, red_letter):  # noqa: F811
    from applire.services import cover_letter as cl_mod

    async def read():
        r = await letter_client.get(f"/api/cover-letter/{red_letter.id}/ats-report")
        assert r.status_code == 200, r.text
        return r.json()

    assert (await read())["audit_pending"] is False
    red_letter.section_overrides = {"body": "unchanged"}
    audit_state.mark_pending(red_letter)
    await db.commit()
    assert (await read())["audit_pending"] is True
    with patch.object(cl_mod, "_letter_truth_audit", new=AsyncMock(return_value=red_letter.truthfulness_report)), \
         patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(return_value=b"pdf")), \
         patch("applire.services.ats_audit.extract_text_and_pages", new=MagicMock(return_value=("t", 1))):
        await cl_mod._update_ats_report_letter(red_letter, db, critic=False)
    await db.refresh(red_letter)
    assert (await read())["audit_pending"] is False


def test_the_field_is_declared_on_the_response_model():
    from applire.schemas.ats import ATSReportResponse

    assert ATSReportResponse.model_fields["audit_pending"].default is False


@pytest.mark.asyncio
async def test_a_cv_recheck_that_never_settles_goes_held_after_the_stale_bound(client, db, ready_cv):  # noqa: F811
    """The re-check never reports back: once the marker is older than
    ``PENDING_STALE_SECONDS`` the read door stops saying pending and serves the
    "not re-checked" hold — the page stops polling on a held card, never on "ready"."""
    from datetime import datetime, timedelta, timezone

    await _reaudit_cv(db, ready_cv, truth=GREEN)
    ready_cv.section_overrides = {"summary": "I led a team of 40 engineers."}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    assert (await _cv_read(client, ready_cv))["audit_pending"] is True
    aged = datetime.now(timezone.utc) - timedelta(seconds=audit_state.PENDING_STALE_SECONDS + 1)
    ready_cv.audit_state = {**ready_cv.audit_state, "at": aged.isoformat()}
    await db.commit()
    body = await _cv_read(client, ready_cv)
    assert body["audit_pending"] is False
    (card,) = [c for c in body["report"]["checks"] if c["id"] == "terminal-review"]
    assert card["status"] == "fail"
    assert "audit.not_rechecked" in [n.get("key") for n in card["notes"]]

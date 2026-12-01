# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adversarial probes for the agent door (#861 conflicts waiting) and ``audit_pending``."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_c_mdg9_holds import GREEN, _cv_patches  # noqa: E402
from test_cv_docx_endpoint import client, db, ready_cv  # noqa: E402,F401
from test_sg2_f_import_conflicts_waiting import _import  # noqa: E402

from applire.services import audit_state  # noqa: E402

DOOR_ARG = {"text": "Process engineer with ten years on aseptic filling lines."}


# ── the import summary ──

@pytest.mark.asyncio
@pytest.mark.parametrize("conflicts", [
    ["not a dict", 3, None],
    pytest.param([{"section": None}, {}, {"section": {"x": "SECRET-VALUE"}}],
                 marks=pytest.mark.xfail(reason="unreachable: Conflict.section is a str from a closed set", strict=False)),
    [{"section": "work_experience", "field": "role", "existing_value": "SECRET-A", "incoming_value": "SECRET-B"}],
])
async def test_the_import_summary_never_carries_a_disputed_value(conflicts):
    out = await _import(DOOR_ARG, conflicts)
    blob = json.dumps(out)
    assert "SECRET" not in blob
    assert isinstance(out["merge_conflicts_waiting"], list)
    assert "merge_conflicts_next_step" in out


@pytest.mark.asyncio
@pytest.mark.xfail(reason="unreachable through the Conflict schema (list[Conflict]); synthetic shape only", strict=False)
async def test_a_list_of_only_junk_entries_still_gives_the_agent_the_way_to_answer():
    # merge_conflicts counts 2, but nothing in merge_conflicts_waiting names them
    out = await _import(DOOR_ARG, ["x", 1])
    assert out["merge_conflicts"] == len(out["merge_conflicts_waiting"])


# ── audit_pending ──

@pytest.mark.asyncio
async def test_a_marker_dated_in_the_future_does_not_stay_pending(db, ready_cv):  # noqa: F811
    from test_c_mdg9_holds import _reaudit_cv

    await _reaudit_cv(db, ready_cv, truth=GREEN)
    audit_state.mark_pending(ready_cv)
    st = dict(ready_cv.audit_state)
    st["at"] = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
    ready_cv.audit_state = st
    assert audit_state.pending(ready_cv) is False


@pytest.mark.asyncio
async def test_a_second_save_during_a_running_recheck_stays_pending(db, ready_cv):  # noqa: F811
    """Save 1 starts its re-check; save 2 is committed while it runs (the section save
    takes no document lock). When re-check 1 finishes, the content is save 2's and its
    re-check is still to come: the read door must still say pending."""
    from contextlib import ExitStack
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from applire.models.cv import GeneratedCV
    from applire.services import cv as cv_mod

    await db.refresh(ready_cv)
    from test_c_mdg9_holds import _reaudit_cv
    await _reaudit_cv(db, ready_cv, truth=GREEN)
    ready_cv.section_overrides = {"summary": "first edit"}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def second_save_during_the_run(*a, **k):
        async with factory() as other:
            rec = await other.get(GeneratedCV, ready_cv.id)
            rec.section_overrides = {"summary": "second edit"}
            audit_state.mark_pending(rec)
            await other.commit()
        return GREEN

    with ExitStack() as stack:
        for p in _cv_patches(truth=GREEN):
            stack.enter_context(p)
        stack.enter_context(patch.object(cv_mod, "_truth_audit", new=AsyncMock(side_effect=second_save_during_the_run)))
        await cv_mod._update_ats_report(ready_cv, db, critic=False)
    async with factory() as fresh:
        rec = await fresh.get(GeneratedCV, ready_cv.id)
        assert rec.section_overrides == {"summary": "second edit"}
        assert audit_state.pending(rec) is True, rec.audit_state


@pytest.mark.asyncio
@pytest.mark.parametrize("pending", [True, False])
@pytest.mark.parametrize("tool,svc,arg", [
    ("get_cv_ats_report", "cv_svc", "cv_id"),
    ("get_cover_letter_ats_report", "cover_letter_svc", "cover_letter_id"),
])
async def test_both_report_tools_carry_audit_pending_through_call_tool(tool, svc, arg, pending):
    from applire.mcp.server import mcp
    from applire.schemas.ats import ATSReportResponse

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=AsyncMock())
    cm.__aexit__ = AsyncMock(return_value=False)
    resp = ATSReportResponse(document_id=uuid.uuid4(), status="ready", report=None, audit_pending=pending)
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch("applire.mcp.server._owned", AsyncMock()),
        patch(f"applire.mcp.server.{svc}.{tool}", AsyncMock(return_value=resp)),
    ):
        out = await mcp.call_tool(tool, {arg: str(uuid.uuid4())})
    blocks = out[0] if isinstance(out, tuple) else out
    assert json.loads(blocks[0].text)["audit_pending"] is pending


@pytest.mark.asyncio
async def test_the_stale_bound_is_one_boundary_for_pending_and_unchecked(db, ready_cv):  # noqa: F811
    from test_c_mdg9_holds import _reaudit_cv

    await _reaudit_cv(db, ready_cv, truth=GREEN)
    audit_state.mark_pending(ready_cv)
    for age, pend in ((299, True), (300, False), (301, False)):
        st = dict(ready_cv.audit_state)
        st["at"] = (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat()
        ready_cv.audit_state = st
        assert audit_state.pending(ready_cv) is pend, age
        assert (audit_state.unchecked(ready_cv) is None) is pend, age

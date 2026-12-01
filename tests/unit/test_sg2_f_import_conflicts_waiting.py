# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#861 (F-7): an import that parks disputes tells the agent WHAT waits and HOW to
answer it. ``import_cv`` (file and pasted text, the agent door's only import tool)
keeps the ``merge_conflicts`` count and adds ``merge_conflicts_waiting`` (each
dispute's kind, ``summary`` or ``other``, and its section; never a value) and
``merge_conflicts_next_step`` (the one sentence naming the profile review). A second
document's differing summary is parked as an ordinary conflict
(``reconcile/apply.py`` ``_apply_set_summary``); the review walks it. Driven
through ``mcp.call_tool``: a field an agent branches on is proven on the real call.
Synthetic values; no provider call."""
from __future__ import annotations

import base64
import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from applire.schemas.profile import Conflict

SUMMARY_OLD = "Process engineer for filling lines."
SUMMARY_NEW = "Process engineer with ten years on aseptic filling lines."


def _conflicts():
    return [
        Conflict(section="professional_summary", field="en", existing_value=SUMMARY_OLD,
                 incoming_value=SUMMARY_NEW, source="cv_upload").model_dump(mode="json"),
        Conflict(section="languages", field="level", entity_id="l1", existing_value="Learning",
                 incoming_value="B1", source="cv_upload").model_dump(mode="json"),
    ]


def _response(conflicts):
    resp = MagicMock()
    resp.status = "MERGED"
    resp.model_dump.return_value = {
        "id": str(uuid.uuid4()), "profile": {"skills": ["python"]}, "completeness": 0.7,
        "stats": {"positions": 1}, "merge_conflicts": conflicts, "merge_status": "applied",
        "not_applied": [], "matched": [], "source_truncated": None,
    }
    return resp


async def _import(args, conflicts):
    from applire.mcp.server import mcp

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=AsyncMock())
    cm.__aexit__ = AsyncMock(return_value=False)
    door = AsyncMock(return_value=_response(conflicts))
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.get_storage"),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch("applire.mcp.server._count_agent_import", AsyncMock()),
        patch("applire.mcp.server.profile_svc.import_from_pdf", door),
        patch("applire.mcp.server.profile_svc.import_from_text", door),
    ):
        out = await mcp.call_tool("import_cv", args)
    assert door.await_count == 1
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


DOORS = [
    {"file_base64": base64.b64encode(b"%PDF-1.4 synthetic").decode(), "filename": "cv.pdf"},
    {"text": "Process engineer with ten years on aseptic filling lines."},
]


@pytest.mark.asyncio
@pytest.mark.parametrize("args", DOORS, ids=["file", "paste"])
async def test_an_import_names_each_waiting_dispute_and_the_way_to_answer_it(args):
    out = await _import(args, _conflicts())
    assert out["merge_conflicts"] == 2  # the count stays (contract)
    assert out["merge_conflicts_waiting"] == [
        {"kind": "summary", "section": "professional_summary"},
        {"kind": "other", "section": "languages"},
    ]
    step = out["merge_conflicts_next_step"]
    assert "run_interview() without job_id" in step and "send_message" in step
    # the black-box summary never carries a disputed value
    assert SUMMARY_OLD not in json.dumps(out) and SUMMARY_NEW not in json.dumps(out)
    assert "B1" not in json.dumps(out)


@pytest.mark.asyncio
@pytest.mark.parametrize("args", DOORS, ids=["file", "paste"])
async def test_an_import_without_disputes_says_none_wait(args):
    out = await _import(args, [])
    assert out["merge_conflicts"] == 0
    assert out["merge_conflicts_waiting"] == []
    assert out["merge_conflicts_next_step"] is None


def test_the_guide_names_the_summary_case_and_the_new_fields():
    from applire.mcp.server import _load_guide

    guide = _load_guide()
    assert "merge_conflicts_waiting" in guide and "merge_conflicts_next_step" in guide
    assert "profile summary differs" in guide

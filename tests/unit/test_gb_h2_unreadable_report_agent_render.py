# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (holds, round 2), as amended by ADR-107 (DL-1): the agent render
door names a document whose stored truthfulness report cannot be read as an open point,
like every other door, and serves it all the same.

``render_document`` persists the agent's row and its audit; when the stored report
does not validate, the envelope carries the open point ("not re-checked") and its
basis beside the inline Word file and the html link, and ``decide_open_points``
with that basis records the answer. The other doors are in
``test_gb_h2_unreadable_report_holds.py``. Personas are synthetic.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from applire.services import review_signals  # noqa: E402
from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse: the door signs its links
from test_c_d2_agent_holds import _letter_patches, _render_cv  # noqa: E402
from test_mcp_render_document import AGENT_LETTER_CONTENT, _db_cm, db, seeded  # noqa: E402,F401
from test_sorbet_l_letter_open_points import _claim, _truth  # noqa: E402

#: A stored report this schema cannot read: a verdict value it does not know.
UNREADABLE = _truth(_claim("Led a team of 12 engineers.", "grounded"))
UNREADABLE["claims"][0]["verdict"]["verdict"] = "doubtful"


async def _render(seeded, kind):  # noqa: F811
    from applire.mcp.server import render_document

    if kind == "cv":
        return await _render_cv(seeded, UNREADABLE)
    p1, p2, p3, p4 = _letter_patches(seeded["db"], UNREADABLE)
    with p1, p2, p3, p4:
        return await render_document(
            document_kind="cover_letter", content=dict(AGENT_LETTER_CONTENT),
            job_id=str(seeded["job_id"]), format="docx",
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
async def test_the_agent_render_door_names_a_document_whose_stored_report_cannot_be_read_and_serves_it(seeded, kind):  # noqa: F811
    from applire.mcp.server import decide_open_points

    result = await _render(seeded, kind)
    assert result["docx_base64"] and result["html_url"]
    op = result["open_points"]
    assert op["count"] == 1 and op["decided"] is False and len(op["basis"]) == 16
    assert op["tell_person_before_sending"] is True
    assert [f["key"] for f in op["findings"]] == ["audit.not_rechecked"]

    ids = {"cv_id": result["document_id"]} if kind == "cv" else {"cover_letter_id": result["document_id"]}
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])):
        out = await decide_open_points(keep=True, basis=op["basis"], **ids)
    assert out["open_points"]["decided"] is True

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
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

"""ADR-107 (DL-1): every agent answer that carries a document's link carries the
``open_points`` envelope beside it. The flow summary's ``cv_summary.pdf_url`` is such a
link — the adversarial pass on the dl-1 stack got a signed CV link from
``get_flow_state`` with no envelope while ``get_cv_status`` on the same CV said
``tell_person_before_sending: true``. One named test per door that serves the flow
summary: ``start_flow``, ``advance_flow``, ``get_flow_state``, ``flow://``."""
import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

ENVELOPE = {"count": 2, "decided": False, "basis": "b" * 16, "findings": [],
            "audit_pending": False, "tell_person_before_sending": True}


def _db():
    session = AsyncMock()
    session.get = AsyncMock(return_value=MagicMock(name="GeneratedCV"))
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm, session


def _flow_result(cv_id):
    m = MagicMock()
    m.model_dump.return_value = {
        "flow_id": str(uuid.uuid4()), "current_step": "complete",
        "cv_summary": {"cv_id": str(cv_id), "pdf_url": f"http://localhost/api/cv/{cv_id}/pdf",
                       "expires_at": "2027-03-07T00:00:00+00:00"},
        "cover_letter_summary": None,
    }
    return m


def _patches(cm, result):
    return (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch("applire.mcp.server._owned", AsyncMock(return_value=MagicMock())),
        patch("applire.mcp.server._open_points_envelope", return_value=dict(ENVELOPE)),
        patch("applire.mcp.server.flow_svc.get_flow_state", AsyncMock(return_value=result)),
        patch("applire.mcp.server.flow_svc.advance_flow", AsyncMock(return_value=result)),
        patch("applire.mcp.server.flow_svc.create_flow", AsyncMock(return_value=result)),
    )


async def _call(door, cv_id):
    from applire.mcp import server

    cm, session = _db()
    p = _patches(cm, _flow_result(cv_id))
    with p[0], p[1], p[2], p[3], p[4], p[5], p[6], \
            patch("applire.mcp.server._acting_user", return_value=MagicMock(id=uuid.uuid4())), \
            patch("applire.mcp.server._sign_document_urls", side_effect=lambda payload, user: payload):
        fid = str(uuid.uuid4())
        if door == "start_flow":
            out = await server.start_flow()
        elif door == "advance_flow":
            out = await server.advance_flow(flow_id=fid, step="complete")
        elif door == "get_flow_state":
            out = await server.get_flow_state(flow_id=fid)
        else:
            out = json.loads(await server.resource_flow(flow_id=fid))
    return out, session


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["start_flow", "advance_flow", "get_flow_state", "flow_resource"])
async def test_the_flow_summary_carries_the_cv_open_points_beside_its_link(door):
    cv_id = uuid.uuid4()
    out, session = await _call(door, cv_id)
    summary = out["cv_summary"]
    assert summary["pdf_url"].endswith(f"/api/cv/{cv_id}/pdf")
    assert summary["open_points"]["tell_person_before_sending"] is True
    assert summary["open_points"]["count"] == 2
    # the envelope is read off THIS summary's CV
    assert session.get.await_args.args[1] == cv_id


@pytest.mark.asyncio
async def test_a_flow_without_a_cv_link_gets_no_envelope():
    from applire.mcp.server import _flow_with_open_points

    _, session = _db()
    payload = {"cv_summary": None, "cover_letter_summary": {"cover_letter_id": str(uuid.uuid4())}}
    assert await _flow_with_open_points(session, payload) == payload
    session.get.assert_not_awaited()

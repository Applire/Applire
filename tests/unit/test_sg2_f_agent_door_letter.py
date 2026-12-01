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

"""Sorbet SG2-F — the agent door on a held LETTER (the document the gate set's two
doors disagreed on): the status tool names each open point with its text, and
``take_out_point`` takes a statement out exactly as the web card's "Entfernen" does,
through ``mcp.call_tool`` (input schema, identity wrapper, result marking). The removal
rewrite is a double; no provider call, no Docker. Synthetic persona."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse
from test_sorbet_l_letter_open_points import (  # noqa: E402,F401
    MISPLACED, UNBACKED, _db_cm, _held_basis, client, db, red_letter,
)


def _removing(line):
    seen: list = []

    async def rewrite(kind_, record_, section_id, text, forms, provider, *, language, figures_only=False, **kw):
        from applire.services.review_rewrite import RemovalRewrite

        seen.append((kind_, section_id, text))
        return RemovalRewrite(section_id, text, text.replace(line, "").strip(), True, 1)

    return rewrite, seen


class _NoModel:
    """Every model call fails at once: the re-audit after a take-out stays hermetic."""

    def __getattr__(self, name):
        async def refuse(*a, **k):
            raise RuntimeError("no model in this test")

        return refuse


async def _call(db, name, args, rewrite=None):  # noqa: F811
    from applire.mcp.server import mcp
    from applire.services import review_actions as ra

    patches = [patch("applire.mcp.server.get_db", return_value=_db_cm(db)),
               patch("applire.mcp.server.get_provider", return_value=_NoModel()),
               patch("applire.services.cover_letter.get_provider", return_value=_NoModel()),
               patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v)]
    if rewrite is not None:
        patches.append(patch.object(ra, "_rewriter", return_value=rewrite))
    for p in patches:
        p.start()
    try:
        out = await mcp.call_tool(name, args)
    finally:
        for p in reversed(patches):
            p.stop()
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


@pytest.mark.asyncio
async def test_letter_status_names_each_held_statement_with_its_text(db, red_letter):  # noqa: F811
    out = await _call(db, "get_cover_letter_status", {"cover_letter_id": str(red_letter.id)})
    op = out["open_points"]
    assert op["count"] == 2 and op["decided"] is False and op["basis"] == _held_basis(red_letter)
    assert sorted(f["text"] for f in op["findings"]) == sorted([MISPLACED, UNBACKED])
    assert all(f["point"] is True and f["plain"] for f in op["findings"])
    assert {"open_points.findings[].text", "open_points.findings[].plain"} <= set(out["untrusted_content"]["fields"])


@pytest.mark.asyncio
async def test_letter_take_out_of_a_held_statement_through_the_agent_door(db, red_letter):  # noqa: F811
    rewrite, seen = _removing(MISPLACED)
    out = await _call(db, "take_out_point",
                      {"cover_letter_id": str(red_letter.id), "text": MISPLACED}, rewrite=rewrite)
    assert out["cover_letter_id"] == str(red_letter.id) and out["taken_out"] is True
    assert seen and seen[0][0] == "cover_letter"
    (change,) = out["changes"]
    assert MISPLACED in change["before"] and MISPLACED not in change["after"]
    assert out["untrusted_content"]["kind"] == "generated_document"
    await db.refresh(red_letter)
    decisions = (red_letter.review_state or {}).get("decisions") or []
    assert any(d.get("action") == "taken_out" for d in decisions), decisions


@pytest.mark.asyncio
async def test_letter_take_out_refuses_a_text_that_is_no_open_point(db, red_letter):  # noqa: F811
    from mcp.server.fastmcp.exceptions import ToolError

    rewrite, seen = _removing(MISPLACED)
    with pytest.raises(ToolError) as exc:
        await _call(db, "take_out_point",
                    {"cover_letter_id": str(red_letter.id), "text": "Mit freundlichen Grüßen"}, rewrite=rewrite)
    assert "No open point with that text" in str(exc.value) and seen == []


@pytest.mark.asyncio
async def test_letter_decision_marks_the_point_text_as_document_content(db, red_letter):  # noqa: F811
    out = await _call(db, "decide_open_points", {"cover_letter_id": str(red_letter.id), "keep": True,
                                                 "basis": _held_basis(red_letter)})
    assert out["open_points"]["decided"] is True and len(out["open_points"]["findings"]) == 2
    assert out["untrusted_content"]["kind"] == "generated_document"
    assert out["untrusted_content"]["fields"] == ["open_points.findings[].text", "open_points.findings[].plain"]


# ── Sorbet F-8: the agent reads the re-check of a saved edit like the web does ──


@pytest.mark.asyncio
async def test_the_letter_report_tool_says_pending_while_a_saved_edit_is_rechecked(db, red_letter):  # noqa: F811
    from applire.services import audit_state

    out = await _call(db, "get_cover_letter_ats_report", {"cover_letter_id": str(red_letter.id)})
    assert out["audit_pending"] is False
    red_letter.section_overrides = {"body": "unchanged"}
    audit_state.mark_pending(red_letter)
    await db.commit()
    out = await _call(db, "get_cover_letter_ats_report", {"cover_letter_id": str(red_letter.id)})
    assert out["audit_pending"] is True

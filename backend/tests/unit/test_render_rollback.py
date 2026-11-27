# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A failed or cancelled render leaves no open transaction (GB-2b)."""

from __future__ import annotations

import asyncio

import pytest

from applire.services.render_slots import rollback_quietly


class _Db:
    def __init__(self, *, rollback_hangs=False, rollback_raises=False):
        self.rollback_hangs, self.rollback_raises = rollback_hangs, rollback_raises
        self.rolled = self.invalidated = 0

    async def rollback(self):
        if self.rollback_hangs:
            await asyncio.Future()
        if self.rollback_raises:
            raise RuntimeError("connection lost")
        self.rolled += 1

    async def invalidate(self):
        self.invalidated += 1


@pytest.mark.asyncio
async def test_a_healthy_session_is_rolled_back():
    db = _Db()
    await rollback_quietly(db)
    assert (db.rolled, db.invalidated) == (1, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("kw", [{"rollback_hangs": True}, {"rollback_raises": True}])
async def test_a_rollback_that_fails_or_hangs_discards_the_connection(kw):
    db = _Db(**kw)
    await asyncio.wait_for(rollback_quietly(db, seconds=0.2), 3)
    assert db.invalidated == 1


@pytest.mark.xfail(
    strict=True,
    reason="lands with the agent door change (gate-blockers h/patches/03, mcp/server.py); remove this marker then",
)
@pytest.mark.asyncio
async def test_the_agent_render_document_rolls_back_when_the_render_fails(monkeypatch):
    """The MCP door: a render that raises (a PDF render over its limit) rolls the
    session back before the error is mapped."""
    import inspect

    from applire.mcp import server

    src = inspect.getsource(server.render_document)
    assert src.count("await rollback_quietly(db)") >= 3
    assert "except asyncio.CancelledError" in src

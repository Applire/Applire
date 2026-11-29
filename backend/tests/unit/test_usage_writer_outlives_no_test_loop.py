# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The usage writer never outlives the event loop of the test that started it
(Sorbet gate-blockers, the backend-tree hang at ``test_adv_admin_b2`` sound 3).

``usage._ensure_writer`` starts ONE process-wide writer task on the loop of
whoever records a call. In production that is the server's one loop, and the
lifespan drains it. pytest-asyncio 0.25 gives every test its own loop and closes
it WITHOUT cancelling the tasks still on it. A writer left mid-write by a test
(``test_adr096_doors`` makes real provider calls through the real sink) then
finishes its aiosqlite call after the loop is closed: aiosqlite's worker thread
raises ``RuntimeError: Event loop is closed`` and dies, and the process-wide
in-memory engine (``StaticPool``: one connection for the whole run) is dead. The
next await on it — the ``InstanceSettingsPin`` refresh of the next real-app
request — never returns: the tree hung at 31 % on about one run in three.

(When the call was the engine's first connect, SQLAlchemy's first-connect
``asyncio.Lock`` stays held by the abandoned task instead: the same hang.)

This test closes a loop exactly as pytest-asyncio does (``shutdown_asyncgens``,
then ``close``), from the policy the unit tier gives pytest-asyncio
(``tests/support/usage_writer_loop.py``), with a writer still inside a slow call
on an engine of the same shape, and requires the engine to answer afterwards.
"""

from __future__ import annotations

import asyncio
import threading

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from applire.providers.llm import usage

#: Long enough to outlast the loop's close by far; the call is in flight then.
_SLOW = text(
    "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r WHERE x < 1500000) "
    "SELECT count(*) FROM r"
)


def _answers_within(engine, seconds: float):
    """``SELECT 1`` on ``engine`` from a fresh loop in a side thread; ``None``
    when it has not answered within ``seconds`` (a dead aiosqlite thread never
    does, and the side thread keeps the hang out of this process's main loop)."""
    out: dict = {}

    def run() -> None:
        async def query():
            async with engine.connect() as conn:
                return (await conn.execute(text("SELECT 1"))).scalar()

        out["value"] = asyncio.run(query())

    side = threading.Thread(target=run, daemon=True)
    side.start()
    side.join(seconds)
    return out.get("value")


def test_a_writer_mid_write_at_the_test_loops_close_leaves_the_engine_alive(event_loop_policy, monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")  # StaticPool, as the app's
    started = threading.Event()

    async def slow_write(rows):
        started.set()
        async with engine.connect() as conn:
            await conn.execute(_SLOW)

    monkeypatch.setattr(usage, "_write_rows", slow_write)
    monkeypatch.setattr(usage, "_autostart", True)
    usage.reset_sink_state()
    loop = event_loop_policy.new_event_loop()
    try:
        async def the_test():
            await usage._persist({"provider": "mock", "stage": "test", "total_tokens": 1})
            for _ in range(100):  # until the writer is inside its call
                if started.is_set():
                    break
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.05)

        loop.run_until_complete(the_test())
        writer = usage._writer
        assert writer is not None and not writer.done(), "the scenario needs a writer mid-write"
    finally:
        # pytest-asyncio 0.25's teardown of a function loop, verbatim.
        try:
            loop.run_until_complete(loop.shutdown_asyncgens())
        finally:
            loop.close()
    try:
        assert _answers_within(engine, 15) == 1, (
            "the engine no longer answers: the writer was abandoned inside its call when the "
            "loop closed (aiosqlite's worker thread died on the closed loop, or the first-connect "
            "lock stays held)"
        )
    finally:
        usage.reset_sink_state()

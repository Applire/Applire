# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The usage writer ends with the test loop that started it (Sorbet gate-blockers,
the backend-tree hang at ``test_adv_admin_b2`` sound 3).

``usage._ensure_writer`` starts ONE process-wide writer task on the loop of the
caller that records a provider call. In production that is the server's one
loop, and the lifespan drains the writer before ``asyncio.run`` cancels what is
left. pytest-asyncio 0.25 gives every test its own loop and closes it with
``shutdown_asyncgens`` + ``close`` only: a task still on it is never cancelled,
never resumed, its ``finally`` never runs.

A test that records a call through the real sink against the unit tier's
process-wide in-memory engine (``StaticPool``: ONE aiosqlite connection for the
whole run) can end while the writer is inside a database call. Two ways the
next await on that engine then never returns:

* the call finishes after the loop is closed: aiosqlite's worker thread raises
  ``RuntimeError: Event loop is closed`` and dies, the shared connection with it;
* the call was the engine's first connect: SQLAlchemy's first-connect
  ``asyncio.Lock`` stays held by the abandoned task.

The next real-app request's ``InstanceSettingsPin`` refresh then hangs (about one
run in three of the backend tree at 31 %). The unit tier's loops therefore end
the writer the way ``asyncio.run`` would: cancelled and awaited on its own loop
before the loop closes, so its database call completes and its session closes
while the loop still runs callbacks.

The pinned pytest-asyncio (1.3.0, ``requirements-dev.txt``) runs each test on an
``asyncio.Runner``, which already cancels and awaits every task before closing;
there this loop finds no writer left and changes nothing. The hang needs an older
pytest-asyncio (0.25.2 on the dev VM) AND the in-memory SQLite default URL; CI
runs the backend tree after the root conftest has named an asyncpg URL.
"""

from __future__ import annotations

import asyncio


def _is_usage_writer(task: asyncio.Task) -> bool:
    from applire.providers.llm import usage

    coro = task.get_coro()
    return getattr(coro, "cr_code", None) is usage._run_writer.__code__


def end_usage_writers(loop: asyncio.AbstractEventLoop) -> int:
    """Cancel and await every usage writer still pending on ``loop`` (which must
    be open and not running). Returns how many were ended. Matching on the
    coroutine, not ``usage._writer``, also ends a writer that
    ``usage.reset_sink_state()`` forgot while it was still running."""
    writers = [t for t in asyncio.all_tasks(loop) if not t.done() and _is_usage_writer(t)]
    for task in writers:
        task.cancel()
    if writers:
        loop.run_until_complete(asyncio.gather(*writers, return_exceptions=True))
    return len(writers)


class _UsageWriterEndingLoop(asyncio.SelectorEventLoop):
    def close(self) -> None:
        if not self.is_closed() and not self.is_running():
            end_usage_writers(self)
        super().close()


class UsageWriterEndingPolicy(asyncio.DefaultEventLoopPolicy):
    """The unit tier's event-loop policy: the default loop, whose ``close`` first
    ends a usage writer left on it."""

    def new_event_loop(self) -> asyncio.AbstractEventLoop:
        return _UsageWriterEndingLoop()

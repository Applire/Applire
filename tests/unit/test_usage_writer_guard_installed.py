# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""``tests/unit`` runs on the loop guard that ends a leftover usage writer.

What the guard does is tested in
``backend/tests/unit/test_usage_writer_outlives_no_test_loop.py``. This tree had no such
guard until 2026-12-26 and hung in ``test_cross_user_isolation.py``.
"""
import asyncio

import pytest

from applire.providers.llm import usage


@pytest.mark.asyncio
async def test_this_trees_loops_end_a_leftover_usage_writer():
    from tests.support.usage_writer_loop import _UsageWriterEndingLoop

    assert isinstance(asyncio.get_running_loop(), _UsageWriterEndingLoop)


def test_a_writer_left_behind_is_cancelled_when_the_loop_closes(event_loop_policy, monkeypatch):
    entered = []

    async def never_done(_seconds):
        entered.append(True)
        await asyncio.Event().wait()

    monkeypatch.setattr(usage, "_sink_disabled", True)
    monkeypatch.setattr(usage, "_cooling", lambda: True)
    monkeypatch.setattr(usage, "_sleep", never_done)
    loop = event_loop_policy.new_event_loop()

    async def start():
        task = asyncio.get_running_loop().create_task(usage._run_writer())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return task

    task = loop.run_until_complete(start())
    assert entered and not task.done()
    loop.close()
    assert task.cancelled()

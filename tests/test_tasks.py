# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Progress has to reach everybody who is watching, and it has to end."""

from __future__ import annotations

import asyncio

from applire.tasks import Task, Tasks


async def test_the_end_is_told_even_if_it_comes_while_someone_is_reading() -> None:
    task = Task()
    seen = []
    async for view in task.follow():
        seen.append(view["state"])
        if len(seen) == 1:  # it ends between two looks
            task.state = "done"
            task.changed()
    assert seen == ["running", "done"]


async def test_several_watchers_all_see_the_end() -> None:
    tasks, go = Tasks(), asyncio.Event()

    async def work(task: Task) -> None:
        await go.wait()
        task.tell("cv", draft=1)

    task = tasks.start(work)

    async def watch() -> str:
        last = ""
        async for view in task.follow():
            last = view["state"]
        return last

    watching = [asyncio.create_task(watch()) for _ in range(4)]
    await asyncio.sleep(0)
    go.set()
    assert await asyncio.wait_for(asyncio.gather(*watching), 3) == ["done"] * 4


async def test_a_crash_is_an_end_too() -> None:
    tasks = Tasks()

    async def work(_: Task) -> None:
        raise RuntimeError("boom")

    task = tasks.start(work)
    views = [view async for view in task.follow()]
    assert (views[-1]["state"], views[-1]["error"]) == ("failed", "internal")

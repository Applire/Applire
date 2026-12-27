# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Work that takes longer than a click: runs in the background, tells its story as it goes."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .llm import LLMError
from .store import new_key

log = logging.getLogger("applire")


@dataclass
class Task:
    id: str = field(default_factory=new_key)
    state: str = "running"  # running, done, failed
    step: str = ""
    live: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    detail: str = ""
    _version: int = 0
    _news: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def tell(self, step: str | None = None, **live: Any) -> None:
        if step is not None:
            self.step = step
        self.live.update(live)
        self.changed()

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "state": self.state,
            "step": self.step,
            "live": self.live,
            "error": self.error,
            "detail": self.detail,
        }

    def changed(self) -> None:
        """Wake everyone who is watching. Each of them compares for themselves what they saw last."""
        self._version += 1
        self._news.set()
        self._news = asyncio.Event()

    async def follow(self) -> AsyncIterator[dict[str, Any]]:
        while True:
            seen, view = self._version, self.view()
            yield view
            if view["state"] != "running":  # what was told, not what may be true by now
                return
            if self._version == seen:
                try:
                    await asyncio.wait_for(self._news.wait(), 15)
                except TimeoutError:
                    continue
            await asyncio.sleep(0.12)  # let bursts of changes arrive together


class Tasks:
    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        self._running: set[asyncio.Task[None]] = set()

    def get(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def start(
        self,
        work: Callable[[Task], Awaitable[None]],
        after: Callable[[Task], None] | None = None,
    ) -> Task:
        task = Task()
        self._tasks[task.id] = task
        while len(self._tasks) > 200:
            self._tasks.pop(next(iter(self._tasks)))

        async def run() -> None:
            try:
                await work(task)
                task.state = "done"
            except LLMError as error:
                log.warning("task failed: %s", error)
                task.state, task.error, task.detail = "failed", error.code, error.detail
            except Exception as error:
                code = getattr(error, "code", "")
                if not isinstance(code, str) or not code:
                    log.exception("task crashed")
                    code = "internal"
                task.state, task.error = "failed", code
                task.detail = getattr(error, "name", "")
            finally:
                if after:
                    after(task)
                task.changed()

        handle = asyncio.create_task(run())
        self._running.add(handle)
        handle.add_done_callback(self._running.discard)
        return task

    async def settle(self) -> None:
        """Wait for everything under way. For tests and for a clean shutdown."""
        while self._running:
            await asyncio.gather(*self._running, return_exceptions=True)

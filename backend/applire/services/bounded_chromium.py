# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A PDF render has a time limit — launch, page and Playwright's own stop (GB-2b).

``async with async_playwright()`` waits, on exit, for the driver process's
reader task to say it has stopped. When the event loop is being torn down (an
``asyncio.run`` ending, an agent's stdio process exiting) that reader task is
cancelled with everything else and never says it: the exit then waits for good,
and the render that sits in it never ends — holding its database transaction,
so the record's row stays locked.

:func:`render_in_page` bounds the whole render (``RENDER_SECONDS``: launch, page,
whatever ``use`` does with it) and, separately, the stop (``STOP_SECONDS``). A
stop that does not finish in time is abandoned and the driver process killed; a
render that does not finish in time ends with :class:`RenderTimedOut`. Either
way the caller's own ``finally`` / exception path runs (the record is marked
failed with the retry, the transaction is rolled back).

The Playwright context manager is passed in by the caller (each PDF module
creates its own ``async_playwright()``), so this module owns the limits and
nothing else about how a document is rendered. It never calls ``page.pdf()``:
that stays in ``pdf_provenance.render_marked_pdf`` (ADR-085).
"""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any, Awaitable, Callable, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: The longest launch + page + render of ONE document. A document renders in
#: seconds (measured p99 well under 30 s with four renders at once); two
#: minutes leaves room for a loaded host and is far below the stale-job reaper's
#: 10 minutes, so a stalled render ends itself long before the reaper looks.
RENDER_SECONDS = 120.0
#: The longest the Playwright stop is waited for. A healthy stop takes well under
#: a second.
STOP_SECONDS = 10.0


class RenderTimedOut(Exception):
    """The PDF render did not finish within its limit. Not a ``TimeoutError``:
    the database-retry code treats that class as "busy, try again"."""


def _kill_driver(cm: Any) -> None:
    """Best effort: end the Playwright driver process of an abandoned stop (its
    browser sees the pipe close and exits with it). Never raises."""
    try:
        proc = cm._connection._transport._proc  # noqa: SLF001 — no public handle exists
        if proc is not None and proc.returncode is None:
            proc.kill()
    except Exception:  # noqa: BLE001
        logger.debug("could not kill the Playwright driver", exc_info=True)


async def _stop(cm: Any, exc_info: tuple, seconds: float) -> None:
    try:
        await asyncio.wait_for(cm.__aexit__(*exc_info), seconds)
    except asyncio.TimeoutError:
        logger.warning("Playwright did not stop within %.0f s; its driver process is killed", seconds)
        _kill_driver(cm)
    except Exception:  # noqa: BLE001 — a failed stop must not replace the render's own outcome
        logger.debug("Playwright stop failed", exc_info=True)


async def render_in_page(
    playwright_cm: Any,
    use: Callable[[Any], Awaitable[T]],
    *,
    render_seconds: float | None = None,
    stop_seconds: float | None = None,
) -> T:
    """Start Chromium through ``playwright_cm`` (``async_playwright()``), open a
    page, ``await use(page)``, close the browser and stop Playwright — the work
    within ``render_seconds``, the stop within ``stop_seconds``."""
    render_limit = RENDER_SECONDS if render_seconds is None else render_seconds
    stop_limit = STOP_SECONDS if stop_seconds is None else stop_seconds
    try:
        try:
            async with asyncio.timeout(render_limit):
                pw = await playwright_cm.__aenter__()
                browser = await pw.chromium.launch()
                page = await browser.new_page()
                result = await use(page)
                await browser.close()
                return result
        except TimeoutError:
            raise RenderTimedOut(f"the PDF render did not finish within {render_limit:.0f} s") from None
    finally:
        await _stop(playwright_cm, sys.exc_info(), stop_limit)

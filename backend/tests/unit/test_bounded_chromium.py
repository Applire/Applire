# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A PDF render has a time limit, Playwright's stop included (GB-2b)."""

from __future__ import annotations

import asyncio
import time

import pytest

from applire.services import bounded_chromium as bc


class _Page:
    pass


class _Browser:
    closed = False

    async def new_page(self):
        return _Page()

    async def close(self):
        self.closed = True


class _Chromium:
    def __init__(self, browser):
        self._browser = browser

    async def launch(self):
        return self._browser


class _PW:
    def __init__(self, browser):
        self.chromium = _Chromium(browser)


class _CM:
    """``async_playwright()`` stand-in. ``stop_hangs``: the exit waits on a
    future nobody resolves (the driver's reader task was cancelled)."""

    def __init__(self, *, stop_hangs=False, enter_hangs=False):
        self.browser = _Browser()
        self.stop_hangs = stop_hangs
        self.enter_hangs = enter_hangs
        self.exited = 0
        self._connection = None

    async def __aenter__(self):
        if self.enter_hangs:
            await asyncio.Future()
        return _PW(self.browser)

    async def __aexit__(self, *args):
        self.exited += 1
        if self.stop_hangs:
            await asyncio.Future()


@pytest.mark.asyncio
async def test_a_normal_render_returns_and_stops_playwright():
    cm = _CM()

    async def use(page):
        return b"%PDF"

    assert await bc.render_in_page(cm, use) == b"%PDF"
    assert cm.exited == 1 and cm.browser.closed


@pytest.mark.asyncio
async def test_a_render_over_its_limit_ends_with_render_timed_out_and_still_stops_playwright():
    cm = _CM()

    async def use(page):
        await asyncio.sleep(60)

    t0 = time.monotonic()
    with pytest.raises(bc.RenderTimedOut):
        await bc.render_in_page(cm, use, render_seconds=0.2, stop_seconds=1)
    assert time.monotonic() - t0 < 3
    assert cm.exited == 1


@pytest.mark.asyncio
async def test_a_launch_that_never_finishes_is_inside_the_limit():
    cm = _CM(enter_hangs=True)

    async def use(page):
        return b""

    with pytest.raises(bc.RenderTimedOut):
        await bc.render_in_page(cm, use, render_seconds=0.2, stop_seconds=1)


@pytest.mark.asyncio
async def test_a_stop_that_never_finishes_is_abandoned_after_its_limit():
    cm = _CM(stop_hangs=True)

    async def use(page):
        return b"%PDF"

    t0 = time.monotonic()
    assert await bc.render_in_page(cm, use, render_seconds=5, stop_seconds=0.3) == b"%PDF"
    assert 0.25 < time.monotonic() - t0 < 3


@pytest.mark.asyncio
async def test_a_cancelled_render_in_a_hanging_stop_ends_after_the_stop_limit():
    """The teardown case: the render is cancelled, its Playwright exit never
    completes — the render still ends (cancelled), within the stop limit."""
    cm = _CM(stop_hangs=True)

    async def use(page):
        await asyncio.sleep(60)

    task = asyncio.create_task(bc.render_in_page(cm, use, render_seconds=30, stop_seconds=0.3))
    await asyncio.sleep(0.1)
    task.cancel()
    t0 = time.monotonic()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    assert time.monotonic() - t0 < 2
    assert cm.exited == 1


@pytest.mark.asyncio
async def test_the_renders_own_error_is_not_replaced_by_a_failed_stop():
    class _Bad(_CM):
        async def __aexit__(self, *args):
            raise RuntimeError("stop failed")

    async def use(page):
        raise ValueError("render failed")

    with pytest.raises(ValueError, match="render failed"):
        await bc.render_in_page(_Bad(), use)


def test_the_limits_are_below_the_stale_job_reaper():
    from applire.retention.worker import _STALE_CV_JOB_MINUTES

    assert bc.RENDER_SECONDS + bc.STOP_SECONDS < _STALE_CV_JOB_MINUTES * 60


def test_render_timed_out_is_not_a_timeout_error():
    # the settle/retry code reads TimeoutError as "the database is busy, try again"
    assert not issubclass(bc.RenderTimedOut, TimeoutError)


def test_both_pdf_modules_render_through_the_limit():
    import inspect

    from applire.services import cover_letter_pdf, cv

    assert "render_in_page(async_playwright()" in inspect.getsource(cv._html_to_pdf)
    assert "render_in_page(async_playwright()" in inspect.getsource(cover_letter_pdf.render_pdf)

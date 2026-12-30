# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Is there a newer Applire? Asked once a day and when the settings are opened,
only if the person allowed it.

GitHub learns the address the question comes from, as with every visit to a page, and nothing else.
"""

from __future__ import annotations

import platform
import re
import time

import httpx2
from pydantic import BaseModel, TypeAdapter, ValidationError

from . import __version__
from .store import Store

LATEST = "https://api.github.com/repos/Applire/Applire/releases/latest"  # no pre-releases
RECENT = "https://api.github.com/repos/Applire/Applire/releases?per_page=10"  # with them
PAGES = "https://github.com/Applire/Applire/releases/"
MINUTE, HOUR, DAY = 60, 3600, 24 * 3600


class Asset(BaseModel):
    name: str
    browser_download_url: str


class Release(BaseModel):
    tag_name: str
    html_url: str
    assets: list[Asset] = []


_RELEASES = TypeAdapter(list[Release])


class Update(BaseModel):
    version: str
    url: str


def _number(version: str) -> tuple[int, ...]:
    """v0.50.1-beta is 0.50.1. What is no version counts as older than everything."""
    found = re.match(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(map(int, found.groups())) if found else ()


def _file_for_this_computer(names: list[str]) -> str:
    """The app as it is called in the release, or nothing."""
    system = platform.system()
    if system == "Darwin" and platform.machine() != "arm64":
        return ""  # 0.50.0 was the last app for Macs with an Intel chip
    wanted = {
        "Windows": r"-Windows\.exe$",
        "Darwin": r"-Mac-Apple-Silicon\.dmg$",
    }.get(system)
    return next((n for n in names if wanted and re.search(wanted, n)), "")


def offer(release: Release, as_app: bool) -> Update | None:
    """What to show, if this release is newer than what is running."""
    if _number(release.tag_name) <= _number(__version__):
        return None
    files = {a.name: a.browser_download_url for a in release.assets}
    # The files arrive some minutes after the release. Until then its page has to do.
    url = files.get(_file_for_this_computer(list(files)) if as_app else "", release.html_url)
    if not url.startswith(PAGES):
        return None
    return Update(version=release.tag_name.removeprefix("v"), url=url)


def choose(store: Store, updates: str) -> None:
    """off, on, or early for pre-releases as well. A new choice looks at once, not tomorrow."""
    if updates != store.setting("updates"):
        store.set_setting("updates", updates)
        store.set_setting("release", None)


async def newer(
    store: Store, as_app: bool, client: httpx2.AsyncClient | None = None, now: bool = False
) -> Update | None:
    """Never a reason to bother anyone: if GitHub does not answer, there is a next hour.

    now is for somebody who is looking at the version. They should not get yesterday's answer.
    """
    updates = store.setting("updates")
    if updates not in ("on", "early"):
        return None
    seen = store.setting("release") or {}
    if not 0 <= time.time() - seen.get("asked", 0) < (MINUTE if now else DAY):
        seen = {"asked": time.time(), "found": seen.get("found")}
        store.set_setting("release", seen)  # first, so that two open pages ask once
        own = client or httpx2.AsyncClient(timeout=8, headers={"User-Agent": "Applire"})
        try:
            answer = await own.get(RECENT if updates == "early" else LATEST)
            answer.raise_for_status()
            if updates == "early":
                recent = _RELEASES.validate_json(answer.content)
                found = max(recent, key=lambda r: _number(r.tag_name), default=None)
            else:
                found = Release.model_validate_json(answer.content)
            if found and store.setting("updates") == updates:  # not changed in the meantime
                seen["found"] = found.model_dump()
                store.set_setting("release", seen)
        except (httpx2.HTTPError, ValidationError):
            if store.setting("updates") == updates:
                store.set_setting("release", {**seen, "asked": time.time() - DAY + HOUR})
        finally:
            if client is None:
                await own.aclose()
    return offer(Release.model_validate(seen["found"]), as_app) if seen["found"] else None

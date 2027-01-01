# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Looking for a newer version: only when allowed, once a day, and telling nothing."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest

from applire import __version__, update
from applire.store import Store
from applire.update import PAGES, Release, newer, offer

from .conftest import Client

FILES = ["Mac-Apple-Silicon.dmg", "Windows.exe"]


def release(version: str) -> dict[str, Any]:
    return {
        "tag_name": f"v{version}",
        "html_url": f"{PAGES}tag/v{version}",
        "assets": [
            {"name": n, "browser_download_url": f"{PAGES}download/v{version}/{n}"}
            for n in [f"Applire-{f}" for f in FILES] + ["docker-compose.yml"]
        ],
    }


@pytest.fixture
def github() -> tuple[list[httpx2.Request], Callable[[Any], httpx2.AsyncClient]]:
    asked: list[httpx2.Request] = []

    def answering(answer: Any) -> httpx2.AsyncClient:
        def reply(request: httpx2.Request) -> httpx2.Response:
            asked.append(request)
            return (
                httpx2.Response(answer)
                if isinstance(answer, int)
                else httpx2.Response(200, json=answer)
            )

        return httpx2.AsyncClient(transport=httpx2.MockTransport(reply))

    return asked, answering


async def test_nobody_is_asked_without_permission_and_then_once_a_day(
    tmp_path: Path, github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked, answering = github
    store = Store(tmp_path / "applire.db")
    client = answering(release("99.0.1"))
    assert await newer(store, True, client) is None
    store.set_setting("updates", "off")
    assert await newer(store, True, client) is None
    assert not asked

    store.set_setting("updates", "on")
    for _ in range(3):
        found = await newer(store, True, client)
        assert found and found.version == "99.0.1"
    assert len(asked) == 1
    assert not asked[0].content and not asked[0].url.query

    later = update.time.time() + update.DAY + 1
    monkeypatch.setattr(update.time, "time", lambda: later)
    # An answer that makes no sense changes nothing, and neither does none.
    assert await newer(store, True, answering(503)) == found
    # It is asked again after an hour, not on every page until then.
    assert await newer(store, True, answering(release("99.0.2"))) == found
    monkeypatch.setattr(update.time, "time", lambda: later + update.HOUR + 1)
    found = await newer(store, True, answering(release("99.0.2")))
    assert found and found.version == "99.0.2"
    store.close()


async def test_who_opens_the_settings_does_not_get_yesterdays_answer(
    tmp_path: Path, github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked, answering = github
    store = Store(tmp_path / "applire.db")
    assert await newer(store, True, answering(release("99.0.1")), now=True) is None
    assert not asked  # not without permission, not even then

    update.choose(store, "on")
    assert await newer(store, True, answering(release(update.__version__))) is None
    later = update.time.time() + update.MINUTE + 1
    monkeypatch.setattr(update.time, "time", lambda: later)
    new = answering(release("99.0.1"))
    assert await newer(store, True, new) is None
    for _ in range(3):  # the page may ask more than once
        found = await newer(store, True, new, now=True)
        assert found and found.version == "99.0.1"
    assert len(asked) == 2
    assert await newer(store, True, new) == found  # and the start page knows it too
    store.close()


async def test_a_version_shows_up_with_its_file_and_not_before(
    tmp_path: Path, github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked, answering = github
    monkeypatch.setattr(update.platform, "system", lambda: "Windows")
    start = update.time.time()
    clock = [start]
    monkeypatch.setattr(update.time, "time", lambda: clock[0])
    bare = release("99.0.2") | {
        "assets": [],
        "published_at": datetime.fromtimestamp(start - 60, UTC).isoformat(),
    }
    # Somebody who already knows of an earlier version does not lose it meanwhile.
    for known in (None, "99.0.1"):
        clock[0] = start
        store = Store(tmp_path / f"{known}.db")
        store.set_setting("updates", "on")
        if known:
            await newer(store, True, answering(release(known)))
            store.set_setting("release", store.setting("release") | {"asked": 0})
        found = await newer(store, True, answering(bare))
        assert (found and found.version) == known
        before = len(asked)
        clock[0] += 2 * update.MINUTE
        await newer(store, True, answering(release("99.0.2")))
        assert len(asked) == before  # soon, but not with every page
        clock[0] += 4 * update.MINUTE
        found = await newer(store, True, answering(release("99.0.2")))
        assert found and found.url.endswith("/v99.0.2/Applire-Windows.exe")
        clock[0] += update.HOUR
        assert await newer(store, True, answering(503)) == found
        assert len(asked) == before + 1  # and from here on once a day again
        store.close()


async def test_a_file_that_never_comes_is_not_asked_for_all_day(
    tmp_path: Path, github: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked, answering = github
    monkeypatch.setattr(update.platform, "system", lambda: "Windows")
    start = update.time.time()
    clock = [start]
    monkeypatch.setattr(update.time, "time", lambda: clock[0])
    published = datetime.fromtimestamp(start, UTC).isoformat()
    bare = release("99.0.2") | {"assets": [], "published_at": published}
    store = Store(tmp_path / "applire.db")
    update.choose(store, "early")
    client = answering([bare, release("99.0.1")])
    while clock[0] < start + 7 * update.DAY:
        found = await newer(store, True, client)
        assert found and found.version == "99.0.1"  # the newest one that can be had
        clock[0] += update.MINUTE
    assert len(asked) < 20
    store.close()

    # Without an app there is no file to wait for.
    store = Store(tmp_path / "terminal.db")
    update.choose(store, "on")
    found = await newer(store, False, answering(bare))
    assert found and found.url == bare["html_url"]
    store.close()


async def test_pre_releases_only_for_who_wants_them_and_a_new_choice_looks_at_once(
    tmp_path: Path, github: Any
) -> None:
    asked, answering = github
    store = Store(tmp_path / "applire.db")
    update.choose(store, "on")
    found = await newer(store, True, answering(release("99.0.1")))
    assert found and found.version == "99.0.1"

    # Not in order on purpose: an older line can get a release after a newer one.
    recent = [release("0.48.1"), release("99.0.2"), release("99.0.1")]
    update.choose(store, "early")
    found = await newer(store, True, answering(recent))
    assert found and found.version == "99.0.2"
    update.choose(store, "early")  # the same choice again is no reason to ask again
    assert await newer(store, True, answering(recent)) == found
    assert [r.url.path.rsplit("/", 1)[-1] for r in asked] == ["latest", "releases"]

    # Back to full releases: the pre-release is forgotten, even if GitHub does not answer.
    update.choose(store, "on")
    assert await newer(store, True, answering(503)) is None
    store.close()


@pytest.mark.parametrize(
    ("system", "machine", "ending"),
    [
        ("Darwin", "arm64", "Mac-Apple-Silicon.dmg"),
        ("Darwin", "x86_64", "tag/v99.0.1"),
        ("Windows", "AMD64", "Windows.exe"),
        ("Linux", "x86_64", "tag/v99.0.1"),
    ],
)
def test_the_download_fits_the_computer(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, ending: str
) -> None:
    monkeypatch.setattr(update.platform, "system", lambda: system)
    monkeypatch.setattr(update.platform, "machine", lambda: machine)
    new = Release.model_validate(release("99.0.1"))
    found = offer(new, as_app=True)
    assert found and found.url.endswith(ending)
    # Whoever runs it in a container or a terminal reads how on the page of the release.
    page = offer(new, as_app=False)
    assert page and page.url == new.html_url
    # A release is public before its files are. Who needs one waits, for everyone else it is there.
    new.assets = []
    assert offer(new, as_app=True) == (None if ending in FILES else page)
    assert offer(new, as_app=False) == page


def test_only_newer_versions_from_our_own_page_are_offered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(update, "__version__", "0.50.9")
    for old in ("0.50.9", "0.50.8", "0.48.0-beta"):
        assert offer(Release.model_validate(release(old)), True) is None
    assert offer(Release.model_validate(release("0.50.10")), True)
    elsewhere = Release.model_validate(release("0.51.0"))
    elsewhere.html_url, elsewhere.assets = "https://example.org/", []
    assert offer(elsewhere, True) is None


def test_the_answer_is_kept_and_the_language_stays(client: Client) -> None:
    assert client.ok("GET", "/state")["updates"] == ""
    client.ok("PUT", "/settings", json={"ui": "en"})
    client.ok("PUT", "/settings", json={"updates": "off"})
    state = client.ok("GET", "/state")
    assert (state["updates"], state["ui"]) == ("off", "en")
    assert client.ok("GET", "/update") == {"newer": None}
    beta = {p["id"]: p["beta"] for p in state["providers"]}
    assert not beta["mistral"] and beta["ollama"]


@pytest.mark.parametrize("readme", ["README.md", "README.de.md"])
def test_the_readme_installs_this_version(readme: str) -> None:
    text = (Path(__file__).parent.parent / readme).read_text("utf-8")
    assert f"/v{__version__}/applire-{__version__}-py3-none-any.whl" in text

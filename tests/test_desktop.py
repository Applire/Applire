# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The double click: one Applire, however often somebody clicks, and a reason if there is none."""

from __future__ import annotations

import dataclasses
import http.server
import socket
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from applire import desktop
from applire.agent import program
from applire.api import create_app
from applire.config import Config

from .conftest import Client


@pytest.fixture
def port(monkeypatch: pytest.MonkeyPatch) -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        number = free.getsockname()[1]
    monkeypatch.setenv("APPLIRE_PORT", str(number))
    return number


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the person gets to see: the browser at an address, or a message."""
    seen: list[str] = []
    monkeypatch.setattr(desktop, "show", seen.append)
    monkeypatch.setattr(desktop, "tell", seen.append)
    monkeypatch.setattr(desktop, "system_language", lambda: "en")
    return seen


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, port: int) -> Iterator[Config]:
    monkeypatch.setenv("APPLIRE_DATA", str(tmp_path / "home"))
    monkeypatch.delenv("APPLIRE_PASSWORD", raising=False)
    yield Config.from_env()
    desktop.ask_to_quit(port)


def test_only_the_app_can_be_quit_from_its_page(client: Client, config: Config) -> None:
    assert client.ok("GET", "/state")["app"] is False
    assert client.post("/api/quit").status_code == 404
    left: list[bool] = []
    app = Client(create_app(config, leave=lambda: left.append(True)))
    assert app.ok("GET", "/state")["app"] is True
    assert app.post("/api/quit", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert not left
    app.ok("POST", "/quit")
    assert left


def test_a_second_double_click_leads_to_the_same_applire(
    home: Config, port: int, seen: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"http://localhost:{port}"
    assert desktop.open_app(home, port) == 0
    started: list[str] = []
    with monkeypatch.context() as patch:
        patch.setattr(desktop, "start", lambda *_: started.append("again") or "")
        assert desktop.open_app(home, port) == 0
        assert not started
        # After an update the old one makes room for the new one.
        patch.setattr(desktop, "__version__", "99.0")
        assert desktop.open_app(home, port) == 0
        assert started
    assert seen == [url] * 3
    assert desktop.who_answers(port) is None


def test_a_reason_instead_of_silence(home: Config, port: int, seen: list[str]) -> None:
    home.data_dir.mkdir()
    (home.data_dir / "applire.db").write_bytes(b"This is not a database. " * 50)
    assert desktop.open_app(home, port) == 1
    assert "file is not a database" in seen[0]
    assert str(home.data_dir) in seen[0]


def test_somebody_else_on_the_port(home: Config, port: int, seen: list[str]) -> None:
    other = http.server.HTTPServer(("127.0.0.1", port), http.server.BaseHTTPRequestHandler)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    assert desktop.open_app(home, port) == 1
    assert str(port) in seen[0]
    assert not seen[0].startswith("http")
    other.shutdown()
    other.server_close()


def test_an_applire_with_other_data_is_not_ours(config: Config, tmp_path: Path) -> None:
    there = Client(create_app(config)).ok("GET", "/state")
    assert desktop.is_ours(there, config)
    assert not desktop.is_ours(there, Config(tmp_path / "elsewhere"))
    assert not desktop.is_ours({}, config)
    locked = dataclasses.replace(config, password="ein langes Passwort")
    assert not desktop.is_ours(there, locked)
    assert desktop.is_ours(Client(create_app(locked)).ok("GET", "/state"), locked)


def test_agents_get_a_program_they_can_find(
    client: Client, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = f"/people/{client.with_profile()}/agents"
    shown = Path(client.ok("POST", path, json={"name": "a"})["program"])
    assert shown.is_absolute()
    assert shown.exists()

    # A server's own path would mislead: the agent runs on another computer.
    locked = dataclasses.replace(config, password="ein langes Passwort")
    server = Client(create_app(locked))
    server.ok("POST", "/login", json={"password": locked.password})
    assert server.ok("POST", path, json={"name": "b"})["program"] == ""

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        sys, "executable", "/private/var/folders/x/AppTranslocation/y/d/Applire.app"
    )
    assert program() == "/Applications/Applire.app/Contents/MacOS/Applire"

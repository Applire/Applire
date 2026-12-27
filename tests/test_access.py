# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who gets in."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from applire.api import create_app
from applire.config import Config
from applire.llm import LLMError

from .conftest import Client, Script

PASSWORD = "ein langes Passwort"


@pytest.fixture
def locked(config: Config) -> Client:
    return Client(
        create_app(dataclasses.replace(config, password=PASSWORD)),
        base_url="https://cv.example.org",
    )


def test_without_a_password_only_this_computer_gets_in(config: Config) -> None:
    app = create_app(config)
    assert Client(app, base_url="http://localhost:8484").get("/api/state").status_code == 200
    assert Client(app, base_url="http://127.0.0.1:8484").get("/api/state").status_code == 200
    outside = Client(app, base_url="http://192.168.1.20:8484").get("/api/state")
    assert (outside.status_code, outside.json()["error"]) == (403, "local_only")
    # A page that points its own name at this computer is not this computer.
    assert Client(app, base_url="http://rebind.example.org").get("/api/people/x").status_code == 403


def test_the_password_opens_and_signing_out_closes(locked: Client) -> None:
    assert locked.ok("GET", "/state") == {
        "version": locked.ok("GET", "/state")["version"],
        "ui": "",
        "password": True,
        "inside": False,
    }
    assert locked.post("/api/people", json={"name": ""}).status_code == 401
    assert locked.post("/api/login", json={"password": "falsch"}).status_code == 401
    signed = locked.post("/api/login", json={"password": PASSWORD})
    cookie = signed.headers["set-cookie"]
    assert all(x in cookie for x in ("HttpOnly", "Secure", "SameSite=strict"))
    assert locked.ok("GET", "/state")["inside"] is True
    locked.ok("POST", "/logout")
    assert locked.ok("GET", "/state")["inside"] is False


def test_a_new_password_ends_old_sessions(config: Config) -> None:
    with Client(
        create_app(dataclasses.replace(config, password=PASSWORD)), base_url="https://a.example"
    ) as first:
        first.ok("POST", "/login", json={"password": PASSWORD})
        cookies = dict(first.cookies)
    second = Client(
        create_app(dataclasses.replace(config, password="ein anderes Passwort")),
        base_url="https://a.example",
        cookies=cookies,
    )
    assert second.ok("GET", "/state")["inside"] is False


@pytest.mark.parametrize(
    "headers",
    [
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
        {"origin": "https://evil.example"},
    ],
)
def test_other_pages_cannot_press_our_buttons(client: Client, headers: dict[str, str]) -> None:
    assert client.post("/api/people", json={"name": ""}, headers=headers).status_code == 403
    assert (
        client.post(
            "/api/people", json={"name": ""}, headers={"sec-fetch-site": "same-origin"}
        ).status_code
        == 200
    )


def test_every_answer_is_guarded(client: Client) -> None:
    headers = client.get("/api/state").headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"


def test_keys_never_leave_the_server(tmp_path: Path, llm: Script) -> None:
    client = Client(create_app(Config(tmp_path)))
    client.ok(
        "PUT", "/llm", json={"provider": "openai", "key": "sk-secret", "model": "m", "base_url": ""}
    )
    assert "sk-secret" not in client.get("/api/state").text
    # The same provider keeps its key. Another address does not get it.
    client.ok("PUT", "/llm", json={"provider": "openai", "key": "", "model": "n", "base_url": ""})
    applire = client.app.state.applire  # type: ignore[attr-defined]
    assert applire.llm_settings()["key"] == "sk-secret"
    client.ok(
        "PUT",
        "/llm",
        json={"provider": "custom", "key": "", "model": "n", "base_url": "https://evil.example"},
    )
    assert applire.llm_settings()["key"] == ""


def test_a_model_that_cannot_write_is_not_accepted(tmp_path: Path, llm: Script) -> None:
    client = Client(create_app(Config(tmp_path)))
    choice = {
        "provider": "requesty",
        "key": "k",
        "model": "azure/decision-1@francecentral",
        "base_url": "",
    }
    before = client.app.state.applire.llm_settings()  # type: ignore[attr-defined]
    for reply, code in (
        ({"sentence": "1"}, "unfit"), (LLMError("invalid"), "unfit"), (LLMError("rejected"), "unfit"),
        (LLMError("key"), "key"),
    ):  # fmt: skip
        llm.replies["try"] = reply
        answer = client.put("/api/llm", json=choice)
        assert answer.status_code >= 400
        assert code in answer.text
        assert client.app.state.applire.llm_settings() == before  # type: ignore[attr-defined]

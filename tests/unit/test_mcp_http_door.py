# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The remote agent door: Streamable HTTP at ``/mcp`` (ADR-106, #864).

Driven through the real backend app (``applire.main.app``, every middleware) with
the door's lifespan part (``mcp/http.serving``) running against an in-memory
database: the guard, the start conditions, the host/origin allow-list, the
per-user limit, the fail-closed wrapper and the access-log route.
"""

from __future__ import annotations

import contextlib
import json
import logging
import uuid
from datetime import datetime, timezone

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from applire import ownership
from applire.auth.tokens import create_token, revoke_token
from applire.db.session import Base
from applire.mcp import http as door_http
from applire.mcp import identity
from applire.models.user import User
from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse

pytestmark = pytest.mark.no_owner_context

BASE = "https://applire.test"
HEADERS = {"content-type": "application/json", "accept": "application/json, text/event-stream"}


def _rpc(method: str, params: dict | None = None, rid: int = 1) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})


@pytest_asyncio.fixture
async def db(monkeypatch):
    import applire.mcp.deps as deps
    import applire.mcp.server as server
    import applire.models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://")
    with ownership.unscoped("tooling"):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    @contextlib.asynccontextmanager
    async def _db():
        async with maker() as s:
            yield s

    monkeypatch.setattr(server, "get_db", _db)
    monkeypatch.setattr(deps, "get_db", _db)
    from applire.services import instance_settings

    monkeypatch.setattr(instance_settings, "_session_factory", lambda: maker)
    previous = identity.bound()
    identity.bind(None)
    door_http.auth_throttle.clear()
    try:
        yield maker
    finally:
        identity.bind(previous)
        door_http.auth_throttle.clear()
        await engine.dispose()


def _configure(monkeypatch, *, enabled=True, base=BASE):
    from applire.config import settings

    monkeypatch.setattr(settings, "mcp_http_enabled", enabled)
    if base is not None:
        monkeypatch.setattr(settings, "applire_base_url", base)


@contextlib.asynccontextmanager
async def _served():
    """Run ``serving()`` in a task of its own, as the backend's lifespan does
    (requests then come from other tasks, exactly like uvicorn's)."""
    import asyncio

    ready: asyncio.Future = asyncio.get_running_loop().create_future()
    stop = asyncio.Event()

    async def lifespan():
        async with door_http.serving() as current:
            ready.set_result(current)
            await stop.wait()

    task = asyncio.create_task(lifespan())
    try:
        yield await ready
    finally:
        stop.set()
        await task


@pytest_asyncio.fixture
async def client(db, monkeypatch):
    """The door ON, served by the real app."""
    from applire.main import app

    _configure(monkeypatch)
    async with _served() as current:
        assert current.state == "on"
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=BASE) as c:
            yield c
    assert identity.network_door_serving() is False


async def _person(maker, **cols) -> User:
    async with maker() as s:
        user = User(id=uuid.uuid4(), email=f"p-{uuid.uuid4().hex[:8]}@example.org", role="user")
        user.link_epoch = 0
        for k, v in cols.items():
            setattr(user, k, v)
        s.add(user)
        await s.commit()
        return user


async def _token(maker, user, scope="agent") -> tuple[uuid.UUID, str]:
    async with maker() as s:
        row, raw = await create_token(s, user_id=user.id, scope=scope, name="t")
        await s.commit()
        return row.id, raw


def _auth(raw: str) -> dict:
    return {**HEADERS, "authorization": f"Bearer {raw}"}


# ---------------------------------------------------------------------------
# A valid agent token reaches the same tools (cl. 1, 3)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_valid_agent_token_lists_every_tool_of_the_one_registry(client, db):
    from applire.mcp.server import mcp

    user = await _person(db)
    _id, raw = await _token(db, user)
    r = await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/json")  # json_response=True
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert names == {t.name for t in await mcp.list_tools()}


@pytest.mark.asyncio
async def test_initialize_answers_without_a_server_side_session(client, db):
    user = await _person(db)
    _id, raw = await _token(db, user)
    params = {"protocolVersion": "2025-06-18", "capabilities": {},
              "clientInfo": {"name": "test", "version": "1"}}
    r = await client.post("/mcp", content=_rpc("initialize", params), headers=_auth(raw))
    assert r.status_code == 200, r.text
    assert r.json()["result"]["serverInfo"]["name"] == "Applire"
    assert "mcp-session-id" not in r.headers  # stateless_http=True


@pytest.mark.asyncio
async def test_a_tool_call_acts_as_the_tokens_owner_and_only_them(client, db, monkeypatch):
    seen: list[uuid.UUID] = []
    real = ownership.set_owner

    def spy(user_id):
        seen.append(user_id)
        return real(user_id)

    monkeypatch.setattr(ownership, "set_owner", spy)
    alice, bob = await _person(db), await _person(db)
    _a, raw_a = await _token(db, alice)
    _b, raw_b = await _token(db, bob)
    for raw in (raw_a, raw_b):
        r = await client.post("/mcp", content=_rpc("tools/call", {"name": "list_applications", "arguments": {}}),
                              headers=_auth(raw))
        assert r.status_code == 200, r.text
        assert r.json()["result"]["isError"] is False, r.text
    assert seen == [alice.id, bob.id]
    assert door_http._inflight == {}  # every slot given back


@pytest.mark.asyncio
async def test_the_guard_resolves_the_token_once_per_request(client, db, monkeypatch):
    import applire.auth.tokens as tokens

    calls = []
    real = tokens.resolve_agent_token

    async def counting(s, raw):
        calls.append(raw)
        return await real(s, raw)

    monkeypatch.setattr(tokens, "resolve_agent_token", counting)
    monkeypatch.setattr(identity, "revalidate", _forbidden_revalidate)
    user = await _person(db)
    _id, raw = await _token(db, user)
    r = await client.post("/mcp", content=_rpc("tools/call", {"name": "get_guide", "arguments": {}}),
                          headers=_auth(raw))
    assert r.status_code == 200 and r.json()["result"]["isError"] is False, r.text
    assert calls == [raw]


async def _forbidden_revalidate(db):  # noqa: ARG001
    raise AssertionError("the network door must not re-resolve through the process binding")


# ---------------------------------------------------------------------------
# Refusals: 401 + WWW-Authenticate before the SDK sees the request (cl. 3)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    ["missing", "malformed", "not_bearer", "two_headers", "query_token", "cookie_only",
     "api_scope", "probe_scope", "unknown", "revoked", "disabled", "deleted"],
)
async def test_every_refusal_is_401_with_the_bearer_challenge(client, db, monkeypatch, case):
    sdk_calls = []
    manager = door_http._manager
    real_handle = manager.handle_request

    async def spy(scope, receive, send):
        sdk_calls.append(scope["path"])
        await real_handle(scope, receive, send)

    monkeypatch.setattr(manager, "handle_request", spy)
    user = await _person(db)
    token_id, raw = await _token(db, user)
    headers = dict(HEADERS)
    url = "/mcp"
    if case == "malformed":
        headers["authorization"] = "Bearer apl_short"
    elif case == "not_bearer":
        headers["authorization"] = f"Basic {raw}"
    elif case == "two_headers":
        headers = [*HEADERS.items(), ("authorization", f"Bearer {raw}"), ("authorization", f"Bearer {raw}")]
    elif case == "query_token":
        headers["authorization"] = f"Bearer {raw}"
        url = f"/mcp?token={raw}"
    elif case == "cookie_only":
        headers["cookie"] = f"applire_session={raw}"
    elif case in ("api_scope", "probe_scope"):
        _other, other_raw = await _token(db, user, scope=case.split("_")[0])
        headers["authorization"] = f"Bearer {other_raw}"
    elif case == "unknown":
        headers["authorization"] = f"Bearer apl_abcdefgh_{'A' * 43}"
    elif case == "revoked":
        async with db() as s:
            await revoke_token(s, token_id=token_id, scopes=["agent"], user_id=user.id)
            await s.commit()
        headers["authorization"] = f"Bearer {raw}"
    elif case in ("disabled", "deleted"):
        async with db() as s:
            row = await s.get(User, user.id)
            setattr(row, f"{case}_at", datetime.now(timezone.utc))
            await s.commit()
        headers["authorization"] = f"Bearer {raw}"
    r = await client.post(url, content=_rpc("tools/list"), headers=headers)
    assert r.status_code == 401, (case, r.status_code, r.text)
    assert r.headers["www-authenticate"].startswith("Bearer")
    assert r.json() == {"detail": door_http.UNAUTHORIZED_MESSAGE}
    assert sdk_calls == []  # the SDK never saw it


@pytest.mark.asyncio
async def test_the_shape_is_checked_before_any_database_session(client, db, monkeypatch):
    import applire.mcp.deps as deps

    @contextlib.asynccontextmanager
    async def _no_db():
        raise AssertionError("a malformed request opened a database session")
        yield  # pragma: no cover

    monkeypatch.setattr(deps, "get_db", _no_db)
    for value in (None, "Bearer nope", "Bearer apl_x"):
        headers = dict(HEADERS)
        if value:
            headers["authorization"] = value
        r = await client.post("/mcp", content=_rpc("tools/list"), headers=headers)
        assert r.status_code == 401


@pytest.mark.asyncio
async def test_a_refused_request_logs_the_reason_class_and_never_the_token(client, db, caplog):
    raw = f"apl_abcdefgh_{'B' * 43}"
    with caplog.at_level(logging.INFO, logger="applire.mcp.http"):
        r = await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw))
        assert r.status_code == 401
        await client.post("/mcp", content=_rpc("tools/list"), headers=HEADERS)
        await client.post("/mcp", content=_rpc("tools/list"), headers=_auth("apl_short"))
    lines = [rec.getMessage() for rec in caplog.records if rec.name == "applire.mcp.http"]
    assert lines == [
        "MCP door: request refused (invalid)",
        "MCP door: request refused (missing)",
        "MCP door: request refused (malformed)",
    ]
    assert raw not in caplog.text and "abcdefgh" not in caplog.text


@pytest.mark.asyncio
async def test_revoking_the_token_refuses_the_next_request(client, db):
    user = await _person(db)
    token_id, raw = await _token(db, user)
    assert (await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw))).status_code == 200
    async with db() as s:
        await revoke_token(s, token_id=token_id, scopes=["agent"], user_id=user.id)
        await s.commit()
    assert (await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw))).status_code == 401


# ---------------------------------------------------------------------------
# Fails closed: no binding on the network door = refused, harness or not (cl. 3, 4)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_call_without_the_guards_binding_is_refused_even_with_the_harness_on(client, db):
    import applire.mcp.server as server
    from applire.config import settings
    from mcp.shared.exceptions import McpError

    assert settings.auth_harness  # the unit tiers run on the harness: the fallthrough exists
    assert identity.network_door_serving()
    with pytest.raises(McpError) as exc:
        await server.get_guide()
    assert exc.value.error.message == identity.NETWORK_UNBOUND_MESSAGE


@pytest.mark.asyncio
async def test_with_the_door_closed_again_the_in_process_harness_path_is_unchanged(db, monkeypatch):
    import applire.mcp.server as server

    _configure(monkeypatch)
    async with _served():
        pass
    assert identity.network_door_serving() is False
    assert isinstance(await server.get_guide(), (dict, str))


# ---------------------------------------------------------------------------
# Exactly /mcp, nothing below; off and refused = not served (cl. 1, 2)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/mcp/", "/mcp/mcp", "/mcp/x/y"])
async def test_below_mcp_is_404_with_no_redirect(client, db, path):
    user = await _person(db)
    _id, raw = await _token(db, user)
    r = await client.post(path, content=_rpc("tools/list"), headers=_auth(raw), follow_redirects=False)
    assert r.status_code == 404, (path, r.status_code)


@pytest.mark.asyncio
async def test_with_the_switch_off_mcp_is_not_served(db, monkeypatch):
    from applire.main import app

    _configure(monkeypatch, enabled=False)
    async with _served() as current:
        assert current.as_health() == {"state": "off", "reason": None}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
            r = await c.post("/mcp", content=_rpc("tools/list"), headers=HEADERS)
    assert r.status_code == 404


@pytest.mark.parametrize(
    "base, reason",
    [
        (None, "base_url_unset"),
        ("http://localhost", "base_url_default"),
        ("http://applire.example.org", "base_url_not_https"),
        ("http://192.168.1.5", "base_url_not_https"),
    ],
)
def test_the_start_conditions_name_the_failed_one(monkeypatch, base, reason):
    from applire.config import SHIPPED_DEFAULT_BASE_URL

    _configure(monkeypatch, base=SHIPPED_DEFAULT_BASE_URL if base is None else base)
    assert door_http.evaluate() == door_http.DoorState("refused", reason)


@pytest.mark.parametrize("base", ["https://applire.example.org", "http://localhost:8011", "http://127.0.0.1:8090"])
def test_https_or_a_loopback_host_serves_the_door(monkeypatch, base):
    _configure(monkeypatch, base=base)
    assert door_http.evaluate() == door_http.DoorState("on")


def test_open_sign_up_refuses_the_door(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(door_http, "open_signup_enabled", lambda: True)
    assert door_http.evaluate() == door_http.DoorState("refused", "open_signup_on")


@pytest.mark.asyncio
async def test_a_refused_door_starts_without_mcp_and_says_why_once(db, monkeypatch, caplog):
    from applire.main import app

    _configure(monkeypatch, base="http://applire.example.org")
    with caplog.at_level(logging.WARNING, logger="applire.mcp.http"):
        async with _served() as current:
            assert door_http.state().as_health() == {"state": "refused", "reason": "base_url_not_https"}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
                r = await c.post("/mcp", content=_rpc("tools/list"), headers=HEADERS)
    assert current.state == "refused" and r.status_code == 404
    errors = [rec for rec in caplog.records if rec.levelno == logging.ERROR]
    assert len(errors) == 1 and "APPLIRE_BASE_URL is not https" in errors[0].getMessage()


@pytest.mark.asyncio
async def test_a_served_door_warns_once_at_start(db, monkeypatch, caplog):
    _configure(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="applire.mcp.http"):
        async with _served():
            assert door_http.state().as_health() == {"state": "on", "reason": None}
    warnings = [rec.getMessage() for rec in caplog.records if rec.levelno == logging.WARNING]
    assert len(warnings) == 1 and warnings[0].startswith("remote agent door ON at /mcp")


# ---------------------------------------------------------------------------
# Hosts and origins (cl. 5)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra, status",
    [
        ({}, 200),
        ({"origin": BASE}, 200),
        ({"origin": "https://evil.example"}, 403),
        ({"host": "evil.example"}, 421),
        ({"host": "applire.test:443"}, 200),
        ({"host": "127.0.0.1:8000"}, 200),
    ],
)
async def test_hosts_and_origins(client, db, extra, status):
    user = await _person(db)
    _id, raw = await _token(db, user)
    r = await client.post("/mcp", content=_rpc("tools/list"), headers={**_auth(raw), **extra})
    assert r.status_code == status, (extra, r.status_code, r.text)


# ---------------------------------------------------------------------------
# Per-user limit (cl. 6)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_call_above_the_per_user_limit_is_refused_with_a_json_rpc_error(client, db, monkeypatch):
    from applire.config import settings

    monkeypatch.setattr(settings, "mcp_http_max_inflight", 2)
    alice, bob = await _person(db), await _person(db)
    _a, raw_a = await _token(db, alice)
    _b, raw_b = await _token(db, bob)
    door_http._inflight[alice.id] = 2  # two of Alice's calls are running
    r = await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw_a))
    assert r.status_code == 429
    body = r.json()
    assert body["error"]["code"] == door_http.INFLIGHT_ERROR_CODE and "2 of your calls" in body["error"]["message"]
    assert door_http._inflight[alice.id] == 2  # a refused call takes no slot
    assert (await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw_b))).status_code == 200
    door_http._inflight.pop(alice.id)


@pytest.mark.asyncio
async def test_a_refused_authentication_is_tarpitted_and_a_valid_token_is_not(client, db, monkeypatch):
    slept: list[float] = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(door_http.auth_throttle, "_sleep", fake_sleep)
    for _ in range(8):
        await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(f"apl_abcdefgh_{'C' * 43}"))
    assert slept and max(slept) > 0  # past the free budget, refusals wait
    slept.clear()
    user = await _person(db)
    _id, raw = await _token(db, user)
    assert (await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw))).status_code == 200
    assert slept == []


# ---------------------------------------------------------------------------
# Logging (cl. 9)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_access_log_shows_the_route_not_no_route(client, db):
    from applire.auth import logfilter

    user = await _person(db)
    _id, raw = await _token(db, user)
    await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw))
    assert logfilter.route_path(logfilter._request_scope.get()) == "/mcp"
    await client.post("/mcp/x", content=_rpc("tools/list"), headers=_auth(raw))
    assert logfilter.route_path(logfilter._request_scope.get()) == "/mcp/{rest}"


def test_the_sdk_loggers_are_pinned_to_warning_and_scrubbed(monkeypatch):
    from applire.config import settings
    from applire.redaction import SecretRedactionFilter

    monkeypatch.setattr(settings, "log_level", "DEBUG")
    door_http.pin_sdk_loggers()
    for name in ("mcp", "mcp.server.lowlevel.server", "mcp.server.streamable_http"):
        assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING
    handlers = logging.getLogger("mcp").handlers
    assert handlers and all(any(isinstance(f, SecretRedactionFilter) for f in h.filters) for h in handlers)


def test_a_bare_agent_token_is_scrubbed_from_any_text():
    from applire.redaction import scrub_secrets

    raw = f"apl_abcdefgh_{'D' * 43}"
    assert raw not in scrub_secrets(f"tool failed for {raw} (x)")


# ---------------------------------------------------------------------------
# Adversarial pass (2026-12-02): D1 GET stream, D2 tarpit queue, D3 shapes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["GET", "DELETE", "PUT"])
async def test_only_post_carries_a_call_and_nothing_else_takes_a_slot(client, db, method):
    user = await _person(db)
    _id, raw = await _token(db, user)
    import asyncio

    # A regression would open a never-ending SSE stream: bound the wait.
    r = await asyncio.wait_for(
        client.request(method, "/mcp", headers={**_auth(raw), "accept": "text/event-stream"}), timeout=10
    )
    assert r.status_code == 405 and r.headers["allow"] == "POST"
    assert door_http._inflight == {}


@pytest.mark.asyncio
async def test_a_burst_of_refusals_is_delayed_side_by_side_never_queued(client, db, monkeypatch):
    import asyncio

    slept: list[float] = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(door_http.auth_throttle, "_sleep", fake_sleep)
    bad = _auth(f"apl_abcdefgh_{'E' * 43}")
    for _ in range(15):  # make the keys hot
        await client.post("/mcp", content=_rpc("tools/list"), headers=bad)
    slept.clear()
    results = await asyncio.gather(*[
        client.post("/mcp", content=_rpc("tools/list"), headers=bad) for _ in range(20)
    ])
    assert {r.status_code for r in results} == {401}
    assert len(slept) == 20 and max(slept) <= door_http.TARPIT_CAP_SECONDS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra, status",
    [
        ({"host": "applire.test:443.evil.com"}, 421),
        ({"host": "localhost:8011.evil.com"}, 421),
        ({"origin": "https://applire.test:443.evil.com"}, 403),
        ({"origin": "null"}, 403),
        ({"origin": "http://localhost:8011.evil.com"}, 403),
        ({"origin": "https://applire.test/"}, 403),
    ],
)
async def test_a_host_or_origin_that_only_starts_like_an_allowed_one_is_refused(client, db, extra, status):
    user = await _person(db)
    _id, raw = await _token(db, user)
    r = await client.post("/mcp", content=_rpc("tools/list"), headers={**_auth(raw), **extra})
    assert r.status_code == status, (extra, r.status_code)


@pytest.mark.asyncio
async def test_a_closed_door_answers_exactly_like_a_missing_route(db, monkeypatch):
    from applire.main import app

    _configure(monkeypatch, enabled=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
        door = await c.post("/mcp", content=_rpc("tools/list"), headers=HEADERS)
        missing = await c.post("/no-such-route-xyz", content=_rpc("tools/list"), headers=HEADERS)
    assert door.status_code == missing.status_code == 404
    assert door.content == missing.content


# ---------------------------------------------------------------------------
# What the "connect an agent" dialog may offer (cl. 16-18, #893)
# ---------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def _signed_in(user):
    """The real app with ``user`` signed in (session) on the /api/me routes."""
    from applire.auth.deps import require_session_user
    from applire.main import app

    app.dependency_overrides[require_session_user] = lambda: user
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as c:
            yield c
    finally:
        app.dependency_overrides.pop(require_session_user, None)


@pytest.mark.asyncio
async def test_the_dialog_gets_the_configured_address_while_the_door_serves(client, db):
    async with _signed_in(await _person(db)) as c:
        r = await c.get("/api/me/agent-door")
    assert r.status_code == 200
    assert r.json() == {"remote": True, "url": f"{BASE}/mcp"}


@pytest.mark.asyncio
async def test_the_address_never_comes_from_a_request_header(client, db):
    """A person pastes this address beside their token: a forged Host must not
    be able to choose it (cl. 17)."""
    forged = {
        "host": "evil.example",
        "origin": "https://evil.example",
        "x-forwarded-host": "evil.example",
        "x-forwarded-proto": "http",
        "forwarded": "host=evil.example;proto=http",
        "x-original-host": "evil.example",
    }
    async with _signed_in(await _person(db)) as c:
        r = await c.get("/api/me/agent-door", headers=forged)
    assert r.status_code == 200, r.text
    assert r.json() == {"remote": True, "url": f"{BASE}/mcp"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "enabled,base", [(False, BASE), (True, "http://localhost"), (True, "http://nas.local"), (True, "")]
)
async def test_no_address_while_the_door_is_off_or_refused(db, monkeypatch, enabled, base):
    _configure(monkeypatch, enabled=enabled, base=base)
    async with _served() as current:
        assert current.state != "on"
        async with _signed_in(await _person(db)) as c:
            r = await c.get("/api/me/agent-door")
    # One answer for off and refused: the reason is the operator's.
    assert r.json() == {"remote": False, "url": None}


@pytest.mark.asyncio
async def test_no_address_when_the_process_does_not_serve_the_door(db, monkeypatch):
    """Switched on in the settings, but this process never opened the door."""
    _configure(monkeypatch)
    assert door_http.evaluate().state == "on"
    assert door_http.public_address() is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "base,ok",
    [
        ("https://applire.example.org", True),
        ("https://applire.example.org:8443", True),
        ("http://localhost:8034", True),
        ("https://[2001:db8::1]:8443", True),
        ("https://example.org/applire", True),
        ("https://user:pw@example.org", False),
        ("https://example.org;curl evil", False),
        ("https://example.org/$(id)", False),
        ("https://example.org/`id`", False),
        ("https://example.org/a b", False),
        ('https://example.org/"x', False),
        ("https://example.org/a\nid", False),
        ("https://example.org?x=1", False),
        ("https://bewerbung-müller.example", False),
    ],
)
async def test_only_an_address_that_is_safe_to_paste_is_offered(monkeypatch, base, ok):
    _configure(monkeypatch, base=base)
    monkeypatch.setattr(door_http, "_state", door_http.DoorState("on"))
    assert door_http.public_address() == (f"{base}/mcp" if ok else None)


@pytest.mark.asyncio
async def test_the_check_sees_only_the_token_that_connected(client, db):
    """"Verbindung prüfen" reads ``last_used_at`` of one token (cl. 18): set by
    its own accepted request, not by another token's, not by a refused one."""
    from applire.auth.tokens import list_tokens

    user = await _person(db)
    first, raw_first = await _token(db, user)
    second, raw_second = await _token(db, user)

    async def used() -> dict:
        async with db() as s:
            rows = await list_tokens(s, user_id=user.id, scopes=["agent"])
        return {r.id: r.last_used_at is not None for r in rows}

    wrong = raw_first[:-1] + ("A" if raw_first[-1] != "A" else "B")
    assert (await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(wrong))).status_code == 401
    assert await used() == {first: False, second: False}
    assert (await client.post("/mcp", content=_rpc("tools/list"), headers=_auth(raw_second))).status_code == 200
    assert await used() == {first: False, second: True}

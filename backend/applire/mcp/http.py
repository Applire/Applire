# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The remote agent door: Streamable HTTP at exactly ``/mcp`` (ADR-106).

A second door to the SAME FastMCP instance and the same per-call wrapper as the
stdio door (``mcp/server.py::_agent_call``), served from the backend process.

* **Off by default** (``MCP_HTTP_ENABLED``). When on it is served only while
  ``APPLIRE_BASE_URL`` is set, is not the shipped default and is https (http only
  for a loopback host), and open sign-up is off; otherwise the backend starts
  WITHOUT the door and logs one ERROR naming the reason (cl. 2).
* **One guard before anything MCP** (cl. 3): every request to ``/mcp`` — any
  method, any JSON-RPC method — passes :class:`McpDoor` before the SDK sees it.
  The header shape is checked before any database session opens; the token is
  then resolved with ``resolve_agent_token`` (scope ``agent`` only) ONCE, and the
  user is put into the request's context (``identity.set_door_user``), where the
  wrapper takes it as this call's re-check. Refusals answer 401 with
  ``WWW-Authenticate: Bearer``. There is no harness on this door (cl. 4).
* **Stateless JSON** (cl. 1): every POST is one self-contained request; no
  server-side MCP session survives it, so restarts and deploys strand no client.
* **Hosts and origins** (cl. 5): the SDK's DNS-rebinding protection with the
  base URL's host (any port) and loopback; a request without an Origin passes.
* **Limits** (cl. 6): a refused authentication is tarpitted by a ``Throttle`` on
  the token's public prefix and globally — a valid token never waits for it —
  and at most ``MCP_HTTP_MAX_INFLIGHT`` calls per user run at once.
"""

from __future__ import annotations

import json
import logging
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator, Literal
from urllib.parse import urlsplit

from applire.auth.throttle import Throttle

logger = logging.getLogger("applire.mcp.http")

#: The one path the door answers on; ``/mcp/`` and below are 404 (cl. 1).
DOOR_PATH = "/mcp"

#: ``Authorization: Bearer apl_<8>_<43>`` — checked before any database work.
_BEARER_RE = re.compile(r"(?i:bearer) (apl_[a-z0-9]{8}_[A-Za-z0-9_-]{43})")
_TOKEN_SHAPE_RE = re.compile(r"apl_[a-z0-9]{8}_[A-Za-z0-9_-]{43}")
#: A Host header: a name or IPv4, or a bracketed IPv6, with an optional port.
_HOST_RE = re.compile(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::[0-9]{1,5})?")
#: An Origin header: scheme://host[:port], nothing after it ("null" is refused).
_ORIGIN_RE = re.compile(r"https?://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::[0-9]{1,5})?")

#: The 401 body: the existing Settings → Tokens pointer (cl. 3).
UNAUTHORIZED_MESSAGE = (
    "Applire needs an agent token: create one in Applire under Settings → Tokens "
    "and send it in the Authorization header (scheme: Bearer)."
)

#: JSON-RPC server error for a call above the per-user limit (cl. 6).
INFLIGHT_ERROR_CODE = -32000
INFLIGHT_MESSAGE = (
    "Applire refused this call: {limit} of your calls are already running. "
    "Wait for one to finish and send this call again."
)

#: The SDK loggers this door brings into the web process (cl. 9).
SDK_LOGGER = "mcp"

Reason = Literal["base_url_unset", "base_url_default", "base_url_not_https", "open_signup_on"]

_REASON_TEXT: dict[str, str] = {
    "base_url_unset": "APPLIRE_BASE_URL is not set",
    "base_url_default": "APPLIRE_BASE_URL is the shipped default (http://localhost)",
    "base_url_not_https": "APPLIRE_BASE_URL is not https (http is allowed only for localhost)",
    "open_signup_on": "open sign-up is on",
}

_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


@dataclass(frozen=True)
class DoorState:
    state: Literal["on", "off", "refused"]
    reason: Reason | None = None

    def as_health(self) -> dict:
        return {"state": self.state, "reason": self.reason}


# ---------------------------------------------------------------------------
# Start conditions (cl. 2)
# ---------------------------------------------------------------------------


def open_signup_enabled() -> bool:
    """Open sign-up (ADR-097) is on.

    ADR-097's open sign-up is not built in Core yet, so this is ``False``. The
    build that adds it must answer here: the door refuses on an instance anyone
    can join (cl. 2, cl. 13 — the demo)."""
    return False


def _is_loopback(hostname: str | None) -> bool:
    return (hostname or "").strip("[]").lower() in _LOOPBACK_HOSTS


def evaluate() -> DoorState:
    """What this process's configuration says about the door, right now."""
    from applire.config import configured_base_url, settings

    if not settings.mcp_http_enabled:
        return DoorState("off")
    base = configured_base_url()
    if base is None:
        return DoorState("refused", "base_url_unset")
    parts = urlsplit(base)
    if base.lower() == "http://localhost":
        return DoorState("refused", "base_url_default")
    if parts.scheme != "https" and not (parts.scheme == "http" and _is_loopback(parts.hostname)):
        return DoorState("refused", "base_url_not_https")
    if open_signup_enabled():
        return DoorState("refused", "open_signup_on")
    return DoorState("on")


def security_settings(base_url: str):
    """The SDK's Host/Origin allow-list for ``base_url`` (cl. 5)."""
    from mcp.server.transport_security import TransportSecuritySettings

    parts = urlsplit(base_url)
    host = (parts.hostname or "").lower()
    netloc = parts.netloc.lower()
    hosts: list[str] = []
    for name in (netloc, host, "localhost", "127.0.0.1", "[::1]"):
        if name and name not in hosts:
            hosts.extend([name, f"{name}:*"])
    origin = f"{parts.scheme}://{netloc}"
    origins = [origin]
    for loop in ("localhost", "127.0.0.1", "[::1]"):
        origins.extend([f"http://{loop}", f"http://{loop}:*", f"https://{loop}", f"https://{loop}:*"])
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=list(dict.fromkeys(origins)),
    )


# ---------------------------------------------------------------------------
# SDK logging (cl. 9)
# ---------------------------------------------------------------------------


def pin_sdk_loggers() -> None:
    """``mcp.*`` at WARNING whatever ``LOG_LEVEL`` says, through the secret scrub.

    The SDK's DEBUG output carries tool arguments — vault content — which would
    bypass the consent-gated content log (ADR-087 cl. 9). Idempotent."""
    from applire.redaction import install_secret_redaction

    sdk = logging.getLogger(SDK_LOGGER)
    sdk.setLevel(logging.WARNING)
    # The web process gives the root logger no handler, so an SDK record would
    # reach stderr through Python's unscrubbed last-resort handler. One scrubbed
    # handler of its own closes that; records still propagate to any root
    # handler a process installs (the stdio entry point's, a test's capture).
    if not sdk.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s [%(name)s] %(message)s"))
        sdk.addHandler(handler)
    install_secret_redaction(*sdk.handlers)


# ---------------------------------------------------------------------------
# The lifespan part (cl. 1, 2, 10)
# ---------------------------------------------------------------------------

_state: DoorState = DoorState("off")
_manager = None  # StreamableHTTPSessionManager while serving
_inflight: dict[object, int] = {}

#: Refused authentications (cl. 6): per token prefix, and one global key.
auth_throttle = Throttle()
_GLOBAL_KEY = ("mcp-auth", "*")


def state() -> DoorState:
    return _state


#: What a base URL must look like before a person is told to paste it into a
#: terminal beside their token (cl. 17): scheme, ASCII host, optional port and
#: plain path. No user name, query, quote, space or shell character.
_PRINTABLE_BASE_RE = re.compile(
    r"https?://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~-]+)*"
)


def public_address() -> str | None:
    """The address an agent connects to, or ``None`` when none may be offered
    (cl. 16, 17): this process does not serve the door, or ``APPLIRE_BASE_URL``
    has no printable form.

    The configured value only, never a request header: the person sends their
    token to whatever this returns."""
    from applire.config import configured_base_url

    if _state.state != "on":
        return None
    base = configured_base_url()
    if base is None or not _PRINTABLE_BASE_RE.fullmatch(base):
        return None
    return base + DOOR_PATH


@asynccontextmanager
async def serving() -> AsyncIterator[DoorState]:
    """Decide, say, and — when on — run the SDK's session manager for the life
    of the backend. A refused door never stops the start (cl. 2)."""
    global _state, _manager
    from applire.config import configured_base_url

    pin_sdk_loggers()
    current = evaluate()
    _state = current
    if current.state == "refused":
        logger.error(
            "Remote agent door (MCP_HTTP_ENABLED=true) NOT served: %s. Applire runs "
            "without /mcp; fix the setting and restart.",
            _REASON_TEXT[current.reason or ""],
        )
    if current.state != "on":
        yield current
        return

    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

    from applire.mcp import identity
    from applire.mcp.server import mcp

    base = configured_base_url() or ""
    manager = StreamableHTTPSessionManager(
        app=mcp._mcp_server,
        json_response=True,
        stateless=True,
        security_settings=security_settings(base),
    )
    async with manager.run():
        _manager = manager
        identity.mark_network_door_serving(True)
        logger.warning(
            "remote agent door ON at /mcp (%s/mcp): any agent token of this instance "
            "opens its owner's vault from the network (MCP_HTTP_ENABLED).",
            base,
        )
        try:
            yield current
        finally:
            _manager = None
            identity.mark_network_door_serving(False)
            _inflight.clear()
    _state = DoorState("off")


# ---------------------------------------------------------------------------
# The guard (cl. 3, 6, 9)
# ---------------------------------------------------------------------------


async def _send_json(send, status: int, body: dict, headers: list[tuple[bytes, bytes]] | None = None) -> None:
    # Compact, like FastAPI's own bodies: a closed door's 404 is the same bytes
    # as any other missing route's (no fingerprint that /mcp exists).
    raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw)).encode("ascii")),
            *(headers or []),
        ],
    })
    await send({"type": "http.response.body", "body": raw})


async def _not_found(send) -> None:
    await _send_json(send, 404, {"detail": "Not Found"})


async def _unauthorized(send, reason: str) -> None:
    logger.info("MCP door: request refused (%s)", reason)  # the class only, never a header
    await _send_json(
        send, 401, {"detail": UNAUTHORIZED_MESSAGE},
        [(b"www-authenticate", b'Bearer realm="applire"')],
    )


#: The longest a refusal is held. Refusals are delayed side by side, never
#: queued behind each other: a burst of N bad requests waits at most this long
#: each, and a person who mistyped a token while someone floods the door waits
#: no longer either (adversarial pass, D2).
TARPIT_CAP_SECONDS = 10.0


async def _tarpit(keys: list[tuple[str, ...]]) -> None:
    """Delay a refusal by the throttle's current delay (capped), then count it."""
    delay = min(TARPIT_CAP_SECONDS, max(auth_throttle.delay_for(key) for key in keys))
    for key in keys:
        auth_throttle.record_failure(key)
    if delay > 0:
        await auth_throttle._sleep(delay)


def _header_values(scope, name: bytes) -> list[str]:
    return [v.decode("latin-1") for k, v in scope.get("headers") or [] if k.lower() == name]


class McpDoor:
    """The ASGI endpoint of ``/mcp`` (and the 404 below it)."""

    def __init__(self, *, below: bool = False) -> None:
        self.below = below
        self.route = None  # set by routes(); the access log reads its template

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        # The access log shows the route template ("/mcp"), never [no route]
        # (cl. 9): a plain Starlette Route does not put itself into the scope.
        if self.route is not None:
            scope.setdefault("route", self.route)
        manager = _manager
        if scope.get("type") != "http" or self.below or manager is None or scope.get("path") != DOOR_PATH:
            await _not_found(send)
            return

        # 0. Host and Origin must be well-formed authorities: the SDK's ``host:*``
        # allow-list is a prefix match ("localhost:8011.evil.com" would pass).
        host = _header_values(scope, b"host")
        origin = _header_values(scope, b"origin")
        if len(host) > 1 or (host and not _HOST_RE.fullmatch(host[0])):
            await _send_json(send, 421, {"detail": "Invalid Host header"})
            return
        if len(origin) > 1 or (origin and not _ORIGIN_RE.fullmatch(origin[0])):
            await _send_json(send, 403, {"detail": "Invalid Origin header"})
            return

        # 1. Shape — before any database session (cl. 3).
        query = (scope.get("query_string") or b"").decode("latin-1")
        if _TOKEN_SHAPE_RE.search(query) or "apl_" in query.lower():
            await _tarpit([_GLOBAL_KEY])
            await _unauthorized(send, "token in query string")
            return
        values = _header_values(scope, b"authorization")
        if not values:
            await _tarpit([_GLOBAL_KEY])
            await _unauthorized(send, "missing")
            return
        match = _BEARER_RE.fullmatch(values[0].strip()) if len(values) == 1 else None
        if match is None:
            await _tarpit([_GLOBAL_KEY])
            await _unauthorized(send, "malformed")
            return
        raw = match.group(1)
        prefix_key = ("mcp-auth", raw[4:12])

        # 2. Resolve once (scope `agent` only; revoked / disabled / wrong scope = invalid).
        from applire.auth.tokens import InvalidToken, resolve_agent_token
        from applire.mcp import identity
        from applire.mcp.deps import get_db

        try:
            async with get_db() as db:
                user = await resolve_agent_token(db, raw)
                await identity._touch_activity(db, user)
        except InvalidToken:
            await _tarpit([prefix_key, _GLOBAL_KEY])
            await _unauthorized(send, "invalid")
            return

        # 3. A stateless door has no server-initiated channel: only POST carries
        # a call. A GET would open an SSE stream that never ends and holds one of
        # the person's call slots (adversarial pass, D1).
        if scope.get("method") != "POST":
            await _send_json(send, 405, {"detail": "Method Not Allowed"}, [(b"allow", b"POST")])
            return

        # 4. At most MCP_HTTP_MAX_INFLIGHT calls per user (cl. 6).
        from applire.config import settings

        limit = max(1, int(settings.mcp_http_max_inflight or 1))
        running = _inflight.get(user.id, 0)
        if running >= limit:
            logger.info("MCP door: call refused (per-user limit %d reached)", limit)
            await _send_json(
                send, 429,
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": INFLIGHT_ERROR_CODE, "message": INFLIGHT_MESSAGE.format(limit=limit)}},
                [(b"retry-after", b"5")],
            )
            return
        _inflight[user.id] = running + 1
        token = identity.set_door_user(user)
        try:
            await manager.handle_request(scope, receive, send)
        finally:
            identity.reset_door_user(token)
            left = _inflight.get(user.id, 1) - 1
            if left > 0:
                _inflight[user.id] = left
            else:
                _inflight.pop(user.id, None)


def routes() -> list:
    """The two routes ``main.py`` registers: the door, and 404 below it (cl. 1)."""
    from starlette.routing import Route

    made = []
    for path, door, name in (
        (DOOR_PATH, McpDoor(), "mcp_door"),
        (DOOR_PATH + "/{rest:path}", McpDoor(below=True), "mcp_door_below"),
    ):
        route = Route(path, endpoint=door, name=name, include_in_schema=False)
        door.route = route
        made.append(route)
    return made

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who may talk to this instance.

On your own computer nobody has to sign in, but only this computer may ask. As soon as a
password is set, the address no longer matters and everyone has to know it.
"""

from __future__ import annotations

import asyncio
import hmac
import secrets
import time
from collections.abc import Mapping
from hashlib import sha256
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import Config
from .store import Store

COOKIE = "applire"
LIFETIME = 30 * 24 * 3600
LOCAL = {"localhost", "127.0.0.1", "[::1]", "::1", "testserver"}
OPEN = {"/api/state", "/api/login"}
HANDOUT = "/api/handout/"  # the link itself is the ticket
AGENTS = "/mcp"
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
        "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def new_agent_key() -> str:
    return "applire_" + secrets.token_urlsafe(32)


def fingerprint(key: str) -> str:
    return sha256(key.encode()).hexdigest()


def agent_key(headers: Mapping[str, str]) -> str:
    kind, _, key = headers.get("authorization", "").partition(" ")
    return fingerprint(key.strip()) if kind.lower() == "bearer" and key.strip() else ""


class Access:
    def __init__(self, store: Store, config: Config) -> None:
        self._store = store
        self._password = config.password
        self._gate = asyncio.Lock()

    @property
    def needs_password(self) -> bool:
        return bool(self._password)

    def _sessions(self) -> dict[str, float]:
        kept = self._store.setting("sessions") or {}
        return {k: until for k, until in kept.items() if until > time.time()}

    def _stamp(self) -> str:
        """Changing the password ends every session."""
        return sha256(self._password.encode()).hexdigest()[:16]

    def knows(self, request: Request) -> bool:
        if not self._password:
            return True
        token = request.cookies.get(COOKIE, "")
        return bool(token) and self._key(token) in self._sessions()

    def _key(self, token: str) -> str:
        return sha256(f"{self._stamp()}:{token}".encode()).hexdigest()

    async def sign_in(self, password: str, request: Request) -> Response:
        async with self._gate:  # one attempt at a time, and a wrong one costs a second
            if not hmac.compare_digest(password.encode(), self._password.encode()):
                await asyncio.sleep(1)
                return JSONResponse({"error": "wrong_password"}, 401)
        token = secrets.token_urlsafe(32)
        self._store.set_setting(
            "sessions", self._sessions() | {self._key(token): time.time() + LIFETIME}
        )
        response = JSONResponse({"ok": True})
        secure = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto", ""))
        response.set_cookie(
            COOKIE, token, max_age=LIFETIME, httponly=True, samesite="strict", secure=secure
        )
        return response

    def sign_out(self, request: Request) -> Response:
        sessions = self._sessions()
        sessions.pop(self._key(request.cookies.get(COOKIE, "")), None)
        self._store.set_setting("sessions", sessions)
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE)
        return response

    def refusal(self, request: Request) -> Response | None:
        host = urlsplit(f"//{request.headers.get('host', '')}").hostname or ""
        if not self._password and host not in LOCAL:
            return JSONResponse({"error": "local_only"}, 403)
        if request.method not in ("GET", "HEAD") and not self._same_site(request):
            return JSONResponse({"error": "foreign_page"}, 403)
        path = request.url.path
        if path == AGENTS:
            if self._store.agent(agent_key(request.headers)):
                return None
            return JSONResponse({"error": "sign_in"}, 401, {"WWW-Authenticate": "Bearer"})
        if path.startswith(HANDOUT):
            return None
        if path.startswith("/api/") and path not in OPEN and not self.knows(request):
            return JSONResponse({"error": "sign_in"}, 401)
        return None

    @staticmethod
    def _same_site(request: Request) -> bool:
        """Another web page open in the same browser must not be able to press our buttons."""
        site = request.headers.get("sec-fetch-site")
        if site is not None:
            return site in ("same-origin", "none")
        origin = request.headers.get("origin")
        return origin is None or urlsplit(origin).netloc == request.headers.get("host")


class Guard:
    """Asks `Access` before every request and adds the protective headers to every answer."""

    def __init__(self, app: ASGIApp, access: Access) -> None:
        self._app = app
        self._access = access

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def guarded(message) -> None:  # type: ignore[no-untyped-def]
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message["headers"],
                    *((k.lower().encode(), v.encode()) for k, v in HEADERS.items()),
                ]
            await send(message)

        refusal = self._access.refusal(Request(scope))
        await (refusal or self._app)(scope, receive, guarded)

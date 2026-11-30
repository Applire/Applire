# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tier 2 of the scraper: the posting page's browser reaches the network only
through the safe fetcher (RD-7, ADR-092 cl. 15).

A real headless Chromium renders a posting whose script opens every kind of
connection a page can open. The posting host resolves to a public address (fake
DNS + a mock transport, as in ``test_safe_fetch``); every other target is a TCP
listener on loopback (and a UDP socket for WebRTC), an address the safe fetcher
refuses. The listeners must see no connection and no packet at all: whatever the
browser does not hand to the route has to fail on its own.
"""

from __future__ import annotations

import asyncio
import socket
import threading

import httpx
import pytest

from applire.services import safe_fetch, scraper

PUBLIC = "93.184.216.34"


class _Listener:
    """A loopback TCP server that records the first line of every connection."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self._sock = socket.socket()
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(50)
        self.port = self._sock.getsockname()[1]
        self._stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            conn.settimeout(2)
            try:
                data = conn.recv(400)
            except OSError:
                data = b""
            self.lines.append(data.split(b"\r\n", 1)[0].decode(errors="replace") or "<connect>")
            try:
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            except OSError:
                pass
            conn.close()

    def close(self) -> None:
        self._stop = True
        self._sock.close()


class _UdpListener:
    """A loopback UDP socket that records every datagram (a STUN request)."""

    def __init__(self) -> None:
        self.packets: list[int] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                data, _ = self._sock.recvfrom(2048)
            except OSError:
                return
            self.packets.append(len(data))

    def close(self) -> None:
        self._sock.close()


def _posting(target: str, udp_target: str) -> str:
    body = "We are looking for a senior engineer. " * 30
    return f"""<html><head>
<link rel="prefetch" href="http://{target}/prefetch">
</head><body><main><h1>Senior Engineer</h1><p>{body}</p></main>
<script>
try {{ new WebSocket("ws://{target}/websocket"); }} catch (e) {{}}
try {{ window.open("http://{target}/popup"); }} catch (e) {{}}
try {{ navigator.sendBeacon("http://{target}/beacon", "x"); }} catch (e) {{}}
try {{ new EventSource("http://{target}/event-source"); }} catch (e) {{}}
try {{ fetch("http://{target}/fetch", {{mode: "no-cors"}}); }} catch (e) {{}}
try {{ navigator.serviceWorker && navigator.serviceWorker.register("/worker.js"); }} catch (e) {{}}
try {{
  var pc = new RTCPeerConnection({{iceServers: [{{urls: "stun:{udp_target}"}}]}});
  pc.createDataChannel("x");
  pc.createOffer().then(function (o) {{ return pc.setLocalDescription(o); }});
}} catch (e) {{}}
</script></body></html>"""


@pytest.fixture
def listener():
    srv = _Listener()
    yield srv
    srv.close()


@pytest.fixture
def udp_listener():
    srv = _UdpListener()
    yield srv
    srv.close()


@pytest.fixture
def posting_web(monkeypatch, listener, udp_listener):
    target = f"127.0.0.1:{listener.port}"
    udp_target = f"127.0.0.1:{udp_listener.port}"
    worker = f"fetch('http://{target}/worker', {{mode: 'no-cors'}});"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/worker.js":
            return httpx.Response(200, text=worker, headers={"content-type": "application/javascript"})
        return httpx.Response(200, text=_posting(target, udp_target), headers={"content-type": "text/html"})

    async def resolve(host: str, port: int) -> list[str]:
        if host.endswith("posting.example"):
            return [PUBLIC]
        return [socket.gethostbyname(host)]

    monkeypatch.setattr(safe_fetch, "_resolve", resolve)
    monkeypatch.setattr(safe_fetch, "_TRANSPORT", httpx.MockTransport(handler))


@pytest.mark.asyncio
@pytest.mark.parametrize("scheme", ["http", "https"])
async def test_the_posting_browser_opens_no_connection_of_its_own(
    scheme, posting_web, listener, udp_listener
):
    text = await scraper._fetch_tier2(f"{scheme}://jobs.posting.example/job/1")
    await asyncio.sleep(1.5)  # a late connection attempt would land here

    assert text and "senior engineer" in text.lower()
    assert listener.lines == []
    assert udp_listener.packets == []


@pytest.fixture
def busy_posting(monkeypatch):
    """A posting whose script never yields the page back."""
    page = "<html><body><main><p>" + "Job text. " * 80 + "</p></main><script>while (true) {}</script></body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=page, headers={"content-type": "text/html"})

    async def resolve(host: str, port: int) -> list[str]:
        return [PUBLIC]

    monkeypatch.setattr(safe_fetch, "_resolve", resolve)
    monkeypatch.setattr(safe_fetch, "_TRANSPORT", httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_a_posting_page_that_never_finishes_ends_at_the_time_bound(busy_posting, monkeypatch):
    import time

    monkeypatch.setattr(scraper, "TIER2_SECONDS", 3.0)
    started = time.monotonic()
    with pytest.raises(Exception):
        await scraper._fetch_tier2("https://jobs.posting.example/job/2")
    assert time.monotonic() - started < 10


@pytest.mark.asyncio
async def test_posting_browsers_run_a_bounded_number_at_once(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    monkeypatch.setattr(scraper, "TIER2_AT_ONCE", 1)

    async def resolve_checked(url: str) -> str:
        return PUBLIC

    monkeypatch.setattr(scraper, "resolve_checked", resolve_checked)
    running = {"now": 0, "most": 0}

    async def content() -> str:
        running["now"] += 1
        running["most"] = max(running["most"], running["now"])
        await asyncio.sleep(0.2)
        running["now"] -= 1
        return "<html><body><main>" + "Engineer " * 60 + "</main></body></html>"

    def playwright_cm():
        page = MagicMock()
        page.goto = AsyncMock()
        page.wait_for_selector = AsyncMock()
        page.content = content
        page.url = "https://jobs.posting.example/job/1"
        context = MagicMock()
        context.route = AsyncMock()
        context.new_page = AsyncMock(return_value=page)
        browser = MagicMock()
        browser.new_context = AsyncMock(return_value=context)
        browser.close = AsyncMock()
        pw = MagicMock()
        pw.chromium.launch = AsyncMock(return_value=browser)
        cm = MagicMock()
        cm.__aenter__ = AsyncMock(return_value=pw)
        cm.__aexit__ = AsyncMock(return_value=False)
        return cm

    monkeypatch.setattr("playwright.async_api.async_playwright", playwright_cm)
    texts = await asyncio.gather(
        *(scraper._fetch_tier2(f"https://jobs.posting.example/job/{i}") for i in range(3))
    )
    assert all("Engineer" in t for t in texts)
    assert running["most"] == 1


@pytest.mark.asyncio
async def test_a_failed_render_answers_with_the_paste_it_instead_sentence(monkeypatch):
    async def fails(url: str) -> str:
        raise RuntimeError("Page.goto: net::ERR_FAILED at http://10.0.0.7/admin (call log …)")

    monkeypatch.setattr(scraper, "_fetch_tier2", fails)
    monkeypatch.setattr(scraper, "_requires_js", lambda url: True)
    with pytest.raises(scraper.ScraperError) as raised:
        await scraper.scrape_job_url("https://jobs.posting.example/job/3")
    assert raised.value.reason == (
        "Could not extract job text from this page. Please paste the job description manually."
    )

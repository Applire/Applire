# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading job ads and company colours from the web, without letting a URL reach inside."""

from __future__ import annotations

import asyncio
import colorsys
import ipaddress
import json
import re
import socket
from collections import Counter
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx2

from .ingest import html_to_text, tidy

MAX_BYTES = 4 * 1024 * 1024
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; Applire)",
    "Accept-Language": "de,en;q=0.8",
}


class Unreachable(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def web_address(typed: str) -> str:
    """What someone pasted as the address of a page. Only http and https may become a link."""
    url = typed.strip()
    if url and "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname or "", parts.port
    except ValueError as error:
        raise Unreachable("bad_url") from error
    fits = parts.scheme in ("http", "https") and "." in host and not re.search(r"\s", url)
    if url and (not fits or len(url) > 4000):
        raise Unreachable("bad_url")
    return url


async def _check_public(url: str) -> None:
    """Refuse anything that is not a public web address: no localhost, no home network."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Unreachable("bad_url")
    if parts.port not in (None, 80, 443):
        raise Unreachable("bad_url")
    try:
        found = await asyncio.get_running_loop().getaddrinfo(
            parts.hostname, parts.port or 443, type=socket.SOCK_STREAM
        )
    except socket.gaierror as error:
        raise Unreachable("bad_url") from error
    if not all(ipaddress.ip_address(item[4][0]).is_global for item in found):
        raise Unreachable("bad_url")


async def fetch(url: str, client: httpx2.AsyncClient | None = None) -> tuple[str, str]:
    """The page and its final address. Every redirect is checked like the first request."""
    own = client is None
    client = client or httpx2.AsyncClient(headers=HEADERS, timeout=15, follow_redirects=False)
    try:
        for _ in range(6):
            await _check_public(url)
            async with client.stream("GET", url) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code >= 400:
                    # Job boards turn programs away with all kinds of codes. Only two mean that it is gone.
                    raise Unreachable("gone" if response.status_code in (404, 410) else "blocked")
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                return body.decode(response.encoding or "utf-8", "replace"), url
        raise Unreachable("bad_url")
    except httpx2.HTTPError as error:
        raise Unreachable("bad_url") from error
    finally:
        if own:
            await client.aclose()


# --- Job ads -----------------------------------------------------------------------------


def _postings(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, list):
        return [found for item in node for found in _postings(item)]
    if not isinstance(node, dict):
        return []
    kind = node.get("@type")
    if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
        return [node]
    return _postings(node.get("@graph", []))


# The rest of the page is told apart by reading it, see `job.cut`.
_FURNITURE = re.compile(r"(?is)<(nav|footer|dialog|select)\b.*?</\1>")


def ad_from_html(page: str) -> str:
    """The ad's text. Job boards describe it for search engines, which is the cleanest copy."""
    for block in re.findall(r"(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>", page):
        try:
            postings = _postings(json.loads(block))
        except ValueError:
            continue
        for post in postings:
            org = post.get("hiringOrganization") or {}
            place = post.get("jobLocation") or {}
            place = place[0] if isinstance(place, list) and place else place
            address = place.get("address", {}) if isinstance(place, dict) else {}
            lines = [
                str(post.get("title", "")),
                str(org.get("name", "")) if isinstance(org, dict) else str(org),
                str(org.get("sameAs", "")) if isinstance(org, dict) else "",
                " ".join(
                    str(address.get(k, ""))
                    for k in ("streetAddress", "postalCode", "addressLocality")
                )
                if isinstance(address, dict)
                else str(address),
                "",
                html_to_text(str(post.get("description", ""))),
            ]
            text = tidy("\n".join(lines))
            if len(text) > 400:
                return text
    text = html_to_text(_FURNITURE.sub(" ", page))
    if len(text) < 400:
        text = html_to_text(page)
    if len(text) < 400:
        raise Unreachable("no_text")
    return text[:60_000]


# --- Company colours -------------------------------------------------------------------------

_HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_BRANDISH = re.compile(
    r"--[\w-]*(?:brand|primary|accent|main|corporate|theme)[\w-]*\s*:\s*(#[0-9a-fA-F]{3,6})\b"
)


def normal_hex(value: str) -> str:
    value = value.strip().lstrip("#").lower()
    if re.fullmatch(r"[0-9a-f]{3}", value):
        value = "".join(c * 2 for c in value)
    return f"#{value}" if re.fullmatch(r"[0-9a-f]{6}", value) else ""


def _rgb(colour: str) -> tuple[float, float, float]:
    return tuple(int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def is_colourful(colour: str) -> bool:
    _, light, saturation = colorsys.rgb_to_hls(*_rgb(colour))
    return 0.12 < light < 0.82 and saturation > 0.25


def colours_in(page: str) -> list[str]:
    """Likely brand colours, best guess first: what the site declares beats what it uses most."""
    score: Counter[str] = Counter()
    for tag in re.findall(r"(?is)<meta[^>]+>", page):
        if re.search(r"theme-color|TileColor", tag, re.IGNORECASE):
            for found in _HEX.findall(tag):
                score[normal_hex(found)] += 60
    for found in _BRANDISH.findall(page):
        score[normal_hex(found)] += 25
    for found in _HEX.findall(page):
        score[normal_hex(found)] += 1
    ranked = [c for c, _ in score.most_common(80) if c and is_colourful(c)]
    chosen: list[str] = []
    for colour in ranked:
        if all(_distance(colour, other) > 0.22 for other in chosen):
            chosen.append(colour)
        if len(chosen) == 4:
            break
    return chosen


def _distance(a: str, b: str) -> float:
    return sum((x - y) ** 2 for x, y in zip(_rgb(a), _rgb(b), strict=True)) ** 0.5


async def company_colours(website: str) -> list[str]:
    """Best effort. A company site that does not answer must never get in the way."""
    if not website:
        return []
    url = website if "://" in website else f"https://{website}"
    try:
        async with asyncio.timeout(20), httpx2.AsyncClient(headers=HEADERS, timeout=8) as client:
            page, final = await fetch(url, client)
            sheets = [
                urljoin(final, href)
                for tag in re.findall(r"(?is)<link[^>]+>", page)
                if "stylesheet" in tag.lower()
                for href in re.findall(r"""href=["']?([^"'\s>]+)""", tag)
            ]
            for sheet in sheets[:3]:
                try:
                    page += "\n" + (await fetch(sheet, client))[0]
                except Unreachable:
                    continue
    except (Unreachable, TimeoutError):
        return []
    return colours_in(page)

# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""
Tiered job-description scraper.

Tier 1: httpx (plain HTTP fetch) + BeautifulSoup extraction.
Tier 2: Playwright headless Chromium for JS-rendered pages (StepStone, Indeed DACH).
Fallback: raises ScraperError with human-readable instructions.

What is returned is the POSTING, not the page: every consumer of the stored
``job_analyses.raw_text`` reads it as the employer's own words — the keyword
ledger's ``jd_qualifying_phrase`` quotes it verbatim into the writer's input
view, the letter's recipient extraction reads the company out of it, and
``raw_text_hash`` is what repost detection compares. A page wrapper that also
carries a sign-in modal and ten other employers' postings corrupts all four
(#722).

Public API:
    scrape_job_url(url: str) -> str
    ScraperError
"""
from __future__ import annotations

import asyncio
import logging
from contextvars import ContextVar
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from applire.content_log import content_logger
from applire.services.safe_fetch import PolicyRefused, UnsafeFetchRefused, resolve_checked, safe_get

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

_MIN_TEXT_LENGTH = 200

# #722: a job page's posting sits inside a container that the page wrapper shares
# with navigation, a sign-in modal and a "similar jobs" rail. Two mechanisms find
# the posting, in this order.
#
# (1) The container is usually NAMED. `_DESCRIPTION_HINTS` are id/class substrings
#     that name a posting body; the DENSEST match wins, not the first in document
#     order — LinkedIn nests `show-more-less-html__markup` inside
#     `description__text`, and the outer node is the complete posting.
# (2) When nothing is named, the wrapper is trimmed structurally: a `<main>` whose
#     text is more than `_WRAPPER_TEXT_RATIO` times its densest block-level
#     descendant is chrome AROUND a posting, not a posting. Measured on the
#     captured LinkedIn guest page of 2026-09-16 (#722): `<main>` 11,667 chars vs
#     the posting block 5,773 = 2.02x, the block carrying 49.5% of the wrapper's
#     text. `_MIN_BLOCK_SHARE` is what keeps the trim from picking ONE of several
#     sibling sections that together ARE the posting — split three ways each
#     sibling holds ~33% and the wrapper is returned whole.
_WRAPPER_TEXT_RATIO = 1.5
_MIN_BLOCK_SHARE = 0.40

# Chrome that is never part of a posting. `form` and `dialog` carry sign-in and
# application modals; `aside` carries the recommendation rail on the boards that
# use it (the captured LinkedIn page uses a plain `section`, which is why (2)
# exists — stripping `aside` changes that page by 0 chars).
_CHROME_TAGS = (
    "script",
    "style",
    "nav",
    "header",
    "footer",
    "aside",
    "dialog",
    "form",
    "noscript",
)

_DESCRIPTION_HINTS = (
    "jobdescription",
    "job-description",
    "job_description",
    "description__text",            # LinkedIn guest page: the posting container
    "show-more-less-html__markup",  # LinkedIn guest page: the posting body
    "stellenbeschreibung",
    "vacancy-description",
    "job-ad",
    "jobad",
)

_WRAPPER_TAGS = ("article", "main", "body")

# Tier 2 waits for the same containers tier 1 extracts from — otherwise a
# JS-rendered board renders the posting after we have already read the page.
_TIER2_WAIT_SELECTOR = (
    "article, main, [id*=jobDescription], [class*=job-description], "
    "[class*=description__text], [class*=show-more-less-html__markup]"
)

# ADR-001 amended 2026-09-18: a job board's GUEST posting page — served to
# anyone without signing in — is fetched by tier 1 like any other board. Only a
# page actually behind a login falls back to manual paste. linkedin.com is
# therefore deliberately absent from this set (it is not JS-only) and is not
# blocked anywhere; `_DESCRIPTION_HINTS` names its two posting containers.
_JS_HOSTS: frozenset[str] = frozenset(
    {
        "www.stepstone.de",
        "www.stepstone.at",
        "www.stepstone.ch",
        "de.indeed.com",
        "at.indeed.com",
        "ch.indeed.com",
    }
)


class ScraperError(Exception):
    """Raised when all tiers fail to extract job text."""

    def __init__(self, url: str, reason: str, code: str = "jd_fetch_failed") -> None:
        self.url = url
        self.reason = reason
        self.code = code
        super().__init__(reason)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _validate_url(url: str) -> None:
    """Raise ValueError if *url* is not a safe http(s) URL."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(
            f"Only http and https URLs are supported, got scheme: {parsed.scheme!r}"
        )
    if not parsed.netloc:
        raise ValueError(f"Not a valid URL: {url!r}")


#: #726 / ADR-001 amended 2026-10-07: the hosts the LinkedIn guest-page switch
#: governs — linkedin.com, any subdomain, and its ``lnkd.in`` short link.
_LINKEDIN_HOSTS: frozenset[str] = frozenset({"linkedin.com", "lnkd.in"})
LINKEDIN_DISABLED_CODE = "linkedin_guest_fetch_disabled"
_LINKEDIN_DISABLED_REASON = (
    "This instance does not fetch LinkedIn pages "
    "(SCRAPER_FETCH_LINKEDIN_GUEST_PAGES is off). "
    "Please paste the job description manually."
)


_C0_AND_SPACE = "".join(chr(c) for c in range(0x21))


def _candidate_hosts(url: str) -> set[str]:
    """Every host a fetcher may connect to for ``url`` (adv-admin ADM-2c).

    Python's ``urlsplit`` (tier 1, httpx) and Chromium's WHATWG parser (tier 2)
    disagree on some spellings: WHATWG strips leading/trailing C0 controls and
    spaces, removes tab/CR/LF anywhere, reads ``\\`` as ``/`` in http(s) URLs and
    percent-decodes the host — so ``https://www.linkedin.com\\@evil.example/``
    is evil.example to one and www.linkedin.com to the other. A URL is judged
    by EVERY reading.
    """
    from urllib.parse import unquote

    readings = {url}
    whatwg = url.strip(_C0_AND_SPACE)
    for ch in "\t\n\r":
        whatwg = whatwg.replace(ch, "")
    if whatwg.lower().startswith(("http:", "https:")):
        whatwg = whatwg.replace("\\", "/")
    readings.add(whatwg)
    hosts: set[str] = set()
    for reading in readings:
        try:
            host = urlparse(reading).hostname or ""
        except ValueError:
            continue
        hosts.add(unquote(host).lower().rstrip("."))
    return hosts


def is_linkedin_url(url: str) -> bool:
    """True for ``linkedin.com``, ``*.linkedin.com`` and ``lnkd.in`` URLs — under
    any reading of the URL a fetcher may make (:func:`_candidate_hosts`)."""
    return any(
        host == h or host.endswith("." + h)
        for host in _candidate_hosts(url)
        for h in _LINKEDIN_HOSTS
    )


def _linkedin_refusal(url: str) -> str | None:
    """The per-hop policy of #726: the refusal code while the switch is off."""
    from applire.config import settings

    if not settings.scraper_fetch_linkedin_guest_pages and is_linkedin_url(url):
        return LINKEDIN_DISABLED_CODE
    return None


#: Tier 2: set while a render runs; a refused main-frame navigation is recorded
#: so the scrape ends with the switch's reason, not a generic render failure.
_tier2_refusals: ContextVar[list[str] | None] = ContextVar("applire_tier2_refusals", default=None)


def _requires_js(url: str) -> bool:
    """Return True if *url* belongs to a known JS-rendered job board."""
    host = urlparse(url).hostname or ""
    return host in _JS_HOSTS


def _node_text(node) -> str:
    """The visible text of *node*, whitespace-collapsed."""
    return node.get_text(separator=" ", strip=True)


def _names_a_description(node) -> bool:
    """True if *node*'s own id or class names a job-description container."""
    haystack = " ".join(
        [node.get("id") or "", *(node.get("class") or [])]
    ).lower()
    if not haystack.strip():
        return False
    return any(hint in haystack for hint in _DESCRIPTION_HINTS)


def _description_blocks(soup) -> list:
    """Every description-named node, densest (most text) first.

    Densest, not first-in-document: LinkedIn's guest page nests
    `show-more-less-html__markup` (5,527 chars) inside `description__text`
    (5,547) and the outer node is the complete posting. Document order would
    return whichever the parser reached first.
    """
    nodes = [n for n in soup.find_all(True) if _names_a_description(n)]
    return sorted(nodes, key=lambda n: len(_node_text(n)), reverse=True)


def _disjoint_pair_exists(nodes: list, *, min_ratio: float = 0.0) -> bool:
    """True if two of *nodes* are siblings (neither ancestor nor descendant of
    the other) AND comparably sized — the smaller carries at least *min_ratio*
    of the larger's text.

    The ratio guard matters for the NAMED arm: a short "Kurzfassung" teaser and
    the full posting can share a description-hint class and both clear
    `_MIN_TEXT_LENGTH`, but the teaser is a clear minority (~25% of the full
    text) — that is `_description_blocks`' own "densest wins" case, not an
    ambiguous split, so `min_ratio=0.0` (any disjoint pair) would wrongly
    reject it. `_trim_wrapper`'s structural candidates are already bounded to
    `_MIN_BLOCK_SHARE` each, so any two of THOSE are comparable by
    construction and the default `min_ratio=0.0` is exact there.
    """
    lengths = [(len(_node_text(n)), n) for n in nodes]
    for i, (len_a, a) in enumerate(lengths):
        for len_b, b in lengths[i + 1:]:
            if a in b.parents or b in a.parents:
                continue
            larger, smaller = max(len_a, len_b), min(len_a, len_b)
            if larger == 0 or smaller / larger >= min_ratio:
                return True
    return False


def _trim_wrapper(wrapper, wrapper_len: int):
    """The posting inside a page *wrapper*, or None if the wrapper IS the posting.

    Fires only when both bounds hold (see the module constants): the wrapper
    carries more than `_WRAPPER_TEXT_RATIO` times the block's text, AND the
    block still carries at least `_MIN_BLOCK_SHARE` of the wrapper's. The
    second bound is the guard against trimming a posting that is split THREE OR
    MORE ways (each sibling under the share floor, so nothing qualifies and the
    wrapper is returned whole).
    It is not a guard against a TWO-way split where both siblings individually
    clear the floor (adversarial pass, 2026-09-19): a 50/50 layout has each half
    at 50% > 40%, so both are legitimate candidates and picking "the densest"
    silently ships one half and drops the other — the same corruption #722
    fixed, one shape further. So candidates are checked for disjointness first:
    when two qualifying nodes are siblings (neither contains the other), which
    is over the age of one HTML page, which one is "the posting" is genuinely
    ambiguous, and the safe answer is the same as the three-way case — return
    None and let the caller ship the wrapper whole. Only when every candidate
    is one continuous nested chain (the LinkedIn shape: a container inside a
    container inside a container, same text at every depth) does "densest
    wins" pick a real single posting.
    """
    upper = wrapper_len / _WRAPPER_TEXT_RATIO
    lower = max(_MIN_TEXT_LENGTH, wrapper_len * _MIN_BLOCK_SHARE)
    if lower > upper:
        return None
    candidates = []
    for node in wrapper.find_all(["div", "section", "article"]):
        length = len(_node_text(node))
        if lower <= length <= upper:
            candidates.append((length, node))
    if not candidates:
        return None
    if _disjoint_pair_exists([node for _, node in candidates]):
        return None  # disjoint candidates: which half is "the posting"?
    best_len, best = max(candidates, key=lambda pair: pair[0])
    return best


def _extract_text(html: str) -> str | None:
    """
    Extract the job posting from *html*.

    Strips chrome (`_CHROME_TAGS`), then prefers a description-named container
    (densest match) over the page wrapper, and trims a wrapper that is chrome
    around a posting. Returns None if nothing reaches _MIN_TEXT_LENGTH.

    A board can name TWO separate description containers (a "job-description-
    tasks" block and a sibling "job-description-profile" block, adversarial
    pass 2026-09-19) — not one container nested inside another. Picking the
    densest of those would silently drop the other half, exactly the defect
    `_trim_wrapper` guards against structurally; the named arm reuses the same
    disjointness check and, when ambiguous, falls through to the structural
    arm below, which — reading the same wrapper — resolves to the same safe
    whole-wrapper answer instead of guessing.
    """
    soup = BeautifulSoup(html, "lxml")

    for tag in soup(list(_CHROME_TAGS)):
        tag.decompose()

    description_nodes = [
        node for node in _description_blocks(soup)
        if len(_node_text(node)) >= _MIN_TEXT_LENGTH
    ]
    if description_nodes and not _disjoint_pair_exists(
        description_nodes, min_ratio=_MIN_BLOCK_SHARE
    ):
        return _node_text(description_nodes[0])  # already densest-first

    for name in _WRAPPER_TAGS:
        node = soup.find(name)
        if node is None:
            continue
        text = _node_text(node)
        if len(text) < _MIN_TEXT_LENGTH:
            continue
        inner = _trim_wrapper(node, len(text))
        if inner is not None:
            return _node_text(inner)
        return text

    return None


_USER_AGENT = "Mozilla/5.0 (compatible; Applire/1.0)"

# SSRF (RD-7, ADR-092 cl. 15): the reason a refused URL is reported with. The
# code stays `jd_fetch_failed`, so the UI shows its existing "paste it instead"
# path — no new screen, and the message names no internal detail.
_REFUSED_REASON = (
    "This address cannot be fetched by Applire. "
    "Please paste the job description manually."
)

_UNREADABLE_REASON = (
    "Could not extract job text from this page. "
    "Please paste the job description manually."
)

# Tier 2 never needs these to read a posting's text — not fetched at all.
_TIER2_SKIPPED_RESOURCES = frozenset({"image", "media", "font"})

# Tier 2's browser has no network of its own: every request the route sees is
# fetched by ``safe_get``, and the browser's own proxy is an address where
# nothing listens (loopback included), so a connection the route does not see
# (a WebSocket, a window the page opens, a worker) fails. WebRTC may send UDP
# only through that proxy, i.e. not at all; service workers are blocked and the
# route sits on the whole context (a popup is a new page of the same context).
_TIER2_NO_NETWORK_PROXY = {"server": "http://127.0.0.1:9", "bypass": "<-loopback>"}
_TIER2_BROWSER_ARGS = ("--force-webrtc-ip-handling-policy=disable_non_proxied_udp",)

#: A posting page gets this long in the browser, waiting for a free browser
#: included; then the scrape ends with the "paste it instead" answer.
TIER2_SECONDS = 60.0
#: At most this many posting browsers run at once in one process; a further
#: scrape waits for one to finish (within ``TIER2_SECONDS``).
TIER2_AT_ONCE = 2
_tier2_slots: dict[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]] = {}


def _tier2_slot() -> asyncio.Semaphore:
    """The posting-browser slots of the running event loop."""
    loop = asyncio.get_running_loop()
    held = _tier2_slots.get(loop)
    if held is None or held[0] != TIER2_AT_ONCE:
        for old in [lp for lp in _tier2_slots if lp.is_closed()]:
            del _tier2_slots[old]
        held = _tier2_slots[loop] = (TIER2_AT_ONCE, asyncio.Semaphore(TIER2_AT_ONCE))
    return held[1]


# Response headers that describe the ORIGINAL bytes; httpx hands back decoded
# content, so passing them through to Chromium would corrupt the body.
_HOP_HEADERS = frozenset({"content-encoding", "content-length", "transfer-encoding", "connection"})


async def _fetch_tier1(url: str) -> str | None:
    """Fetch *url* through the safe fetcher and extract text.

    Returns None on failure or thin content; re-raises ``UnsafeFetchRefused`` —
    a refused address must END the scrape, never fall through to tier 2.
    """
    try:
        response = await safe_get(
            url, timeout=15.0, headers={"User-Agent": _USER_AGENT}, refuse=_linkedin_refusal
        )
        response.raise_for_status()
        return _extract_text(response.text)
    except UnsafeFetchRefused:
        raise
    except Exception:
        return None


async def _tier2_route(route) -> None:  # noqa: ANN001 — playwright Route
    """Chromium's every request goes through the safe fetcher (RD-7, tier 2).

    GET requests are fetched by ``safe_get`` (resolved, checked, pinned, every
    redirect re-checked) and FULFILLED from its response — Chromium never
    resolves or connects to anything itself, so a DNS-rebinding answer cannot
    reach it. Other methods are aborted: a posting's text never needs a POST,
    and an aborted XHR leaves the server-rendered text in place. Images, media
    and fonts are aborted unfetched.
    """
    request = route.request
    if request.resource_type in _TIER2_SKIPPED_RESOURCES or request.method != "GET":
        await route.abort()
        return
    # #726 / adv-admin ADM-2b: Chromium's own requests (a JS or meta-refresh
    # navigation, an iframe) are judged by the switch too, on Chromium's URL.
    if (code := _linkedin_refusal(request.url)) is not None:
        hits = _tier2_refusals.get()
        if hits is not None and request.resource_type == "document":
            hits.append(code)
        await route.abort()
        return
    try:
        response = await safe_get(
            request.url, timeout=15.0, headers={"User-Agent": _USER_AGENT},
            refuse=_linkedin_refusal,
        )
    except PolicyRefused as exc:
        hits = _tier2_refusals.get()
        if hits is not None and request.resource_type == "document":
            hits.append(exc.code)
        await route.abort()
        return
    except Exception:  # noqa: BLE001 — refused, unreachable, timed out: never let it through
        await route.abort()
        return
    headers = {k: v for k, v in response.headers.items() if k.lower() not in _HOP_HEADERS}
    await route.fulfill(status=response.status_code, headers=headers, body=response.content)


async def _fetch_tier2(url: str) -> str | None:
    """Render *url* with Playwright Chromium and extract text.

    The URL is checked before Chromium starts; every request the page makes is
    routed through :func:`_tier2_route` (the safe fetcher), and whatever the
    route does not see fails at the browser's unreachable proxy. The whole
    render, the wait for a free browser included, ends after ``TIER2_SECONDS``.
    """
    from playwright.async_api import async_playwright

    await resolve_checked(url)  # raises UnsafeFetchRefused before any browser work

    hits: list[str] = []
    token = _tier2_refusals.set(hits)
    try:
        async with asyncio.timeout(TIER2_SECONDS), _tier2_slot(), async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                proxy=_TIER2_NO_NETWORK_PROXY,
                args=list(_TIER2_BROWSER_ARGS),
            )
            context = await browser.new_context(service_workers="block")
            await context.route("**/*", _tier2_route)
            page = await context.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                try:
                    await page.wait_for_selector(
                        _TIER2_WAIT_SELECTOR,
                        timeout=10_000,
                    )
                except Exception:
                    pass  # proceed with whatever is rendered
                html = await page.content()
                final_url = page.url
            except Exception:
                if hits:  # the navigation died on the switch, say so
                    raise PolicyRefused(url, hits[0]) from None
                raise
            finally:
                await browser.close()
    finally:
        _tier2_refusals.reset(token)
    if hits or _linkedin_refusal(final_url):
        raise PolicyRefused(final_url, hits[0] if hits else LINKEDIN_DISABLED_CODE)
    return _extract_text(html)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def scrape_job_url(url: str) -> str:
    """
    Return extracted job-description text for *url*.

    Raises:
        ValueError: if *url* is not a valid http(s) URL.
        ScraperError: if all tiers fail to extract usable text, or the URL (or
            a redirect hop) resolves to a refused address (RD-7, SF-SCRAPER.2).
    """
    _validate_url(url)
    # #726: the operator's switch is read per call (ADR-093 overlay), BEFORE any
    # fetch, at the one function both doors share.
    from applire.config import settings

    if _linkedin_refusal(url) is not None:
        raise ScraperError(url, _LINKEDIN_DISABLED_REASON, code=LINKEDIN_DISABLED_CODE)

    try:
        if not _requires_js(url):
            text = await _fetch_tier1(url)
            if text:
                return text
        text = await _fetch_tier2(url)
        if text:
            return text
    except PolicyRefused as exc:
        # #726: a redirect hop or a tier-2 navigation reached LinkedIn while off.
        raise ScraperError(url, _LINKEDIN_DISABLED_REASON, code=exc.code) from exc
    except UnsafeFetchRefused as exc:
        # RD-7: an internal / refused address ends here, on both tiers.
        raise ScraperError(url, _REFUSED_REASON) from exc
    except ScraperError:
        raise
    except Exception as exc:
        # The browser's own error text stays in the log (it can carry the page's
        # internals); the person and the agent get the "paste it instead" answer.
        logger.info("posting render failed (%s)", type(exc).__name__)
        clog.debug("posting render failed for %s: %s", url, exc)
        raise ScraperError(url, _UNREADABLE_REASON) from exc

    raise ScraperError(url, _UNREADABLE_REASON)

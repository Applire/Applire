# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""No page of an instance loads a font, stylesheet or script from another host
(#877). A browser that fetches a web font from a CDN sends the visitor's address
to that CDN before sign-in and without consent (LG München I, 3 O 17493/20).
Inter, Manrope and Material Symbols are npm packages bundled into the frontend
build and served by the instance.

The scan covers the frontend sources, the static files and both proxy
configurations. Tests (``__tests__``, ``*.test.*``) may name a foreign host as
input; shipped code may not. The proxies' ``font-src``/``style-src`` policy is
pinned in ``test_nginx_security_headers.py``; the browser-side check of a real
page is ``tests/iq/no-external-requests.spec.ts``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"

SCANNED_DIRS = [FRONTEND / "app", FRONTEND / "components", FRONTEND / "lib", FRONTEND / "public"]
SCANNED_FILES = [
    FRONTEND / "next.config.ts",
    FRONTEND / "package.json",
    ROOT / "nginx" / "self-hosted.conf",
    ROOT / "nginx" / "dev.conf",
]
SUFFIXES = {".ts", ".tsx", ".js", ".mjs", ".jsx", ".css", ".scss", ".html", ".svg", ".json", ".conf"}

# Font and asset CDNs a stylesheet, @import, <link> or <script> could point at.
FOREIGN_ASSET_HOST = re.compile(
    r"fonts\.googleapis\.com|fonts\.gstatic\.com|ajax\.googleapis\.com"
    r"|use\.typekit\.net|p\.typekit\.net|fonts\.bunny\.net|fonts\.cdnfonts\.com"
    r"|use\.fontawesome\.com|kit\.fontawesome\.com"
    r"|cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com|code\.jquery\.com",
    re.I,
)
# next/font/google downloads from Google at every build; the fonts come from npm.
NEXT_FONT_GOOGLE = re.compile(r"""@?next/font/google""")

# Structural check, whatever the host: an absolute URL in a place the browser
# LOADS from (not a link the person clicks). The host list above names the usual
# CDNs; this catches the one nobody listed (rsms.me, esm.sh, a bootstrap CDN).
ABSOLUTE = r"""(?:https?:)?//[^\s"'`)]+"""
LOADING_REFERENCES = [
    # <link href>, <script src>, <img src>, <iframe src>, <source src/srcSet>, …
    re.compile(
        r"<(?:link|script|img|iframe|source|video|audio|embed|object|image|use)\b[^>]*?"
        r"\b(?:href|src|srcSet|srcset|data|poster|xlinkHref)\s*=\s*\{?\s*[\"'`]" + ABSOLUTE,
        re.I | re.S,
    ),
    # CSS: url(…) and @import with an absolute URL
    re.compile(r"url\(\s*[\"']?" + ABSOLUTE, re.I),
    re.compile(r"@import\s+(?:url\(\s*)?[\"']" + ABSOLUTE, re.I),
    # JS: a module imported from another host
    re.compile(r"""(?:\bfrom\s+|\bimport\s*\(\s*|\bimport\s+)[\"'`]""" + ABSOLUTE),
]


def _loading_references(text: str) -> list[str]:
    return [m.group(0)[:120] for rx in LOADING_REFERENCES for m in rx.finditer(text)]


def _is_test_file(path: Path) -> bool:
    return "__tests__" in path.parts or ".test." in path.name or ".spec." in path.name


def _shipped_files() -> list[Path]:
    files = [f for f in SCANNED_FILES if f.exists()]
    for directory in SCANNED_DIRS:
        files += [
            p for p in directory.rglob("*")
            if p.is_file() and p.suffix in SUFFIXES and not _is_test_file(p)
        ]
    return sorted(files)


def test_the_scan_reads_the_files_that_loaded_fonts_from_google():
    """The two files that carried the Google URLs before #877 are in the scan."""
    scanned = set(_shipped_files())
    assert FRONTEND / "app" / "layout.tsx" in scanned
    assert FRONTEND / "app" / "globals.css" in scanned
    assert FRONTEND / "public" / "sw.js" in scanned


@pytest.mark.parametrize("path", _shipped_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_no_shipped_file_names_a_font_or_asset_cdn(path):
    text = path.read_text(errors="replace")
    hits = sorted(set(m.group(0) for m in FOREIGN_ASSET_HOST.finditer(text)))
    assert not hits, f"{path.relative_to(ROOT)} names {hits}"
    assert not NEXT_FONT_GOOGLE.search(text), f"{path.relative_to(ROOT)} imports next/font/google"
    loads = _loading_references(text)
    assert not loads, f"{path.relative_to(ROOT)} loads from another host: {loads}"


@pytest.mark.parametrize(
    "snippet",
    [
        '<link rel="stylesheet" href="https://rsms.me/inter/inter.css" />',
        '<link\n  rel="preconnect"\n  href="https://cdn.fontshare.com"\n/>',
        "<script src='//esm.sh/some-lib'></script>",
        '<img alt="" src={"https://example.net/logo.png"} />',
        "@import url('https://fonts.example.net/css?family=X');",
        '@import "https://cdn.example.net/x.css";',
        "src: url(https://cdn.example.net/f.woff2) format('woff2');",
        'import confetti from "https://esm.sh/canvas-confetti";',
        'const m = await import("https://cdn.example.net/m.js");',
    ],
)
def test_the_scan_catches_a_load_from_a_host_nobody_listed(snippet):
    assert _loading_references(snippet), snippet


@pytest.mark.parametrize(
    "snippet",
    [
        '<a href="https://github.com/Applire/Applire" target="_blank">docs</a>',
        'placeholder="https://www.stepstone.de/..."',
        '<link rel="manifest" href="/manifest.webmanifest" />',
        "src: url(./files/inter-latin-wght-normal.woff2) format('woff2-variations');",
        'import "@fontsource-variable/inter";',
        '<img src="/icons/icon-192.png" alt="" />',
    ],
)
def test_the_scan_spares_links_and_local_files(snippet):
    assert not _loading_references(snippet), snippet


def test_the_fonts_are_bundled_from_npm():
    """The three faces the UI uses come from pinned npm packages."""
    import json

    deps = json.loads((FRONTEND / "package.json").read_text())["dependencies"]
    for package in ("@fontsource-variable/inter", "@fontsource-variable/manrope", "material-symbols"):
        assert package in deps, package
    layout = (FRONTEND / "app" / "layout.tsx").read_text()
    for stylesheet in (
        "@fontsource-variable/inter",
        "@fontsource-variable/manrope",
        "material-symbols/outlined.css",
    ):
        assert f'import "{stylesheet}";' in layout, stylesheet


def test_the_image_carries_the_font_licences():
    """The font files ship inside the image, the packages' licence files do not
    (the standalone build copies ``public/``, not ``node_modules``). OFL 1.1 and
    Apache 2.0 both require the licence to travel with the font."""
    notice = (FRONTEND / "public" / "licenses" / "fonts.txt").read_text()
    for package in ("@fontsource-variable/inter", "@fontsource-variable/manrope", "material-symbols"):
        assert package in notice, package
    assert notice.count("SIL OPEN FONT LICENSE Version 1.1") >= 2
    assert "Apache License" in notice and "Version 2.0, January 2004" in notice

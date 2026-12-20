# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shipped reverse proxy stamps the same response headers on every answer:
pages, API and static files, errors included (``always``).

Read from both proxy configurations (the image's ``self-hosted.conf`` and the
dev stack's ``dev.conf``). No location block may carry its own ``add_header``:
nginx would then drop the server-level ones for that location.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

NGINX = Path(__file__).resolve().parents[2] / "nginx"
CONFIGS = ["self-hosted.conf", "dev.conf"]

EXPECTED = {
    "X-Content-Type-Options": '"nosniff"',
    "X-Frame-Options": '"SAMEORIGIN"',
    # Fonts and stylesheets come from the instance only (#877): a browser
    # refuses a font or stylesheet from any other host, so a visitor's address
    # cannot reach a font CDN even if a dependency or a local change adds one.
    # Inline styles stay allowed (React style attributes, Next's style tags).
    # No script-src: Next's inline scripts would need a per-request nonce.
    "Content-Security-Policy": (
        "\"frame-ancestors 'self'; font-src 'self'; style-src 'self' 'unsafe-inline'\""
    ),
}


def _server_block(text: str) -> str:
    return text[text.index("server {"):]


@pytest.mark.parametrize("name", CONFIGS)
def test_every_answer_carries_the_security_headers(name):
    server = _server_block((NGINX / name).read_text())
    found = {
        m.group(1): m.group(2)
        for m in re.finditer(r"^\s*add_header\s+(\S+)\s+(.+?)\s+always;", server, re.M)
    }
    assert found == EXPECTED


@pytest.mark.parametrize("name", CONFIGS)
def test_no_location_drops_the_server_headers(name):
    server = _server_block((NGINX / name).read_text())
    for block in re.findall(r"location\s+[^{]+\{([^}]*)\}", server):
        assert "add_header" not in block


@pytest.mark.parametrize("name", CONFIGS)
def test_the_proxy_does_not_name_its_version(name):
    assert re.search(r"^\s*server_tokens\s+off;", (NGINX / name).read_text(), re.M)


@pytest.mark.parametrize("name", CONFIGS)
def test_the_proxy_sets_no_referrer_policy_of_its_own(name):
    """The backend answers document and sign-in-link routes with
    ``Referrer-Policy: no-referrer``; a second, weaker policy added by the proxy
    would be read after it and win."""
    server = _server_block((NGINX / name).read_text())
    assert not re.search(r"^\s*(add_header|more_set_headers)\s+\S*Referrer-Policy", server, re.M | re.I)

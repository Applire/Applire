# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-097 am. 2026-12-11 (LG-1): the imprint and privacy links of an instance.

Only an absolute https URL is published; the public auth state carries both
(``None`` when unset or unpublishable); the startup names a bad key, never its value.
"""

from __future__ import annotations

import pytest

from applire.services import legal_links


@pytest.mark.parametrize(
    "value",
    [
        "https://applire.de/impressum.html",
        "https://applire.de/datenschutz-beta.html#kontakt",
        "HTTPS://Example.org/privacy?lang=de",
        "  https://example.org/imprint  ",
        "https://example.org:8443/imprint/",
        "https://münchen.de/impressum",
        "https://[2001:db8::1]/privacy",
    ],
)
def test_an_absolute_https_url_is_published(value):
    assert legal_links.published_url(value) == value.strip()


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "   ",
        "http://applire.de/impressum.html",
        "/impressum",
        "applire.de/impressum.html",
        "javascript:alert(1)",
        "JavaScript://example.org/%0Aalert(1)",
        "data:text/html,<b>x</b>",
        "https://",
        "https:///path-only",
        "https://user:pw@example.org/imprint",
        "https://exa mple.org/imprint",
        "https://example.org/imp\nrint",
        "https://example.org/\x7fimprint",
        "//example.org/imprint",
        "https://[::1/imprint",
        "https://a.b:99999/imprint",
        "https://a.b:abc/imprint",
        "https://a.b\u200b/imprint",
        "https://a.b/\u202eimprint",
        "https://a.b\\.evil.com/imprint",
        "https://./",
        "https://example.org/" + "x" * 2100,
    ],
)
def test_anything_else_counts_as_unset(value):
    assert legal_links.published_url(value) is None


def test_the_startup_warning_names_the_bad_key_and_never_its_value(monkeypatch):
    monkeypatch.setattr(legal_links.settings, "legal_imprint_url", "http://secret-looking.example/x")
    monkeypatch.setattr(legal_links.settings, "legal_privacy_url", "https://example.org/privacy")
    warning = legal_links.invalid_settings_warning()
    assert warning is not None
    assert "LEGAL_IMPRINT_URL" in warning and "LEGAL_PRIVACY_URL" not in warning
    assert "secret-looking" not in warning


def test_no_warning_when_unset_or_valid(monkeypatch):
    monkeypatch.setattr(legal_links.settings, "legal_imprint_url", "")
    monkeypatch.setattr(legal_links.settings, "legal_privacy_url", "https://example.org/privacy")
    assert legal_links.invalid_settings_warning() is None


@pytest.mark.asyncio
async def test_the_public_auth_state_carries_the_published_links(async_client, monkeypatch):
    monkeypatch.setattr(legal_links.settings, "legal_imprint_url", "https://example.org/imprint")
    monkeypatch.setattr(legal_links.settings, "legal_privacy_url", "javascript:alert(1)")
    body = (await async_client.get("/api/auth/state")).json()
    assert body["legal_imprint_url"] == "https://example.org/imprint"
    assert body["legal_privacy_url"] is None


@pytest.mark.asyncio
async def test_the_public_auth_state_is_null_when_unset(async_client, monkeypatch):
    monkeypatch.setattr(legal_links.settings, "legal_imprint_url", "")
    monkeypatch.setattr(legal_links.settings, "legal_privacy_url", "")
    body = (await async_client.get("/api/auth/state")).json()
    assert body["legal_imprint_url"] is None and body["legal_privacy_url"] is None

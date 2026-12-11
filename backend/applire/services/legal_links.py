# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The instance's legal links: imprint and privacy notice (ADR-097 am. 2026-12-11).

Core hosts no legal text. The operator points ``LEGAL_IMPRINT_URL`` and
``LEGAL_PRIVACY_URL`` at their own pages, and every page of the app links them
(the footer on the signed-out pages and in the shell, the photo consent).

Only an absolute ``https://`` URL is published (LG-1, cl. 2). Anything else —
empty, relative, ``http://``, ``javascript:``, a value with whitespace or
control characters — counts as unset: no link is rendered, and the startup
names the key (never the value) once.
"""

from __future__ import annotations

import unicodedata
from urllib.parse import urlsplit

from applire.config import settings

#: (env var, Settings field) of each legal link, in display order.
LEGAL_KEYS: tuple[tuple[str, str], ...] = (
    ("LEGAL_IMPRINT_URL", "legal_imprint_url"),
    ("LEGAL_PRIVACY_URL", "legal_privacy_url"),
)


#: A legal link longer than this is not a link anyone typed (browsers cope with
#: far more; the cap keeps a pasted blob out of every page).
MAX_URL_LENGTH = 2048


def _unsafe_char(ch: str) -> bool:
    """Whitespace, control, format (zero-width, bidi) and separator characters, and
    the backslash, which browsers read as ``/`` in an https URL."""
    return ch.isspace() or ch == "\\" or unicodedata.category(ch) in {"Cc", "Cf", "Zs", "Zl", "Zp"}


def published_url(value: str | None) -> str | None:
    """The value when it is an absolute https URL with a host, else ``None``."""
    if not value:
        return None
    candidate = value.strip()
    if not candidate or len(candidate) > MAX_URL_LENGTH or any(_unsafe_char(ch) for ch in candidate):
        return None
    try:
        parts = urlsplit(candidate)
        parts.port  # raises ValueError for a port out of range or not a number
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not parts.hostname or parts.hostname.strip(".") == "":
        return None
    if parts.username is not None or parts.password is not None:
        return None
    return candidate


def imprint_url() -> str | None:
    return published_url(settings.legal_imprint_url)


def privacy_url() -> str | None:
    return published_url(settings.legal_privacy_url)


def invalid_settings_warning() -> str | None:
    """One startup line naming each set-but-unpublishable key, or ``None``."""
    bad = [
        env
        for env, field in LEGAL_KEYS
        if (getattr(settings, field) or "").strip() and published_url(getattr(settings, field)) is None
    ]
    if not bad:
        return None
    return (
        f"{', '.join(bad)} is set but not an absolute https:// URL — the link is NOT shown "
        "on the instance's pages (ADR-097 am. 2026-12-11)."
    )

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Usage rows set aside for an implausible token figure (ADR-096 cl. 8, GB-1).

A provider call whose reported token figure cannot be real (negative, above the
column's 32-bit capacity, or above ``PLAUSIBLE_CALL_TOKENS``) is not counted
toward the day's instance cap: the usage sink zeroes the row's figures and hands
the call's details to ``record`` in the same transaction. The admin overview
reads them back with ``recent``.

Storage is the existing ``instance_state`` key ``usage.set_aside`` (no
migration): a list of at most ``KEPT`` entries, newest first. Numbers and opaque
ids only — no e-mail address is stored; the overview resolves it at read time.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from applire.services import instance_state

#: The most recent set-aside calls kept.
KEPT = 20
#: The overview shows entries of the last this many days (the usage tile's window).
SHOWN_DAYS = 30


async def record(db: AsyncSession, notes: list[dict[str, Any]]) -> None:
    """Prepend ``notes`` (oldest first as written) to the stored list. The
    caller commits. Never grows past ``KEPT``."""
    if not notes:
        return
    current = await instance_state.read_state(db, instance_state.KEY_USAGE_SET_ASIDE)
    kept = list(current) if isinstance(current, list) else []
    merged = (list(reversed(notes)) + kept)[:KEPT]
    await instance_state.write_state(db, instance_state.KEY_USAGE_SET_ASIDE, merged)


async def recent(db: AsyncSession, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """The stored entries of the last ``SHOWN_DAYS`` days, newest first, with
    ``at`` and ``user_id`` parsed. A malformed entry is skipped, never raised."""
    stored = await instance_state.read_state(db, instance_state.KEY_USAGE_SET_ASIDE)
    since = (now or datetime.now(timezone.utc)) - timedelta(days=SHOWN_DAYS)
    out: list[dict[str, Any]] = []
    for entry in stored if isinstance(stored, list) else []:
        try:
            at = datetime.fromisoformat(str(entry["at"]))
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            uid = uuid.UUID(entry["user_id"]) if entry.get("user_id") else None
            if at < since:
                continue
            out.append(
                {
                    "at": at,
                    "user_id": uid,
                    "stage": str(entry.get("stage") or ""),
                    "document_kind": str(entry.get("document_kind") or ""),
                    "provider": str(entry.get("provider") or ""),
                    "model": str(entry.get("model") or ""),
                    "field": str(entry.get("field") or ""),
                    "figure": int(entry["figure"]),
                }
            )
        except (KeyError, ValueError, TypeError):
            continue
    return out

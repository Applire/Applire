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

"Mark as read" (ruling H-3) is per admin: ``mark_read`` stores, under the key
``usage.set_aside.read``, the newest call that admin has read. ``recent`` with a
``viewer_id`` leaves out every call at or before that admin's mark, so a later
call shows again and other admins are unaffected.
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


def _aware(at: datetime) -> datetime:
    return at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at


async def _marks(db: AsyncSession) -> dict[str, str]:
    stored = await instance_state.read_state(db, instance_state.KEY_USAGE_SET_ASIDE_READ)
    return {str(k): str(v) for k, v in stored.items()} if isinstance(stored, dict) else {}


async def read_through(db: AsyncSession, viewer_id: uuid.UUID) -> datetime | None:
    """The newest set-aside call ``viewer_id`` marked as read, or None."""
    mark = (await _marks(db)).get(str(viewer_id))
    try:
        return _aware(datetime.fromisoformat(mark)) if mark else None
    except ValueError:
        return None


async def mark_read(
    db: AsyncSession, viewer_id: uuid.UUID, through: datetime, *, now: datetime | None = None
) -> datetime | None:
    """Mark every stored call up to ``through`` as read for ``viewer_id``. The
    mark never passes the newest stored call (a time in the future hides no call
    that has not happened yet) and never moves back. Marks older than the shown
    window hide nothing and are dropped. The caller commits. Returns the mark."""
    newest = max((r["at"] for r in await recent(db, now=now)), default=None)
    current = await read_through(db, viewer_id)
    mark = current
    if newest is not None:
        wanted = min(_aware(through), newest)
        mark = wanted if current is None or wanted > current else current
    since = (now or datetime.now(timezone.utc)) - timedelta(days=SHOWN_DAYS)
    marks = {}
    for uid, at in (await _marks(db)).items():
        try:
            if _aware(datetime.fromisoformat(at)) >= since:
                marks[uid] = at
        except ValueError:
            continue
    if mark is not None:
        marks[str(viewer_id)] = mark.isoformat()
    await instance_state.write_state(db, instance_state.KEY_USAGE_SET_ASIDE_READ, marks)
    return mark


async def recent(
    db: AsyncSession, *, now: datetime | None = None, viewer_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    """The stored entries of the last ``SHOWN_DAYS`` days, newest first, with
    ``at`` and ``user_id`` parsed. A malformed entry is skipped, never raised.
    With ``viewer_id``, the calls that admin marked as read are left out."""
    stored = await instance_state.read_state(db, instance_state.KEY_USAGE_SET_ASIDE)
    since = (now or datetime.now(timezone.utc)) - timedelta(days=SHOWN_DAYS)
    read = await read_through(db, viewer_id) if viewer_id is not None else None
    out: list[dict[str, Any]] = []
    for entry in stored if isinstance(stored, list) else []:
        try:
            at = _aware(datetime.fromisoformat(str(entry["at"])))
            uid = uuid.UUID(entry["user_id"]) if entry.get("user_id") else None
            if at < since or (read is not None and at <= read):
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

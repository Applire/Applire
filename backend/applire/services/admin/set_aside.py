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
``usage.set_aside.read``, the newest call that admin has read and when the admin
read it. ``recent`` with a ``viewer_id`` leaves out a call only when it ran at or
before that mark AND was stored before the admin read it: a later call shows
again, so does a call that ran earlier but was stored afterwards (a usage row
that waited in the queue), and other admins are unaffected.

Both keys are read for update (a row lock on Postgres), so two processes that
store a set-aside call, or an admin's mark, at the same moment keep each other's
entries.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from applire.models.instance_state import InstanceState
from applire.services import instance_state

#: The most recent set-aside calls kept.
KEPT = 20
#: The overview shows entries of the last this many days (the usage tile's window).
SHOWN_DAYS = 30


async def _read_for_update(db: AsyncSession, key: str) -> Any | None:
    """The stored value of ``key``, its row locked until the caller commits."""
    result = await db.execute(
        select(InstanceState.value).where(InstanceState.key == key).with_for_update()
    )
    return result.scalar_one_or_none()


async def record(db: AsyncSession, notes: list[dict[str, Any]]) -> None:
    """Prepend ``notes`` (oldest first as written) to the stored list, each
    stamped with the time it is stored. The caller commits. Never grows past
    ``KEPT``."""
    if not notes:
        return
    current = await _read_for_update(db, instance_state.KEY_USAGE_SET_ASIDE)
    kept = list(current) if isinstance(current, list) else []
    stored = datetime.now(timezone.utc).isoformat()
    merged = ([dict(n, stored=stored) for n in reversed(notes)] + kept)[:KEPT]
    await instance_state.write_state(db, instance_state.KEY_USAGE_SET_ASIDE, merged)


def _aware(at: datetime) -> datetime:
    return at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at


def _parse(at: Any) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(str(at))) if at else None
    except ValueError:
        return None


def _mark_of(value: Any) -> tuple[datetime | None, datetime | None]:
    """(through, read at) of one stored mark. A mark stored as a bare time
    (before the read time was kept) has no read time."""
    if isinstance(value, dict):
        return _parse(value.get("through")), _parse(value.get("read_at"))
    return _parse(value), None


async def _marks(db: AsyncSession, *, for_update: bool = False) -> dict[str, Any]:
    key = instance_state.KEY_USAGE_SET_ASIDE_READ
    stored = await (_read_for_update(db, key) if for_update else instance_state.read_state(db, key))
    return {str(k): v for k, v in stored.items()} if isinstance(stored, dict) else {}


async def _mark(db: AsyncSession, viewer_id: uuid.UUID) -> tuple[datetime | None, datetime | None]:
    return _mark_of((await _marks(db)).get(str(viewer_id)))


async def read_through(db: AsyncSession, viewer_id: uuid.UUID) -> datetime | None:
    """The newest set-aside call ``viewer_id`` marked as read, or None."""
    return (await _mark(db, viewer_id))[0]


async def mark_read(
    db: AsyncSession, viewer_id: uuid.UUID, through: datetime, *, now: datetime | None = None
) -> datetime | None:
    """Mark every stored call up to ``through`` as read for ``viewer_id``. The
    mark never passes the newest stored call (a time in the future hides no call
    that has not happened yet) and never moves back. Marks older than the shown
    window hide nothing and are dropped. The caller commits. Returns the mark."""
    stored_marks = await _marks(db, for_update=True)
    newest = max((r["at"] for r in await recent(db, now=now)), default=None)
    current = _mark_of(stored_marks.get(str(viewer_id)))[0]
    mark = current
    if newest is not None:
        wanted = min(_aware(through), newest)
        mark = wanted if current is None or wanted > current else current
    clock = now or datetime.now(timezone.utc)
    since = clock - timedelta(days=SHOWN_DAYS)
    marks = {}
    for uid, value in stored_marks.items():
        kept_through = _mark_of(value)[0]
        if kept_through is not None and kept_through >= since:
            marks[uid] = value
    if mark is not None:
        marks[str(viewer_id)] = {"through": mark.isoformat(), "read_at": clock.isoformat()}
    await instance_state.write_state(db, instance_state.KEY_USAGE_SET_ASIDE_READ, marks)
    return mark


def _was_read(
    entry: dict[str, Any], at: datetime, read: datetime | None, read_at: datetime | None
) -> bool:
    """The admin's mark covers this call: it ran at or before the mark, and it
    was stored before the admin read (an entry or a mark without a stored time
    is judged by the call time alone)."""
    if read is None or at > read:
        return False
    stored = _parse(entry.get("stored"))
    return read_at is None or stored is None or stored <= read_at


async def recent(
    db: AsyncSession, *, now: datetime | None = None, viewer_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    """The stored entries of the last ``SHOWN_DAYS`` days, newest first, with
    ``at`` and ``user_id`` parsed. A malformed entry is skipped, never raised.
    With ``viewer_id``, the calls that admin marked as read are left out."""
    stored = await instance_state.read_state(db, instance_state.KEY_USAGE_SET_ASIDE)
    since = (now or datetime.now(timezone.utc)) - timedelta(days=SHOWN_DAYS)
    read, read_at = await _mark(db, viewer_id) if viewer_id is not None else (None, None)
    out: list[dict[str, Any]] = []
    for entry in stored if isinstance(stored, list) else []:
        try:
            at = _aware(datetime.fromisoformat(str(entry["at"])))
            uid = uuid.UUID(entry["user_id"]) if entry.get("user_id") else None
            if at < since or _was_read(entry, at, read, read_at):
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

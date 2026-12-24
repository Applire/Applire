# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""No other write to a profile while an import runs for it (ADR-063 amended
2026-12-23, founder ruling TF-5).

An import reads the profile, waits minutes for the reconcile model calls, then
installs the merged profile whole. A change saved by another request in that
window was overwritten, history entries included (measured on SQLite and
PostgreSQL). This module holds the per-person "import in progress" state that
the profile writers consult:

* :func:`hold` / :func:`release` — counted, so nested and overlapping imports
  (an import job plus a resolve of a parked upload) keep the state until the
  last one ends. An import job's task holds it from its start, while it waits
  its turn too, and releases it in a ``finally``.
* :func:`merge_scope` — around every ``_apply_merge``: the per-person merge lock
  (two imports never overlap: each would install a profile read before the
  other's install), the state, and the exemption for the import's own writes.
* :func:`refuse_if_importing` — called by ``commit_ops``, the photo door and
  ``undo_last_merge`` before they change anything.

In process memory, like ``import_jobs._import_lock_for`` beside it: correct for
the single backend worker Community runs; a restart clears it, so a crash never
leaves a profile locked. A multi-worker deployment needs a DB-held marker.

An agent on the stdio door is a process of its own and does not see the state.
Its write is accepted; the install compares the row it read with the row as it
stands and merges once more (``ProfileMovedDuringImportError``).
"""
from __future__ import annotations

import asyncio
import contextvars
import uuid
import weakref
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass

#: Message shared by every door (REST 409 body, MCP ``invalid_input``).
IMPORT_IN_PROGRESS_MESSAGE = (
    "Your profile is being built from your uploaded CVs. You can change it again "
    "as soon as the import has finished."
)

_active: Counter[uuid.UUID] = Counter()

#: The people whose import merge runs in THIS context. A context variable, not
#: a flag: tasks spawned from the merge inherit it, a foreign request never does,
#: and keying by person means a merge can never exempt a write to someone else.
_exempt: contextvars.ContextVar[frozenset[uuid.UUID]] = contextvars.ContextVar(
    "applire_import_exempt", default=frozenset()
)

# Keyed by event loop (weakly) for the same reason as the import lock table: an
# asyncio.Lock is bound to its loop, and tests spin up a fresh loop per test.
_merge_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[uuid.UUID, asyncio.Lock]]" = (
    weakref.WeakKeyDictionary()
)


class ImportInProgressError(Exception):
    """A write to a profile whose import is running. Raised before anything is
    changed; the doors translate it (REST 409 ``import_in_progress``)."""

    error_code = "import_in_progress"

    def __init__(self, user_id: uuid.UUID) -> None:
        self.user_id = user_id
        super().__init__(IMPORT_IN_PROGRESS_MESSAGE)


def hold(user_id: uuid.UUID) -> None:
    _active[user_id] += 1


def release(user_id: uuid.UUID) -> None:
    if _active[user_id] <= 1:
        _active.pop(user_id, None)
    else:
        _active[user_id] -= 1


def import_running(user_id: uuid.UUID | None) -> bool:
    return user_id is not None and _active.get(user_id, 0) > 0


def refuse_if_importing(user_id: uuid.UUID | None) -> None:
    """Raise :class:`ImportInProgressError` when an import runs for ``user_id``
    and the caller is not that import's own merge."""
    if import_running(user_id) and user_id not in _exempt.get():
        raise ImportInProgressError(user_id)  # type: ignore[arg-type]


def merge_lock_for(user_id: uuid.UUID) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    locks = _merge_locks.setdefault(loop, {})
    lock = locks.get(user_id)
    if lock is None:
        lock = locks.setdefault(user_id, asyncio.Lock())
    return lock


@asynccontextmanager
async def merge_scope(user_id: uuid.UUID) -> AsyncIterator[None]:
    """The import's merge: one at a time per person, every other writer refused,
    the merge's own writes exempt. The state is held BEFORE waiting for the
    lock, so a queued merge already refuses other writers."""
    hold(user_id)
    try:
        async with merge_lock_for(user_id):
            token = _exempt.set(_exempt.get() | {user_id})
            try:
                yield
            finally:
                _exempt.reset(token)
    finally:
        release(user_id)


@dataclass(frozen=True)
class _ErasureWatch:
    user_id: uuid.UUID
    erasures: int
    import_job_id: uuid.UUID | None


#: Erasures per person since this process started (``services.erasure.erase``).
_erasures: Counter[uuid.UUID] = Counter()

_watch: contextvars.ContextVar[_ErasureWatch | None] = contextvars.ContextVar(
    "applire_import_erasure_watch", default=None
)


def note_erasure(user_id: uuid.UUID) -> None:
    _erasures[user_id] += 1


@contextmanager
def erasure_watch(user_id: uuid.UUID, import_job_id: uuid.UUID | None = None) -> Iterator[None]:
    """Remember where the import started, so nothing it stores can bring back a
    person erased since. Nested calls for the same person keep the outer watch:
    the start of the import counts, not the start of its merge."""
    held = _watch.get()
    if held is not None and held.user_id == user_id:
        yield
        return
    token = _watch.set(_ErasureWatch(user_id, _erasures[user_id], import_job_id))
    try:
        yield
    finally:
        _watch.reset(token)


async def refuse_if_erased(db) -> None:
    """Called in the transaction that stores what an import read, before it does.

    An import job's own row is the marker: an erasure deletes it in the same
    transaction as the profile, and before it. Locking the row here makes the two
    exclude each other across processes too: the row is gone and the import stops,
    or the erasure waits for this commit and then deletes what it wrote. An import
    without a job (the synchronous doors) has the in-process count only."""
    watch = _watch.get()
    if watch is None:
        return
    from applire.services.profile.commit import ProfileErasedDuringImportError

    if _erasures[watch.user_id] != watch.erasures:
        raise ProfileErasedDuringImportError()
    if watch.import_job_id is not None:
        from sqlalchemy import select

        from applire.models.import_job import CVImportJob

        row = (
            await db.execute(
                select(CVImportJob.id).where(CVImportJob.id == watch.import_job_id).with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            raise ProfileErasedDuringImportError()


def _reset_for_tests() -> None:
    _active.clear()
    _erasures.clear()

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many document generations run at once (adv/plans F2, ADR-096 cl. 8).

A generation's background render holds one database connection for its whole
run (minutes of model work), and every model call's usage row takes a second
one for a moment. One process has SQLAlchemy's default pool (5 + 10 overflow;
the image runs a single uvicorn worker). A person who starts many generations
at once — regenerations are free — used to take the whole pool: pool timeouts,
renders that died without a status, and the usage counter paused for everyone.

So a render waits for two slots BEFORE it opens its session (the precedent is
the per-user import lock, ``services/profile/import_jobs.py``): one per person
and document kind, and one of the process's few render slots. A waiting render
holds no connection and its record stays ``pending``, which is the truth. No
request is refused and nothing new is shown: the generations of one person run
one after another; other people's renders and every request keep their
connections.

What the person sees while a render waits: the record is ``pending``, so the
generation view keeps its progress state, exactly as for a render that has
just started. The wait is bounded: a render that has no slot after
``MAX_WAIT_SECONDS`` (8 min) gives up — it never runs, its record turns
``failed`` (the view offers the retry) — so it never runs after the reaper
(31 min) has failed it. The views' inline stale check never calls a render
failed while it waits or runs here (``unfinished_render_is_stale``, below). The debit of a generation is
committed in the request before the render is scheduled, so a waiting render
holds neither a connection nor the subject's advisory lock.

In-process only, like the import lock: one worker. The slot tables are keyed by
event loop (weakly), because an ``asyncio.Semaphore`` belongs to the loop it
was first used on; tests run a loop per test.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import functools
import inspect
import logging
import uuid
import weakref
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, TypeVar

#: Renders of one person and one document kind at a time.
PER_PERSON = 1
#: Renders of the whole process at a time. Each holds up to two connections,
#: so 4 renders use at most 8 of the pool's 15 and leave the rest to requests.
INSTANCE = 4
#: The longest a render waits for its slots; after that it gives up and its
#: record turns ``failed`` (``_give_up``).
MAX_WAIT_SECONDS = 8 * 60

logger = logging.getLogger(__name__)


class SlotWaitTimeout(Exception):
    """No slot within ``MAX_WAIT_SECONDS``: the render gives up and never runs."""

_State = dict[str, Any]
_tables: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _State]" = weakref.WeakKeyDictionary()

F = TypeVar("F", bound=Callable[..., Awaitable[Any]])


def _state() -> _State:
    loop = asyncio.get_running_loop()
    state = _tables.get(loop)
    if state is None:
        state = _tables.setdefault(loop, {"instance": asyncio.Semaphore(INSTANCE), "people": {}})
    return state


@contextlib.asynccontextmanager
async def render_slot(user_id: uuid.UUID | None, kind: str) -> AsyncIterator[None]:
    """Wait for the person's slot for ``kind``, then for an instance slot —
    together at most ``MAX_WAIT_SECONDS``, else :class:`SlotWaitTimeout`."""
    state = _state()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + MAX_WAIT_SECONDS
    sems: list[asyncio.Semaphore] = []
    if user_id is not None:
        key = (user_id, kind)
        sem = state["people"].get(key)
        if sem is None:
            sem = state["people"].setdefault(key, asyncio.Semaphore(PER_PERSON))
        sems.append(sem)
    sems.append(state["instance"])
    held: list[asyncio.Semaphore] = []
    try:
        for sem in sems:
            try:
                await asyncio.wait_for(sem.acquire(), max(0.0, deadline - loop.time()))
            except asyncio.TimeoutError:
                raise SlotWaitTimeout(kind) from None
            held.append(sem)
        yield
    finally:
        for sem in reversed(held):
            sem.release()


async def _give_up(kind: str, record_id: Any, user_id: uuid.UUID | None) -> None:
    """Mark a render that never got its slot ``failed`` (only while ``pending``:
    the person may have deleted it, a reaper may have ended it)."""
    await _mark_failed(
        kind, record_id, user_id, ("pending",), "Generation gave up waiting for a render slot"
    )


async def _settle(kind: str, record_id: Any, user_id: uuid.UUID | None) -> None:
    """After the render body has exited — returned or raised — a record that is
    still ``pending`` or ``generating`` belongs to a render that died before (or
    while) marking its own failure, e.g. a pool timeout while loading the
    record. It is marked ``failed`` (the view offers the retry); a ``ready`` or
    already ``failed`` record is left as it is."""
    await _mark_failed(
        kind, record_id, user_id, ("pending", "generating"),
        "The generation stopped before it finished", error_code="generation_failed",
    )


#: How long a failure mark is retried while the database is busy (a pool
#: timeout is the usual reason a render died), and the pause between tries.
SETTLE_SECONDS = 60.0
SETTLE_RETRY_SECONDS = 2.0
#: How long the shutdown waits for the renders' failure marks (one full settle,
#: its last try included). With the server's graceful timeout and the usage
#: drain it must fit the container's stop grace (tests/unit/test_compose_stop_grace.py).
SHUTDOWN_WAIT_SECONDS = SETTLE_SECONDS + 5.0


#: SQLSTATE classes of a database that is unreachable for now: 08 connection
#: exception, 53 insufficient resources (too many connections), 57 operator
#: intervention (shutting down, "the database system is starting up" 57P03).
_CONNECTION_SQLSTATE_CLASSES = ("08", "53", "57")


def _transient(exc: BaseException) -> bool:
    """The database is busy or unreachable for now (worth another try): a pool
    timeout, a lost, refused or not-yet-accepted connection — wrapped by
    SQLAlchemy or raised by the driver while connecting. A schema or data
    error is not."""
    from sqlalchemy.exc import DBAPIError, InterfaceError
    from sqlalchemy.exc import TimeoutError as PoolTimeout

    if isinstance(exc, (PoolTimeout, InterfaceError, TimeoutError, OSError)):
        return True
    if isinstance(exc, DBAPIError) and bool(exc.connection_invalidated):
        return True
    orig = getattr(exc, "orig", None)
    if isinstance(orig, OSError):  # e.g. a refused connection under OperationalError
        return True
    for source in (exc, orig):
        state = getattr(source, "sqlstate", None)
        if isinstance(state, str) and state[:2] in _CONNECTION_SQLSTATE_CLASSES:
            return True
    try:
        import asyncpg
    except ImportError:  # pragma: no cover — asyncpg is a hard dependency
        return False
    # The driver's own "connection is closed / does not exist" (no SQLSTATE).
    return any(
        isinstance(x, asyncpg.exceptions.InterfaceError) and not isinstance(x, ValueError)  # not its DataError
        for x in (exc, orig)
    )


async def _mark_failed(
    kind: str,
    record_id: Any,
    user_id: uuid.UUID | None,
    statuses: tuple[str, ...],
    message: str,
    *,
    error_code: str | None = None,
) -> None:
    if not isinstance(record_id, uuid.UUID) or user_id is None:
        return  # the stale-job reaper still ends it
    from sqlalchemy import update

    from applire.ownership import owner_context

    if kind == "cv":
        from applire.models.cv import GeneratedCV as Model
    else:
        from applire.models.cover_letter import GeneratedCoverLetter as Model
    values: dict[str, Any] = {"status": "failed", "error_message": message}
    if error_code is not None and hasattr(Model, "error_code"):
        values["error_code"] = error_code
    loop = asyncio.get_running_loop()
    deadline = loop.time() + SETTLE_SECONDS
    while True:
        try:
            from applire.db import session as db_session

            with owner_context(user_id):
                async with db_session.AsyncSessionLocal() as db:
                    await db.execute(
                        update(Model).where(Model.id == record_id, Model.status.in_(statuses)).values(**values)
                    )
                    await db.commit()
            return
        except Exception as exc:  # noqa: BLE001 — the reaper is the second line
            if not _transient(exc) or loop.time() + SETTLE_RETRY_SECONDS > deadline:
                logger.warning(
                    "could not mark the %s render %s failed (%s)", kind, record_id, type(exc).__name__,
                    exc_info=True,
                )
                _note_abandoned(kind, record_id)  # the view shows it failed (the reaper ends the row)
                return
        await asyncio.sleep(SETTLE_RETRY_SECONDS)


# ── a render's own connections (adv/plans re-probe 5, R5-1) ──────────────────
#
# A render cancelled while one of its writes is in flight must not leave that
# transaction open. SQLAlchemy answers the cancel by hard-closing the
# connection, but a second cancel landing inside that close (a stop cancels
# twice: uvicorn's graceful timeout, then ``end_renders``) leaves the driver's
# socket open: the connection stays ``idle in transaction`` holding the record's
# row until the process exits, and the failure mark waits on that lock. So the
# slot notes the driver connections the render checks out, and when the render
# ends by an exception or a cancel, every one it has not handed back healthy is
# closed at the socket — synchronously, so no further cancel can interrupt it;
# the server rolls the transaction back — BEFORE the failure mark is written.

#: The driver connections of the current render: pool record → driver connection.
_render_connections: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "applire_render_connections", default=None
)
_watching = False


def _watch_connections() -> None:
    """Pool events for every engine (the app's and a test's), registered once."""
    global _watching
    if _watching:
        return
    from sqlalchemy import event
    from sqlalchemy.pool import Pool

    def checked_out(dbapi_connection: Any, record: Any, _proxy: Any) -> None:
        held = _render_connections.get()
        if held is not None:
            held[record] = _driver(dbapi_connection)
            record.info["applire_render_connections"] = held
        else:
            record.info.pop("applire_render_connections", None)

    def checked_in(dbapi_connection: Any, record: Any) -> None:
        held = record.info.pop("applire_render_connections", None)
        if held is not None and dbapi_connection is not None:
            held.pop(record, None)  # handed back healthy (an invalidated one stays noted)

    event.listen(Pool, "checkout", checked_out)
    event.listen(Pool, "checkin", checked_in)
    _watching = True


def _driver(dbapi_connection: Any) -> Any:
    return getattr(dbapi_connection, "_connection", dbapi_connection)


def _end_connections(held: dict, kind: str, record_id: Any) -> None:
    """Close every connection the render did not hand back healthy (synchronous)."""
    for record, driver in list(held.items()):
        held.pop(record, None)
        ours = record.info.get("applire_render_connections") is held
        if ours:
            record.info.pop("applire_render_connections", None)
        if ours and record.dbapi_connection is not None and _driver(record.dbapi_connection) is driver:
            try:
                record.invalidate()  # still checked out: the pool lets go of it
            except Exception:  # noqa: BLE001 — the socket check below still runs
                logger.debug("%s render %s: invalidate failed", kind, record_id, exc_info=True)
        transport = getattr(driver, "_transport", None)
        if transport is not None and not transport.is_closing():
            transport.abort()  # the server sees the client gone and rolls back
            logger.info("%s render %s ended with a connection open; it was closed", kind, record_id)


def bounded_render(kind: str) -> Callable[[F], F]:
    """Decorate a background render whose first argument is its record id and
    whose ``user_id`` keyword names its person."""

    def decorate(fn: F) -> F:
        record_param = next(iter(inspect.signature(fn).parameters))  # the record id, by position or by name

        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            user_id = kwargs.get("user_id")
            if user_id is None:
                from applire.ownership import current_owner

                owner = current_owner()
                user_id = owner.user_id if owner is not None else None
            entered = cancelled = raised = False
            record_id = args[0] if args else kwargs.get(record_param)
            _watch_connections()
            held: dict = {}
            watch = _render_connections.set(held)
            key = _key(kind, record_id)
            _live[key] = _live.get(key, 0) + 1  # waiting or running here: never stale
            body = asyncio.current_task()
            if body is not None:
                _bodies.add(body)
            try:
                async with render_slot(user_id, kind):
                    entered = True
                    return await fn(*args, **kwargs)
            except SlotWaitTimeout:
                if entered:
                    raise
            except asyncio.CancelledError:  # a stop: uvicorn's graceful timeout, or end_renders
                cancelled = raised = True
                raise
            except BaseException:
                raised = True
                raise
            finally:
                _render_connections.reset(watch)  # the failure mark's own session is not the render's
                if raised and held:
                    _end_connections(held, kind, record_id)  # R5-1: before the mark, never after
                _bodies.discard(body)
                if _live.get(key, 0) <= 1:
                    _live.pop(key, None)
                else:
                    _live[key] -= 1
                if entered or cancelled:  # every exit after the slot, and a cancelled wait, ends the record
                    await _shielded(_settle(kind, record_id, user_id), f"{kind} {record_id}")
            logger.warning("%s render %s gave up: no render slot within %d s", kind, record_id, MAX_WAIT_SECONDS)
            await _shielded(_give_up(kind, record_id, user_id), f"{kind} {record_id}")
            return None

        wrapper.__applire_render_slot__ = kind  # type: ignore[attr-defined]
        return wrapper  # type: ignore[return-value]

    return decorate


# ── the inline stale check (adv/plans re-probe 3, R3-1) ──────────────────────
#
# A view polling an unfinished record must not call it failed while its render
# may still run. This process knows its own renders: one that waits here for a
# slot or runs here ends its record itself (give-up / settle), so it is never
# stale; one whose failure mark could not be written is over, so it is stale at
# once. Any other unfinished record may be rendered by another process (an
# agent's stdio process renders inline): it is stale only after the longest
# slot wait plus the longest measured render — the stale-job reaper's bound.

#: (kind, record id) of the renders waiting for a slot or running in this process.
_live: dict[tuple[str, str], int] = {}
#: Tasks whose render body (slot wait included) has not exited yet.
_bodies: set[asyncio.Task] = set()
#: Failure marks in flight, each in its own task so a second cancel of the
#: render (``end_renders``, ``asyncio.run`` at exit) cannot stop it.
_marks: set[asyncio.Task] = set()
#: (kind, record id) of renders whose failure mark could not be written (bounded).
_abandoned: dict[tuple[str, str], None] = {}
_ABANDONED_MAX = 10_000


def _key(kind: str, record_id: Any) -> tuple[str, str]:
    return (kind, str(record_id))


def stale_after_seconds() -> int:
    """The longest slot wait plus the longest render (the reaper's measured
    bound, CV render p99 x 3) — derived, never a literal of its own."""
    from applire.retention.worker import _STALE_CV_JOB_MINUTES

    return MAX_WAIT_SECONDS + _STALE_CV_JOB_MINUTES * 60


def unfinished_render_is_stale(kind: str, record_id: Any, created_at: Any, *, now: Any = None) -> bool:
    """For a record still ``pending``/``generating``: may the view call it
    failed? Never while this process waits for or runs its render."""
    from datetime import datetime, timedelta, timezone

    key = _key(kind, record_id)
    if key in _live:
        return False
    if key in _abandoned:
        return True
    if created_at is None:
        return False
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return created_at < now - timedelta(seconds=stale_after_seconds())


_abandoned_count = 0  # every mark that could not be written (the shutdown line)


def _note_abandoned(kind: str, record_id: Any) -> None:
    global _abandoned_count
    _abandoned_count += 1
    _abandoned[_key(kind, record_id)] = None
    while len(_abandoned) > _ABANDONED_MAX:
        _abandoned.pop(next(iter(_abandoned)))


async def rollback_quietly(db: Any, *, seconds: float = 10.0) -> None:
    """End the open transaction of a render that failed or was cancelled, within
    ``seconds``: roll back, and when that does not finish drop the session's
    connection (``invalidate``), so the server ends the transaction and releases
    the record's row lock. Never raises (a cancel of the caller still does)."""
    try:
        await asyncio.wait_for(db.rollback(), seconds)
    except asyncio.CancelledError:
        raise
    except BaseException:  # noqa: BLE001 — timeout or driver failure: discard the connection
        try:
            await asyncio.wait_for(db.invalidate(), seconds)
        except asyncio.CancelledError:
            raise
        except BaseException:  # noqa: BLE001
            logger.warning("could not end a failed render's transaction", exc_info=True)


async def _shielded(mark: Awaitable[None], label: str) -> None:
    task = asyncio.ensure_future(mark)
    task.set_name(f"render mark {label}")
    _marks.add(task)
    task.add_done_callback(_marks.discard)
    await asyncio.shield(task)


async def end_renders(timeout: float = SHUTDOWN_WAIT_SECONDS) -> int:
    """At shutdown (the lifespan, before the usage drain): cancel every render
    of this process that still runs or waits for its slot — uvicorn's graceful
    timeout has passed, or it cancelled them already — and wait, at most
    ``timeout`` seconds, until every render has exited and its failure mark is
    written. Returns how many are still unfinished (logged)."""
    ending = len(_bodies) + len(_marks)
    unmarked_before = _abandoned_count
    for task in list(_bodies):
        if not task.done():
            task.cancel()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while (_bodies or _marks) and loop.time() < deadline:
        await asyncio.sleep(0.05)
    left = len(_bodies) + len(_marks)
    if left:
        logger.warning(
            "shutdown: %d render(s) not ended within %.0f s (%s)", left, timeout,
            ", ".join(sorted(t.get_name() for t in _marks)) or "still running",
        )
    elif ending:
        unmarked = min(ending, _abandoned_count - unmarked_before)
        logger.info(
            "shutdown: %d render(s) stopped; %d marked failed, %d could not be marked",
            ending, ending - unmarked, unmarked,
        )
    return left


def reset_for_tests() -> None:
    _tables.clear()
    _live.clear()
    _abandoned.clear()
    _bodies.clear()
    _marks.clear()


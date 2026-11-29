# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The stale-job reaper never waits on a row lock (GB-2b).

SQLite has no row locks, so the lock behaviour itself is proven on PostgreSQL
(recorded in the run's report). Here: the statement's shape, the lock-timeout
statement on PostgreSQL only, a lock failure that skips the run, and that the
reaper still ends stale rows on a database without row locks.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError

from applire.retention import worker
from applire.models.cv import GeneratedCV


def _pg_sql(select_stmt) -> str:
    return str(select_stmt.compile(dialect=postgresql.dialect()))


def test_the_candidate_rows_are_selected_with_skip_locked():
    stmt = worker._unlocked_ids(GeneratedCV, GeneratedCV.status == "generating")
    assert "FOR UPDATE SKIP LOCKED" in _pg_sql(stmt)


@pytest.mark.asyncio
@pytest.mark.parametrize("reaper", ["_reap_stale_cv_jobs", "_reap_stale_cl_jobs"])
async def test_the_reaper_update_selects_only_unlocked_rows_on_postgresql(reaper):
    seen = []

    class _Db:
        def get_bind(self):
            return type("B", (), {"dialect": postgresql.dialect()})()

        async def execute(self, stmt):
            seen.append(str(stmt.compile(dialect=postgresql.dialect())))
            return type("R", (), {"rowcount": 0})()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    assert await getattr(worker, reaper)(_Db()) == 0
    assert seen[0].startswith("SET LOCAL lock_timeout")
    assert "FOR UPDATE SKIP LOCKED" in seen[1] and seen[1].lstrip().startswith("UPDATE")


@pytest.mark.asyncio
async def test_a_lock_timeout_skips_the_run_instead_of_failing_it():
    rolled = []

    class _Db:
        def get_bind(self):
            return type("B", (), {"dialect": postgresql.dialect()})()

        async def execute(self, stmt):
            if "lock_timeout" not in str(stmt):
                raise OperationalError("UPDATE", {}, Exception("canceling statement due to lock timeout"))
            return None

        async def commit(self):
            raise AssertionError("nothing to commit")

        async def rollback(self):
            rolled.append(1)

    assert await worker._reap_stale_cv_jobs(_Db()) == 0
    assert rolled == [1]


@pytest.mark.asyncio
async def test_a_database_without_row_locks_still_reaps_stale_rows(async_db):
    from applire import ownership
    from tests.support.isolation import OwnerWorld
    from tests.support.owners_1b import add_user

    owner = await add_user(async_db, email="reaper@example.org")
    with ownership.unscoped("tooling"):
        cv = await OwnerWorld(async_db, owner).cv()
        cv.status = "generating"
        cv.created_at = datetime.now(timezone.utc) - timedelta(days=1)
        await async_db.commit()
    with ownership.unscoped("retention"):
        assert await worker._reap_stale_cv_jobs(async_db) == 1
    await async_db.refresh(cv)
    assert cv.status == "failed" and "stale job reaper" in cv.error_message

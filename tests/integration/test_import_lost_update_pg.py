# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import guard (ADR-063 amended 2026-12-23, TF-5) on a real PostgreSQL,
several connections.

The import door (`services.profile._apply_merge`) reads the profile, awaits the
reconcile model calls (minutes on a real provider), then installs the merged
profile whole. Before TF-5 an edit another request committed inside that window
was overwritten (reproduced here first: notice period and phone gone, merge
reported ``applied``). The scenarios are the unit suite's
(``tests/unit/_import_guard_scenarios.py``), run on PostgreSQL's isolation and
timestamps instead of SQLite's.

Runs only against a throwaway ``…_test`` database named by
``APPLIRE_PG_TEST_URL`` (DROPS the public schema), with ``--noconftest``::

    docker run -d --rm --name tf1-lostupdate-pg -e POSTGRES_PASSWORD=proof \\
        -e POSTGRES_DB=lostupdate_test -p 55511:5432 pgvector/pgvector:pg16
    APPLIRE_PG_TEST_URL=postgresql+asyncpg://postgres:proof@127.0.0.1:55511/lostupdate_test \\
        LLM_PROVIDER=mistral PYTHONPATH=backend \\
        python3 -m pytest tests/integration/test_import_lost_update_pg.py --noconftest -q
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

PG_URL = os.environ.get("APPLIRE_PG_TEST_URL", "")
if PG_URL:
    os.environ.setdefault("DATABASE_URL", PG_URL)
BACKEND = Path(__file__).resolve().parents[2] / "backend"

# Module-level, not a mark: the scenarios import the app, which needs a database
# URL, so without one this file must stop before that import (the CI step that
# collects all of tests/integration/ has none).
if not PG_URL or not PG_URL.rsplit("/", 1)[-1].endswith("_test"):
    pytest.skip(
        "APPLIRE_PG_TEST_URL (a throwaway …_test PostgreSQL DB) not set",
        allow_module_level=True,
    )


def _alembic_head() -> None:
    env = {**os.environ, "DATABASE_URL": PG_URL, "PYTHONPATH": str(BACKEND)}
    env.setdefault("LLM_PROVIDER", "mistral")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND, env=env, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.fixture(scope="module")
def migrated():
    from sqlalchemy.ext.asyncio import create_async_engine

    async def _reset():
        eng = create_async_engine(PG_URL)
        async with eng.begin() as conn:
            await conn.execute(sa.text("DROP SCHEMA public CASCADE"))
            await conn.execute(sa.text("CREATE SCHEMA public"))
        await eng.dispose()

    asyncio.run(_reset())
    _alembic_head()


_UNIT = str(Path(__file__).resolve().parents[1] / "unit")
if _UNIT not in sys.path:
    sys.path.insert(0, _UNIT)

import _import_guard_scenarios as sc  # noqa: E402

SCENARIOS = [
    sc.foreign_write_refused,
    sc.write_in_flight_remerged,
    sc.moved_twice_fails,
    sc.merge_starts_from_the_row_not_the_session_cache,
    sc.two_imports_serialised,
    sc.first_import_sees_a_created_profile,
    sc.released_after_failure,
    sc.erased_during_import_is_not_recreated,
    sc.tombstoned_during_import_is_not_recreated,
    sc.erased_between_the_two_attempts_is_not_recreated,
    sc.a_job_that_is_not_erased_stores_the_profile,
    sc.erased_while_reading_stays_erased,
    sc.erased_by_another_process_while_reading_stays_erased,
    sc.erased_while_reading_parks_no_upload,
    sc.erased_during_an_import_without_a_job_stays_erased,
    sc.an_import_after_an_erasure_is_a_normal_first_import,
    sc.erasure_waits_for_the_install_and_removes_it,
]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda f: f.__name__)
def test_import_guard_on_postgres(migrated, monkeypatch, scenario):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    sc.patch_embeddings(monkeypatch)

    async def main():
        eng = create_async_engine(PG_URL, pool_size=6)
        try:
            await scenario(async_sessionmaker(eng, expire_on_commit=False))
        finally:
            await eng.dispose()

    asyncio.run(main())

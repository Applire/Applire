# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""No other write to a profile while an import runs for it (ADR-063 amended
2026-12-23, founder ruling TF-5).

Before: an edit saved while an import's reconcile call ran was overwritten by
the merged profile the import installed whole. Now (1) a write from another
request is refused while the import runs, (2) two imports never overlap, and
(3) a write already in flight when the import began makes the import merge once
more instead of overwriting it.

The scenarios live in ``_import_guard_scenarios`` so the PostgreSQL lane runs the
same code (``tests/integration/test_import_lost_update_pg.py``).
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import sys
from pathlib import Path

_here = str(Path(__file__).parent)
if _here not in sys.path:
    sys.path.insert(0, _here)

import _import_guard_scenarios as sc  # noqa: E402


@pytest_asyncio.fixture
async def factory(tmp_path, monkeypatch):
    from applire.db.session import Base
    import applire.models  # noqa: F401 — every table on the metadata

    sc.patch_embeddings(monkeypatch)
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'tf5.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_foreign_write_during_the_merge_is_refused_and_nothing_is_lost(factory):
    await sc.foreign_write_refused(factory)


@pytest.mark.asyncio
async def test_a_write_in_flight_when_the_import_began_makes_it_merge_again(factory):
    await sc.write_in_flight_remerged(factory)


@pytest.mark.asyncio
async def test_a_profile_that_moves_twice_fails_the_file_and_writes_nothing(factory):
    await sc.moved_twice_fails(factory)


@pytest.mark.asyncio
async def test_a_merge_starts_from_the_row_not_a_cached_copy(factory):
    await sc.merge_starts_from_the_row_not_the_session_cache(factory)


@pytest.mark.asyncio
async def test_two_imports_never_overlap(factory):
    await sc.two_imports_serialised(factory)


@pytest.mark.asyncio
async def test_a_first_import_does_not_overwrite_a_profile_created_meanwhile(factory):
    await sc.first_import_sees_a_created_profile(factory)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["erased", "tombstoned"])
async def test_a_profile_erased_during_the_import_is_not_recreated(factory, scenario):
    await getattr(sc, f"{scenario}_during_import_is_not_recreated")(factory)


@pytest.mark.asyncio
async def test_a_profile_erased_before_the_re_merge_is_not_recreated(factory):
    await sc.erased_between_the_two_attempts_is_not_recreated(factory)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", [
    "a_job_that_is_not_erased_stores_the_profile",
    "erased_while_reading_stays_erased",
    "erased_by_another_process_while_reading_stays_erased",
    "erased_while_reading_parks_no_upload",
    "erased_during_an_import_without_a_job_stays_erased",
    "an_import_after_an_erasure_is_a_normal_first_import",
])
async def test_an_erasure_while_the_file_is_read_is_final(factory, scenario):
    await getattr(sc, scenario)(factory)


@pytest.mark.asyncio
async def test_the_guard_is_released_when_the_merge_fails(factory):
    await sc.released_after_failure(factory)


def test_the_exemption_is_per_person():
    sc.exemption_is_per_person()


@pytest_asyncio.fixture
async def rest_client():
    from unittest.mock import AsyncMock, MagicMock

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from applire.auth import get_auth_provider
    from applire.db.session import Base, get_db
    from applire.main import _import_in_progress_handler
    from applire.models.profile import MasterProfile
    from applire.models.user import User
    from applire.routers.profile import router
    from applire.services.profile.import_guard import ImportInProgressError
    from tests.support.owners import HARNESS_USER_ID
    from tests.support.profile_factory import make_master_profile

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(
            c, tables=[MasterProfile.__table__, User.__table__]))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add(make_master_profile(profile_json={"personal_info": {"name": "Anna Bauer"}}))
        await session.commit()
        app = FastAPI()
        app.include_router(router)
        app.add_exception_handler(ImportInProgressError, _import_in_progress_handler)
        app.dependency_overrides[get_db] = lambda: session
        auth = MagicMock()
        auth.get_current_user = AsyncMock(return_value=MagicMock(id=HARNESS_USER_ID))
        app.dependency_overrides[get_auth_provider] = lambda: auth
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac, HARNESS_USER_ID
    await engine.dispose()


@pytest.mark.asyncio
async def test_rest_answers_409_import_in_progress_while_an_import_runs(rest_client):
    from applire.services.profile import import_guard

    client, uid = rest_client
    import_guard.hold(uid)
    try:
        put = await client.put("/api/profile/availability", json={"text": "Ab sofort"})
        undo = await client.post("/api/profile/undo-last-merge")
    finally:
        import_guard.release(uid)
    assert put.status_code == 409, put.text
    assert put.json()["detail"]["error_code"] == "import_in_progress"
    assert undo.status_code == 409, undo.text
    assert undo.json()["detail"]["error_code"] == "import_in_progress"
    # Nothing was written; after the import the same request goes through.
    assert (await client.get("/api/profile")).json()["profile"].get("availability") is None
    ok = await client.put("/api/profile/availability", json={"text": "Ab sofort"})
    assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_a_section_save_answers_409_not_500_while_an_import_runs(rest_client):
    """Adversarial run 2026-12-24: this route's catch-all turned the refusal
    into a 500, so the person saw a server error instead of the reason."""
    from applire.services.profile import import_guard

    client, uid = rest_client
    import_guard.hold(uid)
    try:
        r = await client.patch("/api/profile/skills", json=[{"name": "Python"}])
    finally:
        import_guard.release(uid)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_code"] == "import_in_progress"


def test_the_shared_catch_all_hands_the_refusal_on():
    import uuid as _uuid

    from applire.internal_errors import internal_server_error
    from applire.services.profile.import_guard import ImportInProgressError

    refusal = ImportInProgressError(_uuid.uuid4())
    assert internal_server_error(refusal, where="test") is refusal
    assert internal_server_error(RuntimeError("x"), where="test").status_code == 500


def test_every_router_catch_all_goes_through_the_shared_function():
    """The one place that lets the refusal through covers every route only while
    no router builds its own 500 in an ``except Exception``."""
    import ast
    from pathlib import Path

    routers = Path(__file__).resolve().parents[2] / "backend" / "applire" / "routers"
    seen, own = 0, []
    for path in sorted(routers.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ExceptHandler):
                continue
            if node.type is not None and getattr(node.type, "id", "") != "Exception":
                continue
            if not any(isinstance(n, ast.Raise) for n in ast.walk(node)):
                continue
            seen += 1
            if "internal_server_error" not in ast.unparse(node):
                own.append(f"{path.name}:{node.lineno}")
    assert seen > 20, "the scan found no catch-alls: it looks in the wrong place"
    assert own == []


@pytest.mark.asyncio
async def test_the_agent_door_answers_invalid_input_while_an_import_runs():
    import uuid as _uuid
    from unittest.mock import AsyncMock, MagicMock, patch

    from applire.mcp.server import mcp
    from applire.services.profile.import_guard import ImportInProgressError

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=AsyncMock())
    cm.__aexit__ = AsyncMock(return_value=False)
    uid = _uuid.uuid4()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uid)),
        patch("applire.mcp.server._owned", AsyncMock()),
        patch(
            "applire.mcp.server.cv_svc.get_cv_ats_report",
            AsyncMock(side_effect=ImportInProgressError(uid)),
        ),
    ):
        with pytest.raises(Exception) as caught:
            await mcp.call_tool("get_cv_ats_report", {"cv_id": str(_uuid.uuid4())})
    # The agent reads the reason, not the generic internal-error text the
    # wrapper gives an exception it does not know.
    assert "uploaded CVs" in str(caught.value), str(caught.value)

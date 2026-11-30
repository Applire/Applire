# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING SG-9 (founder, 2026-11-30): an import whose merge timed out is tried
once more automatically; when the second try fails too, the person is told it
was tried twice, at both doors.

* Web door: the async import poll (``GET /api/profile/import-jobs/{id}``)
  carries ``retried: true`` beside the unchanged ``error_code`` (``llm_timeout``),
  persisted on the job row so a reload reads the same.
* Agent door: ``import_cv`` answers the not-saved sentence plus "an automatic
  second try also failed. Retry the import later."

Both are driven with the real reconcile core (two timeouts from a provider
double), through the route and through ``mcp.call_tool`` (pydantic and FastMCP
are the seams a field can be dropped at).
"""
from __future__ import annotations

import contextlib
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from applire.db.session import Base
from applire.exceptions import LLMResponseParseError, LLMTimeoutError, ReconcileFailedError
from applire.models.import_job import CVImportJob
from applire.ownership import owner_context
from applire.schemas.profile import MasterProfileData
from applire.services.profile.import_jobs import create_import_job, run_import_job_background
from applire.services.profile.reconcile.engine import reconcile
from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse: the MCP door signs its links

UID = uuid.uuid4()
_EMPTY = {"ops": [], "ambiguities": [], "denials": []}


class _Queue:
    def __init__(self, items: list[Any]) -> None:
        self.items = list(items)
        self.calls = 0

    async def aparse_json(self, prompt: str, **kwargs: Any) -> Any:
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


async def _merge_failing(source: str, *items: Any) -> None:
    """The real reconcile core, as the import's merge calls it, on a double."""
    await reconcile(MasterProfileData(), {"skills": []}, source, _Queue(list(items)))


# ── the core sets the fact ──────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["cv_upload", "cv_paste", "linkedin_import", "xing_import"])
async def test_an_import_merge_that_timed_out_twice_says_it_was_retried(source: str) -> None:
    with pytest.raises(ReconcileFailedError) as info:
        await _merge_failing(source, LLMTimeoutError("t1"), LLMTimeoutError("t2"))
    assert info.value.retried is True


@pytest.mark.asyncio
async def test_a_turn_that_timed_out_was_not_retried() -> None:
    with pytest.raises(ReconcileFailedError) as info:
        await _merge_failing("interview", LLMTimeoutError("t1"), dict(_EMPTY))
    assert info.value.retried is False
    # The receipt counts the attempts it made (one: B4-4), never "twice".
    assert "after 1 attempt(s)" in str(info.value)


@pytest.mark.asyncio
async def test_a_merge_failing_twice_without_a_timeout_is_not_a_timeout_retry() -> None:
    with pytest.raises(ReconcileFailedError) as info:
        await _merge_failing("cv_upload", LLMResponseParseError("x"), LLMResponseParseError("y"))
    assert info.value.retried is False


# ── web door: the poll route ───────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _act_as_uid():
    with owner_context(UID):
        yield


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[CVImportJob.__table__]))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def client(factory):
    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers.profile import router

    app = FastAPI()
    app.include_router(router)

    async def _get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=UID))
    app.dependency_overrides[get_auth_provider] = lambda: auth
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def _poll_after(factory, client, failure) -> dict:
    async with factory() as db:
        job = await create_import_job(db, filename="cv.pdf", user_id=UID)
    with patch("applire.services.profile.import_jobs.get_provider"), patch(
        "applire.services.profile.import_jobs.get_storage"
    ), patch("applire.services.profile.import_jobs.get_ocr_extractor"), patch(
        "applire.services.profile.upload_cv", new=AsyncMock(side_effect=failure)
    ):
        await run_import_job_background(
            job.id, b"%PDF-1.4", "cv.pdf", "application/pdf", user_id=UID, session_factory=factory
        )
    r = await client.get(f"/api/profile/import-jobs/{job.id}")
    assert r.status_code == 200
    return r.json()


@pytest.mark.asyncio
async def test_web_poll_says_a_twice_timed_out_import_was_retried(factory, client) -> None:
    async def _upload(*args, **kwargs):
        await _merge_failing("cv_upload", LLMTimeoutError("t1"), LLMTimeoutError("t2"))

    body = await _poll_after(factory, client, _upload)
    assert body["status"] == "failed"
    assert body["error_code"] == "llm_timeout"
    assert body["retried"] is True


@pytest.mark.asyncio
async def test_web_poll_an_extraction_timeout_is_not_called_retried(factory, client) -> None:
    body = await _poll_after(factory, client, LLMTimeoutError("extraction timed out"))
    assert body["error_code"] == "llm_timeout"
    assert body["retried"] is False


# ── agent door: import_cv through mcp.call_tool ────────────────────────────


@contextlib.contextmanager
def _agent(failure):
    from applire.mcp import server

    @contextlib.asynccontextmanager
    async def _db():
        yield MagicMock(name="db")

    person = MagicMock(id=UID)
    with patch.object(server.mcp_identity, "bound", return_value=None), patch.object(
        server.mcp_identity, "revalidate", AsyncMock(return_value=person)
    ), patch.object(server, "get_db", _db), patch(
        "applire.services.instance_settings.refresh", AsyncMock(return_value={})
    ), patch.object(server, "_current_user_id", AsyncMock(return_value=UID)), patch.object(
        server, "_count_agent_import", AsyncMock(return_value=None)
    ), patch.object(server, "get_provider", MagicMock(name="factory")), patch.object(
        server, "get_storage", MagicMock(name="storage")
    ), patch.object(server.profile_svc, "import_from_text", AsyncMock(side_effect=failure)), patch.object(
        server.profile_svc, "import_from_pdf", AsyncMock(side_effect=failure)
    ):
        yield server


def _agent_text(exc: BaseException) -> str:
    message = str(exc)
    prefix = "Error executing tool import_cv: "
    assert message.startswith(prefix), message
    return message[len(prefix):]


_AGENT_DOORS = {
    "text": {"text": "Emma Beispiel, Backend Engineer"},
    "pdf": {"file_base64": "JVBERi0xLjQgc3ludGhldGlj", "filename": "emma.pdf"},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("door", sorted(_AGENT_DOORS))
async def test_agent_import_says_an_automatic_second_try_also_failed(door: str) -> None:
    async def _import(*args, **kwargs):
        await _merge_failing("cv_paste", LLMTimeoutError("t1"), LLMTimeoutError("t2"))

    with _agent(_import) as server:
        with pytest.raises(Exception) as info:
            await server.mcp.call_tool("import_cv", _AGENT_DOORS[door])
    assert _agent_text(info.value) == (
        "The import was not saved — nothing was stored; an automatic second try also "
        "failed. Retry the import later."
    )


@pytest.mark.asyncio
async def test_agent_import_without_a_timeout_retry_keeps_the_existing_sentence() -> None:
    async def _import(*args, **kwargs):
        await _merge_failing("cv_paste", LLMResponseParseError("x"), LLMResponseParseError("y"))

    with _agent(_import) as server:
        with pytest.raises(Exception) as info:
            await server.mcp.call_tool("import_cv", {"text": "Emma Beispiel, Backend Engineer"})
    assert _agent_text(info.value) == "The import was not saved — nothing was stored; retry the import."

# Copyright (C) 2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.
"""Bug #861 (Sorbet security-and-gate-2, wave 3 item 2): a second import whose
summary differs from the stored one was dropped without a question.

Half A is the merge prompt: rule 10 asked for set_summary only on an empty
slot, so the model never emitted it for a filled one (0 of 7 captured second
imports with a differing summary on the 2026-11-30 gate set; 27 of 30 replays
with the rewritten prompt). Half B is already built: the applier parks a
differing summary from a document import as a keep-mine / take-the-new-one
question, the act RULING SG-16 names for the other filled fields; it is asked
in the profile review at both doors and stops no generation. Pinned here
through the upload door's real writer (``_apply_merge``), the REST route and
the agent door (``mcp.call_tool``). Synthetic persona only."""

from __future__ import annotations

import copy
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.support.profile_factory import HARNESS_USER_ID, make_master_profile, retire_live_profiles

STORED_DE = "Controllerin mit neun Jahren Erfahrung im Mittelstand."
NEW_DE = "Neun Jahre Controlling im Maschinenbau, Schwerpunkt Abschluss und Planung."
NEW_EN = "Nine years of controlling in mechanical engineering."


def _profile() -> dict:
    return {
        "personal_info": {"name": "Katrin Beispiel", "email": "katrin@example.de"},
        "professional_summary": {"de": STORED_DE},
        "work_experience": [{"company": "Beispiel Maschinenbau GmbH", "role": "Controllerin", "start_date": "2019-01"}],
    }


def _incoming() -> dict:
    return {"personal_info": {"name": "Katrin Beispiel"},
            "professional_summary": {"de": NEW_DE, "en": NEW_EN},
            "work_experience": [{"company": "Beispiel Maschinenbau GmbH", "role": "Controllerin",
                                 "start_date": "2019-01"}]}


OPS = [{"op": "set_summary", "lang": "de", "text": NEW_DE}, {"op": "set_summary", "lang": "en", "text": NEW_EN}]


@pytest_asyncio.fixture
async def db():
    import importlib
    import pkgutil

    import applire.models  # noqa: F401

    for _m in pkgutil.iter_modules(applire.models.__path__):
        importlib.import_module(f"applire.models.{_m.name}")
    from applire.db.session import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


class _Provider:
    def __init__(self, ops):
        self.reply = {"ops": ops, "ambiguities": [], "denials": []}

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            return copy.deepcopy(self.reply)
        return {"approved": True}

    async def acomplete(self, prompt, **kw):
        return "unused"


async def _seed(db):
    await retire_live_profiles(db)
    db.add(make_master_profile(profile_json=_profile()))
    await db.commit()


async def _vault(db) -> dict:
    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    return [r for r in rows if (r.profile_json or {}).get("work_experience")][-1].profile_json


async def _import(db, source="cv_upload", ops=None):
    from applire.providers.embedding.noop import NoopEmbeddingProvider
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _apply_merge

    return await _apply_merge(
        db, MasterProfileData.model_validate(_incoming()), source=source,
        emb_provider=NoopEmbeddingProvider(), provider=_Provider(OPS if ops is None else ops),
        user_id=HARNESS_USER_ID,
    )


def _open(pj) -> list[dict]:
    return [c for c in (pj.get("metadata") or {}).get("pending_conflicts") or [] if not c.get("resolved")]


async def _client(db):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers.profile import router

    app = FastAPI()
    app.include_router(router)

    async def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=HARNESS_USER_ID))
    app.dependency_overrides[get_auth_provider] = lambda: auth
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers={"Origin": "http://test"})


async def _call(db, tool, args):
    from applire.mcp.server import mcp

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider", return_value=_Provider([])),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=HARNESS_USER_ID)),
    ):
        out = await mcp.call_tool(tool, args)
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["cv_upload", "cv_paste", "linkedin_import", "xing_import"])
async def test_a_differing_summary_is_asked_and_an_empty_language_is_filled(db, source):
    await _seed(db)
    await _import(db, source)
    pj = await _vault(db)
    assert pj["professional_summary"]["de"] == STORED_DE  # kept until the person answers
    assert pj["professional_summary"]["en"] == NEW_EN  # an empty slot is simply filled
    assert [(c["section"], c["existing_value"], c["incoming_value"]) for c in _open(pj)] == [
        ("professional_summary", STORED_DE, NEW_DE)]


@pytest.mark.asyncio
@pytest.mark.parametrize("ops", [[], OPS[:1], OPS[1:]], ids=["model-emits-none", "model-emits-de", "model-emits-en"])
async def test_the_documents_summary_reaches_the_applier_whatever_the_model_emitted(db, ops):
    """Category C (prompt-first): the rewritten rule 10 asks for set_summary for
    every language the document has, also on a filled slot, and the model still
    left it out in 6 of 30 replays (prompt v6, n = 5). The summary is the
    document's own text, a fact like a certificate (#190's union): the import
    bridge hands every language the batch left out to the same applier."""
    await _seed(db)
    await _import(db, ops=ops)
    pj = await _vault(db)
    assert pj["professional_summary"] == {"de": STORED_DE, "en": NEW_EN}
    assert [(c["existing_value"], c["incoming_value"]) for c in _open(pj)] == [(STORED_DE, NEW_DE)]


@pytest.mark.asyncio
async def test_a_document_summary_equal_to_the_stored_one_asks_nothing(db):
    from applire.providers.embedding.noop import NoopEmbeddingProvider
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _apply_merge

    await _seed(db)
    same = _incoming()
    same["professional_summary"] = {"de": "  " + STORED_DE}
    await _apply_merge(db, MasterProfileData.model_validate(same), source="cv_upload",
                       emb_provider=NoopEmbeddingProvider(), provider=_Provider([]), user_id=HARNESS_USER_ID)
    pj = await _vault(db)
    assert pj["professional_summary"]["de"] == STORED_DE
    assert _open(pj) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, expect", [("existing", STORED_DE), ("incoming", NEW_DE)])
async def test_the_web_route_answers_the_summary_question(db, answer, expect):
    await _seed(db)
    await _import(db)
    cid = _open(await _vault(db))[0]["conflict_id"]
    async with await _client(db) as client:
        r = await client.post(f"/api/profile/conflicts/{cid}/resolve", json={"resolution": answer})
    assert r.status_code == 200, r.text
    pj = await _vault(db)
    assert pj["professional_summary"]["de"] == expect
    assert _open(pj) == []


@pytest.mark.asyncio
async def test_the_agent_door_asks_it_in_the_profile_review(db):
    await _seed(db)
    await _import(db)
    started = await _call(db, "run_interview", {})
    assert STORED_DE in started["first_question"] and NEW_DE in started["first_question"]
    await _call(db, "send_message", {"session_id": started["session_id"], "message": NEW_DE})
    pj = await _vault(db)
    assert pj["professional_summary"]["de"] == NEW_DE
    assert _open(pj) == []


def test_a_pending_question_stops_no_generation():
    """SG-16's accepted cost (and #861 half B): no writer or route reads
    ``pending_conflicts`` to refuse a document."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2] / "backend" / "applire"
    readers = sorted(
        str(p.relative_to(root)) for p in root.rglob("*.py")
        if "pending_conflicts" in p.read_text(encoding="utf-8")
    )
    assert not [r for r in readers if "generat" in r or "writer" in r or "tailor" in r or "letter" in r], readers

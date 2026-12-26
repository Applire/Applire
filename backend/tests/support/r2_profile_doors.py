# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Doors of the synthetic profile the #889 / #895 tests share: a database, the
import's real writer, an MCP call, and a provider scripted per system prompt."""
from __future__ import annotations

import copy
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.support.profile_factory import HARNESS_USER_ID, make_master_profile, retire_live_profiles

EDU = "73333333-3333-4333-8333-333333333333"
JOB = "71111111-1111-4111-8111-111111111111"
DE, EN = "Diplom-Wirtschaftsingenieurin", "Graduate Industrial Engineer"


def _profile(**over) -> dict:
    return {
        "personal_info": {"name": "Jana Beispiel", "email": "jana@example.de"},
        "work_experience": [{"id": JOB, "company": "Cargonaut GmbH", "role": "Leiterin Logistik",
                             "start_date": "2016-01"}],
        "education": [{"id": EDU, "institution": "TU Musterstadt", "degree": DE, "field": "Logistik",
                       "start_date": "2008-10", "end_date": "2014-03"}],
        "certifications": [{"id": "74444444-4444-4444-8444-444444444444", "name": "Fachkraft für Arbeitssicherheit"}],
        **over,
    }


ENGLISH_DEGREE = {"op": "upsert_education", "institution": "TU Musterstadt", "degree": EN, "field": "Logistik",
                  "start_date": "2008-10", "end_date": "2014-03", "bullets": ["Semester abroad in Gothenburg"]}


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


class Provider:
    """Scripted per system prompt; counts what was asked."""

    def __init__(self, ops=(), tags=("de", "en")):
        self.ops, self.tags, self.calls = list(ops), tags, []

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts import profile_decisions as pd
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            return {"ops": copy.deepcopy(self.ops), "ambiguities": [], "denials": []}
        if system == pd.NAME_LANGUAGES_SYSTEM:
            self.calls.append("names")
            n = prompt.count("A = ")
            return {"pairs": [{"pair": i + 1, "a": self.tags[0], "b": self.tags[1]} for i in range(n)]}
        if system == pd.LANGUAGE_HINT_SYSTEM:
            self.calls.append("hints")
            return {"hints": []}
        return {"approved": True}

    async def acomplete(self, prompt, **kw):
        return "unused"


async def _import(db, provider, incoming_edu=None):
    from applire.providers.embedding.noop import NoopEmbeddingProvider
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _apply_merge

    entry = {k: v for k, v in (incoming_edu or ENGLISH_DEGREE).items() if k != "op"}
    data = {"personal_info": {"name": "Jana Beispiel"}, "education": [entry],
            "work_experience": [{"company": "Cargonaut GmbH", "role": "Leiterin Logistik", "start_date": "2016-01"}]}
    return await _apply_merge(
        db, MasterProfileData.model_validate(data), source="cv_upload",
        emb_provider=NoopEmbeddingProvider(), provider=provider, user_id=HARNESS_USER_ID,
    )


async def _mcp(name, args, db, provider):
    from applire.mcp.server import mcp

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    with patch("applire.mcp.server.get_db", return_value=cm), \
            patch("applire.mcp.server.get_provider", return_value=provider):
        out = await mcp.call_tool(name, args)
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


async def _seed(db, profile_json=None):
    await retire_live_profiles(db)
    db.add(make_master_profile(profile_json=profile_json))
    await db.commit()


async def _vault(db) -> dict:
    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    return [r for r in rows if (r.profile_json or {}).get("work_experience")][-1].profile_json


def _open_disputes(pj) -> list[dict]:
    return [c for c in (pj.get("metadata") or {}).get("pending_conflicts") or [] if not c.get("resolved")]


def _entry(pj, section, entity_id) -> dict:
    return next(e for e in pj[section] if e["id"] == entity_id)


async def _card_client(db):
    """The profile page's REST routes on this database, signed in as the harness user."""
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


# ── a second CV in the other language (R2-12) ──────────────────────────────

CERT = "74444444-4444-4444-8444-444444444444"
CERT_DE, CERT_EN = "Fachkraft für Arbeitssicherheit", "Occupational Safety Specialist"
ROLE_DE, ROLE_EN = "Leiterin Logistik", "Head of Logistics"


def _known(incoming):
    return [{"op": "match_existing", "target": CERT, "incoming": incoming, "existing": "x"}]


#: The usual batch: the names are treated as known, and only a certificate gets an op
#: (without one the import adds it as an entry of its own).
SILENT = _known(CERT_EN)


class Reader(Provider):
    """``verdict``: stored, incoming -> the row of the small call; ``None`` = the call fails."""

    def __init__(self, ops=SILENT, verdict=lambda a, b: (True, "de", "en"), **kw):
        super().__init__(ops, **kw)
        self.verdict, self.asked = verdict, []

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.profile_decisions import SECOND_WORDING_SYSTEM

        if system != SECOND_WORDING_SYSTEM:
            return await super().aparse_json(prompt, system, **kw)
        rows = []
        for n, line in enumerate((x for x in prompt.splitlines() if ", A = " in x), 1):
            a, b = (json.loads(x) for x in line.split(", A = ", 1)[1].split(", B = "))
            self.asked.append((a, b))
            if self.verdict is None:
                raise TimeoutError
            same, la, lb = self.verdict(a, b)
            rows.append({"pair": n, "same": same, "a": la, "b": lb})
        return {"pairs": rows}


def _held(lang="de", **edu) -> dict:
    pj = _profile()
    pj["certifications"][0].update({"issuing_organization": "IHK", "date_obtained": "2020-05"})
    if lang == "en":
        pj["work_experience"][0]["role"] = ROLE_EN
        pj["education"][0]["degree"] = EN
        pj["certifications"][0]["name"] = CERT_EN
    pj["education"][0].update(edu)
    return pj


async def _second_cv(db, provider, lang="en", *, edu=None, cert=None, role=None, more=()):
    """A second CV of the same person in ``lang``: every entry's facts match."""
    from applire.providers.embedding.noop import NoopEmbeddingProvider
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _apply_merge

    d, c, r = (EN, CERT_EN, ROLE_EN) if lang == "en" else (DE, CERT_DE, ROLE_DE)
    data = {
        "personal_info": {"name": "Jana Beispiel"},
        "work_experience": [{"company": "Cargonaut GmbH", "role": role or r, "start_date": "2016-01"}],
        "education": [{"institution": "TU Musterstadt", "degree": d, "field": "Logistik",
                       "start_date": "2008-10", "end_date": "2014-03", **(edu or {})}, *more],
        "certifications": [{"name": c, "issuing_organization": "IHK", "date_obtained": "2020", **(cert or {})}],
    }
    return await _apply_merge(
        db, MasterProfileData.model_validate(data), source="cv_upload",
        emb_provider=NoopEmbeddingProvider(), provider=provider, user_id=HARNESS_USER_ID,
    )


def _names(pj, section, entry_id):
    return _entry(pj, section, entry_id).get("names_by_language") or {}


def _match(incoming, target=JOB):
    return {"op": "match_existing", "target": target, "incoming": incoming, "existing": "x"}


async def _doc(db, provider, **sections):
    from applire.providers.embedding.noop import NoopEmbeddingProvider
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _apply_merge

    return await _apply_merge(
        db, MasterProfileData.model_validate({"personal_info": {"name": "Jana Beispiel"}, **sections}),
        source="cv_upload", emb_provider=NoopEmbeddingProvider(), provider=provider, user_id=HARNESS_USER_ID,
    )

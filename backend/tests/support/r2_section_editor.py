# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The CV page's section editor through the real route, for a profile whose certificate
and degree have two recorded names (RULINGS N-3 to N-3d)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest_asyncio

from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_certificates import ADR_EN, ID, CertificateProvider, generate, no_audit, profile_with, render, seed
from tests.support.r2_profile_doors import DE, EN, _vault

ADR_DE = "Gefahrgutbeauftragte"
THESIS_DE, THESIS_EN = "Tourenplanung im Zentrallager", "Route planning in a central warehouse"
SCHOOL_DE, SCHOOL_EN = "TU Musterstadt", "Musterstadt University of Technology"


def _vault_json(both=True) -> dict:
    pj = profile_with()
    adr = next(c for c in pj["certifications"] if c["id"] == ID["adr"])
    adr.update({"issuing_organization": "IHK", "credential_id": "X-1", "credential_url": "https://example.org/x-1"})
    adr["names_by_language"] = {"name": {"de": ADR_DE, "en": ADR_EN} if both else {"en": ADR_EN}}
    pj["education"][0].update({
        "names_by_language": {"degree": {"de": DE, "en": EN}, "institution": {"de": SCHOOL_DE, "en": SCHOOL_EN},
                              "thesis_title": {"de": THESIS_DE, "en": THESIS_EN}},
        "degree_aliases": [EN, "Dipl.-Ing."], "institution_aliases": ["TUM"], "bullets": ["Thesis on routes"],
        "grade": "1,3", "thesis_title": THESIS_DE, "relevant_coursework": ["Operations Research"],
    })
    return pj


class Editor:
    """The CV page's editor: reads the sections and saves one with "also to the profile"."""

    def __init__(self, client, db, cv, lang):
        self.c, self.db, self.cv, self.cv_id, self.lang = client, db, cv, cv.id, lang

    async def section(self, kind, name):
        rows = (await self.c.get(f"/api/cv/{self.cv_id}/sections")).json()["sections"]
        return next(r for r in rows if r["section_id"].startswith(kind) and r["content"].startswith(name))

    async def save(self, section_id, content, to_profile=True):
        r = await self.c.patch(f"/api/cv/{self.cv_id}/sections/{section_id}",
                               json={"content": content, "save_to_profile": to_profile})
        assert r.status_code == 200, r.text
        self.removed, self.kept = r.json()["profile_removed"], r.json()["profile_kept"]
        return r.json()["profile_save"]


@pytest_asyncio.fixture
async def open_editor(db):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers.cv import router

    app, clients = FastAPI(), []
    app.include_router(router)

    async def _db():
        yield db

    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=HARNESS_USER_ID))
    app.dependency_overrides.update({get_db: _db, get_auth_provider: lambda: auth})

    async def _open(lang="en", pj=None, pins=()):
        profile, job, _ = await seed(db, pj or _vault_json(), pins=pins)
        cv = await generate(db, profile, job, CertificateProvider(), lang=lang)
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers={"Origin": "http://test"})
        clients.append(client)
        return Editor(client, db, cv, lang)

    with render(2), patch("applire.services.cv._update_ats_report_by_id", new=AsyncMock()), no_audit():
        yield _open
    for c in clients:
        await c.aclose()


async def _entries(db, section):
    """As every reader loads them (the seed leaves the schema's defaults out)."""
    from applire.schemas.profile import MasterProfileData

    return MasterProfileData.model_validate(await _vault(db)).model_dump(mode="json")[section]


async def _cert(db, name=None):
    rows = await _entries(db, "certifications")
    return next((c for c in rows if (c["id"] == ID["adr"] if name is None else c["name"] == name)), None)


async def _edu(db):
    return (await _entries(db, "education"))[0]


def _shown(lang):
    return {"en": (ADR_EN, EN, SCHOOL_EN), "de": (ADR_DE, DE, SCHOOL_DE)}[lang]

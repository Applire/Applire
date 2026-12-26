# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#892 (ADR-081 amended 2026-12-25) — edit targets in the preview, nowhere else.

The document page asks ``GET …/html?edit_targets=true`` and gets one attribute pair per
editable section. Every other reader of the rendered HTML gets exactly the bytes it got
before, and an entry the person took off the CV never shifts the ids of the ones that stay.
"""
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from applire.schemas.cv import TailoredCVData
from applire.services.cover_letter import _TEMPLATE_FILES as LETTER_TEMPLATES
from applire.services.cv import _TEMPLATE_FILES as CV_TEMPLATES
from applire.services.cv_section_editor import build_content_snapshot
from tests.support.owners import HARNESS_USER_ID

ATTRS = re.compile(r' data-applire-(?:section|place)="[^"]*"')
TARGET = re.compile(r'<(\w+)[^>]* data-applire-section="([^"]*)"(?: data-applire-place="([^"]*)")?')

CV = TailoredCVData.model_validate(
    {
        "contact": {"name": "Jana Berger", "email": "jana@example.org", "location": "Musterstadt"},
        "summary": "Wirtschaftsingenieurin mit elf Jahren Erfahrung.",
        "work_history": [
            {"company": "Hansa Fracht AG", "role": "Projektleiterin", "start_date": "2022-01", "bullets": ["Umzug geleitet"]},
            {"company": 'Kessel & "Söhne" KG', "role": "Teamleitung", "start_date": "2018-01", "end_date": "2021-12",
             "bullets": [f"Stichpunkt {i}" for i in range(6)]},
        ],
        "skills": [f"Skill {i}" for i in range(9)],
        "education": [
            {"institution": f"Hochschule {i}", "degree": f"Abschluss {i}", "field": "", "start_date": "2010", "end_date": "2014"}
            for i in range(3)
        ],
        "certifications": [{"name": f"Zertifikat {i}", "issuing_organization": "IHK", "date_obtained": "2020"} for i in range(8)],
        "languages": [{"language": "Englisch", "level": "C1"}],
        "projects": [{"name": "Freies Projekt", "bullets": ["Etwas gebaut"]}],
    }
)
LETTER = {
    "header": {"name": "Jana Berger", "address": "Musterstadt", "phone": "", "email": "jana@example.org"},
    "recipient": {"name": "", "title": "", "company": "Nordhafen GmbH", "address": "", "date": "25. Dezember 2026"},
    "body": {"paragraphs": ["Sehr geehrte Damen und Herren,", "ich bewerbe mich."]},
    "signature": {"closing": "Mit freundlichen Grüßen", "name": "Jana Berger"},
}


@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base
    import applire.models.cover_letter  # noqa: F401
    import applire.models.cv  # noqa: F401
    import applire.models.flow  # noqa: F401
    import applire.models.job  # noqa: F401
    import applire.models.profile  # noqa: F401
    import applire.models.session  # noqa: F401
    import applire.models.user  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


async def _cv(db, template="classic_german", overrides=None, snapshot=True):
    from applire.models.cv import GeneratedCV

    row = GeneratedCV(
        id=uuid.uuid4(), user_id=HARNESS_USER_ID, job_analysis_id=uuid.uuid4(), profile_id=uuid.uuid4(),
        status="ready", template=template, tailored_data=CV.model_dump(mode="json"),
        content_snapshot=build_content_snapshot(CV) if snapshot else None, section_overrides=overrides,
        document_language="de", expires_at=datetime.now(timezone.utc) + timedelta(days=90),
    )
    db.add(row)
    await db.commit()
    return row


async def _letter(db, template="classic_german"):
    from applire.models.cover_letter import GeneratedCoverLetter

    row = GeneratedCoverLetter(
        id=uuid.uuid4(), user_id=HARNESS_USER_ID, job_analysis_id=uuid.uuid4(), profile_id=uuid.uuid4(),
        status="ready", template=template, letter_data=LETTER, document_language="de",
        expires_at=datetime.now(timezone.utc) + timedelta(days=90),
    )
    db.add(row)
    await db.commit()
    return row


def _targets(html):
    return [(m[2], m[3]) for m in TARGET.finditer(html)]


@pytest.mark.asyncio
@pytest.mark.parametrize("template", sorted(CV_TEMPLATES))
async def test_cv_template_marks_each_editable_section_once(db, template):
    from applire.services.cv import get_cv_html

    row = await _cv(db, template)
    plain = await get_cv_html(row.id, db)
    marked = await get_cv_html(row.id, db, edit_targets=True)

    assert "data-applire" not in plain
    # nothing but the attributes differs — byte for byte
    assert ATTRS.sub("", marked) == plain
    ids = [p["id"] for p in row.content_snapshot["positions"]]
    expected = {"introduction", "skills", *(f"position::{i}" for i in ids),
                *(f"education::{i}" for i in range(3)), *(f"certification::{i}" for i in range(8))}
    found = [sid for sid, _ in _targets(marked)]
    assert sorted(found) == sorted(expected)
    # the place names the station as the document heads it, escaped
    places = dict(_targets(marked))
    assert places[f"position::{ids[0]}"] == "Berufserfahrung · Hansa Fracht AG"
    assert "Kessel &amp; &#34;Söhne&#34; KG" in places[f"position::{ids[1]}"]


@pytest.mark.asyncio
@pytest.mark.parametrize("template", sorted(CV_TEMPLATES))
async def test_a_removed_entry_does_not_shift_the_ids(db, template):
    from applire.services.cv import get_cv_html

    row = await _cv(db, template, {"education::0": "", "certification::1": "", "education::2": "Neuer Abschluss"})
    marked = await get_cv_html(row.id, db, edit_targets=True)
    for sid, text in (("education::1", "Abschluss 1"), ("education::2", "Neuer Abschluss"),
                      ("certification::0", "Zertifikat 0"), ("certification::2", "Zertifikat 2")):
        start = marked.index(f'data-applire-section="{sid}"')
        nxt = marked.find("data-applire-section=", start + 10)
        assert text in marked[start:nxt if nxt > 0 else None], sid
    found = {sid for sid, _ in _targets(marked)}
    assert "education::0" not in found and "certification::1" not in found


@pytest.mark.asyncio
async def test_a_cv_without_snapshot_has_no_targets(db):
    from applire.services.cv import get_cv_html

    row = await _cv(db, snapshot=False)
    assert "data-applire" not in await get_cv_html(row.id, db, edit_targets=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("template", sorted(LETTER_TEMPLATES))
async def test_letter_template_marks_the_body_only(db, template):
    from applire.services.cover_letter import get_cover_letter_html

    row = await _letter(db, template)
    plain = await get_cover_letter_html(row.id, db)
    marked = await get_cover_letter_html(row.id, db, edit_targets=True)
    assert "data-applire" not in plain
    assert ATTRS.sub("", marked) == plain
    assert _targets(marked) == [("body", None)]


@pytest.mark.asyncio
async def test_the_pdf_doors_render_without_targets(db, monkeypatch):
    """Seam: the PDF of the CV and of the letter are printed from HTML without a target."""
    from applire.services import cover_letter_pdf, cv as cv_service

    seen = []

    async def _fake_pdf(html, **_):
        seen.append(html)
        return b"%PDF-"

    monkeypatch.setattr(cv_service, "_html_to_pdf", _fake_pdf)
    await cv_service.get_cv_pdf((await _cv(db)).id, db)
    assert len(seen) == 1 and "data-applire" not in seen[0]
    # The letter's PDF module calls the same html function without the flag.
    import inspect

    assert "edit_targets" not in inspect.getsource(cover_letter_pdf)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover-letter"])
async def test_the_html_route_marks_only_on_request(db, kind):
    from applire.models.user import User
    from applire.routers import cover_letter as letter_router, cv as cv_router

    user = User(id=HARNESS_USER_ID, email="harness@example.org")
    route = cv_router.get_html if kind == "cv" else letter_router.get_html
    row = await (_cv(db) if kind == "cv" else _letter(db))
    who = {"_auth": user} if kind == "cv" else {"user": user}
    plain = await route(row.id, request=None, edit_targets=False, db=db, **who)
    marked = await route(row.id, request=None, edit_targets=True, db=db, **who)
    assert b"data-applire" not in plain.body
    assert b"data-applire-section" in marked.body
    assert marked.headers["content-security-policy"] == plain.headers["content-security-policy"] == "frame-ancestors 'self'"

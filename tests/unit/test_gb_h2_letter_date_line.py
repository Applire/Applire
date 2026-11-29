# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (holds, round 2; delivery run finding 5): a letter never prints
"None" as its date line.

The letter date is chrome: code sets it at composition (``_inject_letter_date``, the
DIN 5008 "Ort, Datum" line in the letter's language), the model always answers null.
The delivery loop's author round over the delivered audit (``_letter_hold_round``)
persisted the corrector's draft as it came back, so the date line it never carried
stayed null, and every template printed it as the word "None".

Two layers, one helper each:
* the round's draft goes through the composition site like every other re-entry, so
  the persisted letter carries its date, sign-off and the sender's own fields;
* the two renderers (HTML for the PDF, the Word export) read one render view of the
  stored letter that fills a missing date line with the date of generation and a
  missing sign-off with the language's label, through the same helpers; and the
  template environment never prints a null as text.
Personas are synthetic.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_sorbet_letter_hold import _drive, _round, seeded  # noqa: E402,F401

NONE_WORD = re.compile(r"(?<![\w-])None(?![\w-])")
BODY = ["Dear Sir or Madam,", "fixed by the hold round", "Kind regards"]


def _visible(html: str) -> str:
    html = re.sub(r"<style.*?</style>", " ", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", html)


@pytest.mark.asyncio
async def test_the_author_round_over_the_delivered_audit_persists_a_composed_letter(seeded, monkeypatch):  # noqa: F811
    from applire.utils.letter_date import format_letter_date

    monkeypatch.delenv("LETTER_PIPELINE", raising=False)
    db, job, cl = seeded
    raw = {"recipient": {"date": None, "company": "Beispiel Pay"}, "body": {"paragraphs": list(BODY)}}
    hold = AsyncMock(return_value=_round(raw))
    await _drive(db, job, cl, stop_and_fix=[True, False, False], hold=hold)
    assert hold.await_count == 1
    assert cl.letter_data["body"]["paragraphs"][1] == "fixed by the hold round"
    date_line = cl.letter_data["recipient"]["date"]
    assert isinstance(date_line, str) and date_line.endswith(format_letter_date("en"))
    assert cl.letter_data["signature"]["closing"]


def _stored_letter(**recipient):
    from applire.models.cover_letter import GeneratedCoverLetter

    return GeneratedCoverLetter(
        letter_data={
            "header": {"name": "Dario Beispiel", "email": "dario@example.com", "address": "Kassel"},
            "recipient": {"company": "Beispiel Pay", **recipient},
            "body": {"paragraphs": ["Sehr geehrte Damen und Herren,", "Hauptteil.", "Schluss."]},
            "signature": {"name": "Dario Beispiel", "closing": None},
        },
        created_at=datetime(2026, 11, 3, 13, 24, tzinfo=timezone.utc)  # not today: the generation date,
    )


@pytest.mark.parametrize("lang,expected", [("de", "Kassel, 3. November 2026"), ("en", "Kassel, 3 November 2026")])
def test_the_render_view_fills_a_missing_date_line_with_the_date_of_generation(lang, expected):
    from applire.services import cover_letter as svc

    cl = _stored_letter(date=None)
    view = svc._letter_render_view(cl, lang=lang, profile_json={"personal_info": {"location": "Kassel"}})
    assert view["recipient"]["date"] == expected
    assert view["signature"]["closing"]  # the language's sign-off label
    assert cl.letter_data["recipient"]["date"] is None  # the stored row is not rewritten


def test_the_render_view_keeps_a_date_line_the_letter_has():
    from applire.services import cover_letter as svc

    cl = _stored_letter(date="Kassel, 9. Oktober 2026")
    view = svc._letter_render_view(cl, lang="de", profile_json={"personal_info": {"location": "Berlin"}})
    assert view["recipient"]["date"] == "Kassel, 9. Oktober 2026"


def test_the_template_environment_never_prints_a_null_as_text():
    from applire.services import cover_letter as svc

    for name, f in svc._TEMPLATE_FILES.items():
        html = svc._jinja_env.get_template(f).render(
            letter={"header": {"name": "A"}, "recipient": {"date": None, "company": None},
                    "body": {"paragraphs": ["x"]}, "signature": {"closing": None, "name": "A"}},
            color=svc._default_color_context(), lang="de", labels={"closing_punctuation": "", "subject_prefix": "B"},
            subject="Bewerbung", signature_image=None, cv_role_line=None,
        )
        assert not NONE_WORD.search(_visible(html)), name


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["html", "docx"])
async def test_both_renderers_print_the_date_of_generation_for_a_stored_letter_without_one(door):
    """The two renderers of a stored letter whose date line is null (delivery run
    letters bc41f643, c7d0ff51, 1189fd96): the HTML the PDF is printed from and the
    Word export both carry the date line, never the word "None"."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from applire.db.session import Base
    import applire.models.user, applire.models.job, applire.models.profile  # noqa: F401,E401
    import applire.models.gap, applire.models.cv, applire.models.session  # noqa: F401,E401
    import applire.models.application, applire.models.cover_letter  # noqa: F401,E401
    import applire.models.flow, applire.models.uploads  # noqa: F401,E401
    import applire.models.color_profile, applire.models.company, applire.models.user_settings  # noqa: F401,E401
    from applire.models.job import JobAnalysis
    from applire.services import cover_letter as svc
    from applire.services.office_export.extract import extract_docx_text
    from tests.support.profile_factory import make_master_profile

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        job = JobAnalysis(raw_text_hash="h2-date", raw_text="x", role_title="Werkleiter", company_name="Beispiel Pay",
                          required_skills=[], nice_to_have_skills=[], keywords=[], seniority_level="senior",
                          company_culture_signals=[], language_requirement="de")
        profile = make_master_profile(profile_json={"personal_info": {"name": "Dario Beispiel", "location": "Kassel"}})
        db.add_all([job, profile])
        await db.flush()
        cl = _stored_letter(date=None)
        cl.job_analysis_id, cl.profile_id = job.id, profile.id
        cl.template, cl.status, cl.document_language, cl.pre_gen_inputs = "classic_german", "ready", "de", {}
        db.add(cl)
        await db.commit()
        if door == "html":
            text = _visible(await svc.get_cover_letter_html(cl.id, db))
        else:
            text = extract_docx_text(await svc.get_cover_letter_docx(cl.id, db))
    await engine.dispose()
    assert not NONE_WORD.search(text), text
    assert "Kassel, 3. November 2026" in text
    assert "Mit freundlichen Grüßen" in text

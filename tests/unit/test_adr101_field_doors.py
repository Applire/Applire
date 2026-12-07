# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-101 at the doors: an agent-rendered CV whose employer, role title or
language level is not the one the profile records at that position is held
through the open-points door with the recorded value in its report, and the
same CV with the recorded values downloads. The real Oracle runs (no provider:
the deterministic arms only); only rendering is stubbed.

Doors: ``render_document`` through ``mcp.call_tool`` (the agent), the web
download of a generated CV (``_update_ats_report`` → ``get_cv_docx``), and the
generation loop's truth round, which audits the vault's own fields and does not
add field claims.
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

sys.path.insert(0, str(Path(__file__).parent))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse: the door signs its links
from test_mcp_render_document import _cv_patches, _db_cm, db  # noqa: E402,F401

VAULT = {
    "personal_info": {"name": "Jonas Weber", "email": "jonas@example.de"},
    "professional_summary": {"de": "Ich arbeite seit Jahren an Zahlungsdiensten und an Software für die Logistik."},
    "work_experience": [
        {
            "id": "w-bb", "company": "Brückenbau Fintech GmbH", "role": "Senior Backend Engineer",
            "start_date": "2020-04", "end_date": None, "is_current": True,
            "achievements": ["Zahlungsdienste in Python und Go für 40 Partnerbanken entwickelt und betrieben"],
        },
        {
            "id": "w-nl", "company": "Nordlicht Logistik AG", "role": "Backend Engineer",
            "start_date": "2016-01", "end_date": "2020-03",
            "achievements": ["Die Tourenplanung auf eine ereignisgesteuerte Architektur mit Kafka umgestellt"],
        },
    ],
    "education": [{"institution": "TU Dresden", "degree": "B.Sc. Informatik"}],
    "languages": [{"language": "Deutsch", "level": "Muttersprache"}, {"language": "Englisch", "level": "C1"}],
    "skills": [{"name": "Python"}, {"name": "Go"}, {"name": "Kafka"}],
}


def _content(*, role="Senior Backend Engineer", company="Nordlicht Logistik AG", level="C1",
             degree="B.Sc. Informatik"):
    return {
        "contact": {"name": "Jonas Weber", "email": "jonas@example.de", "location": "Leipzig"},
        "summary": "Ich arbeite seit Jahren an Zahlungsdiensten und an Software für die Logistik.",
        "work_history": [
            {"id": "w-bb", "company": "Brückenbau Fintech GmbH", "role": role, "start_date": "2020-04",
             "bullets": ["Zahlungsdienste in Python und Go für 40 Partnerbanken entwickelt und betrieben"]},
            {"id": "w-nl", "company": company, "role": "Backend Engineer", "start_date": "2016-01",
             "end_date": "2020-03",
             "bullets": ["Die Tourenplanung auf eine ereignisgesteuerte Architektur mit Kafka umgestellt"]},
        ],
        "skills": ["Python", "Go", "Kafka"],
        "education": [{"institution": "TU Dresden", "degree": degree}],
        "languages": [{"language": "Deutsch", "level": "Muttersprache"}, {"language": "Englisch", "level": level}],
        "show_photo": False,
    }


UPGRADED = _content(role="Head of Platform Engineering", company="Polarstern Payments Europe Ltd",
                    level="C2", degree="M.Sc. Informatik")


@pytest_asyncio.fixture
async def seeded(db):  # noqa: F811
    from applire.models.job import JobAnalysis
    from tests.support.owners_3c import link_job
    from tests.support.profile_factory import make_master_profile

    job_id = uuid.uuid4()
    db.add_all([
        JobAnalysis(
            id=job_id, raw_text_hash="adr101", raw_text="Backend-Entwickler (m/w/d) Zahlungsdienste",
            role_title="Backend-Entwickler", required_skills=["Python"], nice_to_have_skills=[],
            keywords=["Python"], seniority_level="senior", company_culture_signals=[],
            language_requirement="de",
        ),
        make_master_profile(
            id=uuid.uuid4(), profile_json=VAULT,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
    ])
    await db.flush()
    await link_job(db, job_id)
    await db.commit()
    return {"db": db, "job_id": job_id}


async def _render(seeded, content, fmt="pdf"):
    from applire.mcp.server import mcp

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4, patch("applire.services.cv.get_provider", return_value=None), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        out = await mcp.call_tool("render_document", {
            "document_kind": "cv", "content": content, "job_id": str(seeded["job_id"]), "format": fmt,
        })
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


def _field_rows(report):
    return {
        c["claim"]["location"]: (c["verdict"]["verdict"], c["verdict"]["detail_key"], c["verdict"]["detail_params"])
        for c in report["claims"] if c["claim"]["kind"] == "entry"
    }


@pytest.mark.asyncio
async def test_an_agent_cv_with_four_upgraded_fields_names_them_with_the_recorded_values_and_is_served(seeded):
    from applire.models.cv import GeneratedCV
    from applire.services import review_signals

    result = await _render(seeded, UPGRADED)
    assert result.get("html_url")  # ADR-107: the link is always given
    op = result["open_points"]
    assert op["decided"] is False and op["tell_person_before_sending"] is True
    texts = {f["text"] for f in op["findings"]}
    assert {"Head of Platform Engineering", "Polarstern Payments Europe Ltd", "Englisch: C2", "M.Sc. Informatik"} <= texts
    rows = _field_rows(result["truthfulness_report"])
    assert rows["work_history[0].role"] == (
        "unbacked", "titleNotHeldAtPosition", {"title": "Head of Platform Engineering", "recorded": "Senior Backend Engineer"})
    assert rows["work_history[1].company"][:2] == ("unbacked", "employerNotRecorded")
    assert rows["languages[1].level"] == (
        "inflated", "levelNotRecorded", {"language": "Englisch", "stated": "C2", "recorded": "C1"})
    assert rows["education[0]"][:2] == ("unbacked", "credentialUnbacked")
    row = await seeded["db"].get(GeneratedCV, uuid.UUID(result["document_id"]))
    assert row.origin == "agent" and review_signals.open_points_pending(row) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("field,content", [
    ("role", _content(role="Head of Platform Engineering")),
    ("company", _content(company="Polarstern Payments Europe Ltd")),
    ("level", _content(level="C2")),
])
async def test_each_upgraded_field_alone_is_a_point_the_agent_tells_the_person(seeded, field, content):
    result = await _render(seeded, content)
    assert result["open_points"]["decided"] is False, field
    assert result["open_points"]["tell_person_before_sending"] is True, field
    assert result.get("html_url")


@pytest.mark.asyncio
async def test_the_same_cv_with_the_recorded_values_downloads(seeded):
    result = await _render(seeded, _content(company="Nordlicht Logistik"))
    assert _field_rows(result["truthfulness_report"]).keys() == {"education[0]"}
    assert result.get("open_points", {}).get("count", 0) == 0
    assert result.get("html_url")


@pytest.mark.asyncio
async def test_a_bullet_under_another_employer_is_graded_at_the_employer_it_is_printed_under(seeded):
    """An id-less entry (or one carrying another position's id) is graded at the
    position its printed employer names: another employer's bullet there is
    misattributed and is an open point; the same bullet under its own employer is not."""
    foreign = "Die Tourenplanung auf eine ereignisgesteuerte Architektur mit Kafka umgestellt"
    for entry_id in ("", "w-nl"):
        content = _content()
        content["work_history"][0] = {**content["work_history"][0], "id": entry_id,
                                      "bullets": content["work_history"][0]["bullets"] + [foreign]}
        result = await _render(seeded, content)
        verdicts = {c["claim"]["location"]: c["verdict"]["verdict"] for c in result["truthfulness_report"]["claims"]}
        assert verdicts["work_history[0].bullets[1]"] == "misattributed", entry_id
        assert result["open_points"]["decided"] is False and result.get("html_url")
    own = _content()
    own["work_history"][1] = {**own["work_history"][1], "id": ""}
    result = await _render(seeded, own)
    verdicts = {c["claim"]["location"]: c["verdict"]["verdict"] for c in result["truthfulness_report"]["claims"]}
    assert verdicts["work_history[1].bullets[0]"] == "grounded"
    assert result.get("html_url")


@pytest.mark.asyncio
async def test_a_translated_title_is_relayed_as_advice_and_holds_nothing(seeded):
    """RULING T-1: an English CV of a German profile prints a translated (here: an
    upgraded) title — not compared, not held; the agent gets an advice line with
    the recorded title, on the render and on the status."""
    content = _content(role="Head of Platform Engineering")
    content["summary"] = "I have worked for years on payment services and on software for logistics companies."
    for e in content["work_history"]:
        e["bullets"] = ["Built and ran payment services in Python and Go for the partner banks of the company"]
    result = await _render(seeded, content)
    assert result.get("html_url"), result.get("open_points")
    advice = result["open_points"]["advice"]
    assert result["open_points"]["decided"] is True and result["open_points"]["count"] == 0
    line = next(a for a in advice if a["key"] == "oracle.titleNotCompared")
    assert line["blocks"] is False and line["text"] == "Head of Platform Engineering"
    assert "Senior Backend Engineer" in line["plain"]


@pytest.mark.asyncio
async def test_passt_so_decides_an_open_field(seeded):
    from applire.mcp.server import decide_open_points

    result = await _render(seeded, _content(level="C2"))
    basis = result["open_points"]["basis"]
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])):
        out = await decide_open_points(cv_id=result["document_id"], keep=True, basis=basis)
    assert out["open_points"]["decided"] is True


@pytest.mark.asyncio
async def test_the_web_download_of_a_generated_cv_is_served_and_names_an_unrecorded_field(seeded):
    from applire.models.cv import GeneratedCV
    from applire.models.profile import MasterProfile
    from applire.services import cv as cv_svc
    from applire.services import review_signals
    from sqlalchemy import select

    db_ = seeded["db"]
    profile = (await db_.execute(select(MasterProfile))).scalars().first()
    record = GeneratedCV(
        id=uuid.uuid4(), job_analysis_id=seeded["job_id"], profile_id=profile.id, user_id=profile.user_id,
        status="ready", origin="pipeline", document_language="de", tailored_data=_content(level="C2"),
    )
    db_.add(record)
    await db_.commit()
    p1, p2, p3, p4 = _cv_patches(db_)
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=None):
        await cv_svc._update_ats_report(record, db_)
    await db_.commit()
    assert _field_rows(record.truthfulness_report)["languages[1].level"][1] == "levelNotRecorded"
    assert review_signals.open_points_pending(record) is not None  # the person is told
    docx = await cv_svc.get_cv_docx(record.id, db_, user_id=record.user_id)
    assert docx[:2] == b"PK"  # ADR-107: the file is served all the same


@pytest.mark.asyncio
async def test_the_generation_loop_audit_adds_no_field_claims():
    """The loop's truth round audits ``assemble_tailored_cv`` output (the vault's own
    fields and ids) and calls ``_truth_audit`` without ``fields``; the delivered
    report (``fields=True``) asks the Oracle for the placement comparison."""
    from applire.services import cv as cv_svc

    seen = []

    async def fake(profile_json, **kw):
        seen.append(kw.get("placement"))
        return {"claims": []}

    with patch("applire.services.oracle.selfaudit.build_self_audit_report", new=fake), \
         patch("applire.services.cv.get_provider", return_value=None):
        await cv_svc._truth_audit(VAULT, _content(level="C2"), document_language="de", keyword_ledger=None)
        await cv_svc._truth_audit(VAULT, _content(level="C2"), document_language="de", keyword_ledger=None, fields=True)
    assert seen == [False, True]


@pytest.mark.asyncio
async def test_the_oracle_compares_fields_only_when_asked():
    from applire.services.oracle.audit import audit_document

    content = _content(level="C2")
    plain = await audit_document("cv", VAULT, tailored_data=content, document_language="de")
    placed = await audit_document("cv", VAULT, tailored_data=content, document_language="de", placement=True)
    assert not any(c.claim.location.startswith("languages[") for c in plain.claims)
    assert [(c.claim.location, c.verdict.detail_key, c.verdict.delivery_class) for c in placed.claims
            if c.claim.location.startswith("languages[")] == [("languages[1].level", "levelNotRecorded", "A")]
    assert placed.counts["inflated"] == plain.counts["inflated"] + 1


@pytest.mark.asyncio
async def test_the_agent_audit_of_a_stored_cv_without_a_report_compares_fields(seeded):
    """MCP ``audit_document(document_id=…)`` on a row with no stored report audits it
    the way the delivered report does — fields included."""
    from applire.mcp.server import audit_document as mcp_audit
    from applire.models.cv import GeneratedCV

    result = await _render(seeded, _content(level="C2"))
    row = await seeded["db"].get(GeneratedCV, uuid.UUID(result["document_id"]))
    row.truthfulness_report = None
    await seeded["db"].commit()
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])), \
         patch("applire.mcp.server.get_provider", return_value=None):
        out = await mcp_audit(document_id=result["document_id"])
    assert any(c["verdict"].get("detail_key") == "levelNotRecorded" for c in out["claims"])


@pytest.mark.asyncio
async def test_the_oracle_reads_the_cv_summary_and_the_letter_for_titles_and_levels():
    from applire.services.oracle.audit import audit_document

    content = _content()
    content["summary"] = ("Als Head of Platform Engineering bei Brückenbau Fintech habe ich Zahlungsdienste "
                          "für Partnerbanken verantwortet; Englisch spreche ich auf C2-Niveau.")
    placed = await audit_document("cv", VAULT, tailored_data=content, document_language="de", placement=True)
    loop = await audit_document("cv", VAULT, tailored_data=content, document_language="de")
    keys = sorted((c.claim.location, c.verdict.detail_key) for c in placed.claims if c.claim.location.startswith("summary."))
    assert keys == [("summary.level", "levelNotRecorded"), ("summary.title", "titleNotHeldAtPosition")]
    assert not any(c.claim.location.startswith("summary.") for c in loop.claims)

    letter = {"body": {"paragraphs": [
        "Seit 2019 arbeite ich bei Brückenbau Fintech als Head of Platform Engineering an Zahlungsdiensten "
        "für unsere Partnerbanken und habe dort die Plattform aufgebaut.",
        "Englisch spreche ich verhandlungssicher, Deutsch ist meine Muttersprache.",
    ]}}
    report = await audit_document("cover_letter", VAULT, letter_data=letter, document_language="de")
    rows = [(c.claim.location, c.verdict.detail_key, c.verdict.delivery_class) for c in report.claims
            if c.claim.location.endswith((".title", ".level", ".language"))]
    assert rows == [("body.paragraphs[0].title", "titleNotHeldAtPosition", "A")]


# ── dates as the CV prints them (fix round: T-4 HARM, MD-GB12) ─────────────────


def _with_dates(**over):
    content = _content(company="Nordlicht Logistik")
    content["work_history"][1].update(over)
    return content


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [{"end_date": None}, {"end_date": ""}, {"end_date": "DROP"}])
async def test_an_ended_position_without_its_end_is_a_point_because_the_pdf_would_say_present(seeded, over):
    """Repro of the holds adversarial pass: a past position (2016-01 to 2020-03)
    rendered without its end prints "– Present"; the agent CV carries the point with the
    recorded dates (ADR-107: the link is given, the agent tells the person first)."""
    content = _with_dates(**({} if over.get("end_date") == "DROP" else over))
    if over.get("end_date") == "DROP":
        content["work_history"][1].pop("end_date")
    result = await _render(seeded, content)
    assert result.get("html_url") and result["open_points"]["decided"] is False
    assert result["open_points"]["tell_person_before_sending"] is True
    assert {f["text"] for f in result["open_points"]["findings"]} >= {"2016-01 – heute"}
    rows = _field_rows(result["truthfulness_report"])
    assert rows["work_history[1].dates"] == (
        "unbacked", "datesNotRecorded", {"dates": "2016-01 – heute", "recorded": "2016-01 – 2020-03"})


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [
    {"start_date": "Q1 2016", "end_date": "Frühjahr 2020"}, {"start_date": "2016/01", "end_date": "03-2020"},
    {"start_date": "Jan-2016", "end_date": "März 2020"}, {"end_date": None, "is_current": False},
])
async def test_dates_in_a_closed_form_or_an_ended_entry_without_its_end_download(seeded, over):
    result = await _render(seeded, _with_dates(**over))
    assert result.get("html_url"), result.get("open_points")


@pytest.mark.asyncio
@pytest.mark.parametrize("start", ["Feb-2016", "01/16", "Wintersemester 2016"])
async def test_a_printed_date_that_names_another_month_or_cannot_be_read_is_a_point(seeded, start):
    result = await _render(seeded, _with_dates(start_date=start))
    assert result.get("html_url") and result["open_points"]["tell_person_before_sending"] is True
    assert _field_rows(result["truthfulness_report"])["work_history[1].dates"][:2] == ("unbacked", "datesNotRecorded")

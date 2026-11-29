# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-101 / U-13: every card a CV field finding opens has an exit that clears it.

For each of the five field kinds, through the real review router and the real
audit (no provider):

* web card, the profile records the value → "Jetzt prüfen" (``/review/recheck``,
  the card's own producer re-runs) → the card is gone;
* web card, "Passt so" (``/review/open-points`` keep) → the document downloads;
* agent door, ``decide_open_points(keep=True)`` → decided; a re-render with the
  recorded value → not held.

"Entfernen" never edits a field: it is never the only exit (U-13).
"""
from __future__ import annotations

import copy
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio

sys.path.insert(0, str(Path(__file__).parent))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse
from test_adr101_field_doors import VAULT, _content, _render  # noqa: E402
from test_mcp_render_document import _cv_patches, _db_cm, db  # noqa: E402,F401

#: kind → (the CV content that opens the card, how the profile records it, the recorded content)
CASES = {
    "titleNotHeldAtPosition": (
        dict(role="Head of Platform Engineering"),
        lambda v: v["work_experience"][0].setdefault("role_aliases", []).append("Head of Platform Engineering"),
        dict(),
    ),
    "employerNotRecorded": (
        dict(company="Polarstern Logistik AG"),
        lambda v: v["work_experience"][1].setdefault("company_aliases", []).append("Polarstern Logistik AG"),
        dict(),
    ),
    "levelNotRecorded": (
        dict(level="C2"),
        lambda v: v["languages"][1].update(level="C2"),
        dict(),
    ),
}


def _with(content, **over):
    c = copy.deepcopy(content)
    if "language_row" in over:
        c["languages"].append(over.pop("language_row"))
    if over.pop("no_employer", False):
        c["work_history"][1]["company"] = ""
    if "start" in over:
        c["work_history"][1]["start_date"] = over.pop("start")
    if "institution" in over:
        c["education"][0]["institution"] = over.pop("institution")
    return c


EXTRA = {
    "languageNotRecorded": (
        _with(_content(), language_row={"language": "Italienisch", "level": "B1"}),
        lambda v: v["languages"].append({"language": "Italienisch", "level": "B1"}),
    ),
    "employerNotNamed": (
        _with(_content(), no_employer=True),
        lambda v: v["work_experience"].append({
            "id": "w-free", "company": "", "role": "Backend Engineer", "start_date": "2016-01",
            "achievements": ["Die Tourenplanung auf eine ereignisgesteuerte Architektur mit Kafka umgestellt"],
        }),
    ),
    "datesNotRecorded": (
        _with(_content(), start="2014-01"),
        lambda v: v["work_experience"][1].update(start_date="2014-01"),
    ),
    "institutionNotRecorded": (
        _with(_content(), institution="Technische Universität Dresden"),
        lambda v: v["education"][0].setdefault("institution_aliases", []).append("Technische Universität Dresden"),
    ),
}


def _case(kind):
    if kind in CASES:
        over, record, _ = CASES[kind]
        return _content(**over), record
    return EXTRA[kind]


KINDS = ["titleNotHeldAtPosition", "employerNotRecorded", "employerNotNamed", "levelNotRecorded", "languageNotRecorded",
         "datesNotRecorded", "institutionNotRecorded"]


@pytest_asyncio.fixture
async def seeded(db):  # noqa: F811
    from applire.models.job import JobAnalysis
    from tests.support.owners_3c import link_job

    job_id = uuid.uuid4()
    db.add(JobAnalysis(
        id=job_id, raw_text_hash="adr101x", raw_text="Backend-Entwickler (m/w/d) Zahlungsdienste",
        role_title="Backend-Entwickler", required_skills=["Python"], nice_to_have_skills=[], keywords=["Python"],
        seniority_level="senior", company_culture_signals=[], language_requirement="de",
    ))
    await db.flush()
    await link_job(db, job_id)
    await db.commit()
    return {"db": db, "job_id": job_id}


async def _vault(db, profile_json):
    from tests.support.profile_factory import make_master_profile, retire_live_profiles

    await retire_live_profiles(db)
    pid = uuid.uuid4()
    db.add(make_master_profile(id=pid, profile_json=profile_json,
                               created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                               updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
    await db.commit()
    return pid


def _client(db):
    from tests.unit.test_review_endpoints import _client as client

    return client(db)


def _kinds(record):
    return {
        c["verdict"].get("detail_key"): (c["verdict"].get("delivery_class"), c["verdict"].get("resolver"))
        for c in (record.truthfulness_report or {}).get("claims") or [] if c["claim"]["kind"] == "entry"
    }


async def _web_cv(seeded, content):
    from applire.models.cv import GeneratedCV
    from applire.models.profile import MasterProfile
    from applire.services import cv as cv_svc
    from sqlalchemy import select

    db_ = seeded["db"]
    profile = (await db_.execute(select(MasterProfile).where(MasterProfile.deleted_at.is_(None)))).scalars().first()
    record = GeneratedCV(
        id=uuid.uuid4(), job_analysis_id=seeded["job_id"], profile_id=profile.id, user_id=profile.user_id,
        status="ready", origin="pipeline", document_language="de", tailored_data=content,
    )
    db_.add(record)
    await db_.commit()
    _p1, p2, p3, p4 = _cv_patches(db_)
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=None):
        await cv_svc._update_ats_report(record, db_)
    await db_.commit()
    return record


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_the_profile_recording_it_then_recheck_clears_the_web_card(seeded, kind):
    from applire.services import review_actions as ra

    content, record_it = _case(kind)
    await _vault(seeded["db"], copy.deepcopy(VAULT))
    record = await _web_cv(seeded, content)
    assert _kinds(record).get(kind) == ("A", "ask_true"), _kinds(record)
    assert ra.findings_of(record), "the card is listed"

    vault = copy.deepcopy(VAULT)
    record_it(vault)
    record.profile_id = await _vault(seeded["db"], vault)
    await seeded["db"].commit()
    _p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=None):
        r = _client(seeded["db"]).post(f"/api/cv/{record.id}/review/recheck", json={})
    assert r.status_code == 200, r.text
    await seeded["db"].refresh(record)
    assert kind not in _kinds(record)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_passt_so_releases_the_held_cv_on_both_doors(seeded, kind):
    from applire.mcp.server import decide_open_points
    from applire.services import review_signals

    content, _ = _case(kind)
    await _vault(seeded["db"], copy.deepcopy(VAULT))
    result = await _render(seeded, content)
    assert result["open_points"]["decided"] is False
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])):
        out = await decide_open_points(cv_id=result["document_id"], keep=True, basis=result["open_points"]["basis"])
    assert out["open_points"]["decided"] is True

    record = await _web_cv(seeded, content)
    pending = review_signals.open_points_pending(record)
    assert pending is not None
    r = _client(seeded["db"]).post(f"/api/cv/{record.id}/review/kept", json={
        "finding_key": review_signals.TERMINAL_REVIEW_KEY, "keep": True,
        "basis": review_signals.decision_basis(pending),
    })
    assert r.status_code == 200, r.text
    await seeded["db"].refresh(record)
    assert review_signals.open_points_pending(record) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_a_re_render_with_the_recorded_value_is_not_held(seeded, kind):
    await _vault(seeded["db"], copy.deepcopy(VAULT))
    result = await _render(seeded, _content())
    assert result.get("html_url") and not any(
        c["verdict"].get("detail_key") == kind for c in result["truthfulness_report"]["claims"])

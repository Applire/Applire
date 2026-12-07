# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (holds, round 2), as amended by ADR-107 (DL-1, 2026-12-07): a stored
truthfulness report that cannot be read is an open point, "not re-checked" — the person is
told; no door refuses the file.

"Unknown is never clean" (``truthfulness_summary.summarize``): a report that is present
but does not validate says nothing about the document, exactly like an audit that could
not be completed. It is named by the ONE open-points check every door reads (ADR-066):
the card shows the existing "not re-checked" line; "Passt so" on that card or a re-check
that writes a readable report clears it.

The predicate is pinned over every value the stored audit state can have (migration
0094: NULL, done, done with changed content, pending, stale pending, not run), and one
seam test per door drives the real path: web PDF and Word, the signed html link, the
card (``ats-report``), the agent status read, the documents list. The agent render door
is in ``test_gb_h2_unreadable_report_agent_render.py``. Personas are synthetic.
"""
from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.schemas.oracle import TruthfulnessReport  # noqa: E402
from applire.services import audit_state, review_signals  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from test_cv_docx_endpoint import db, ready_cv  # noqa: E402,F401
from test_dh1_reviewer_tags import _db_cm  # noqa: E402
from test_sorbet_l_letter_open_points import _ats, _claim, _truth, red_letter  # noqa: E402,F401

TERMINAL = review_signals.TERMINAL_REVIEW_KEY
NOT_RECHECKED = "audit.not_rechecked"
CLEAN = _truth(_claim("Python", "grounded"))

#: The ways a stored report fails ``TruthfulnessReport.model_validate``: a required key
#: missing, a verdict or a checker value this schema does not know (a row written by
#: another version), a field of the wrong type, a value that is not an object at all.
VARIANTS = ("missing_required_key", "unknown_verdict", "unknown_checker", "wrong_type", "not_an_object")
STATES = ("null", "done", "done_content_changed", "pending", "pending_stale", "not_run")


def _unreadable(variant: str):
    rep = copy.deepcopy(CLEAN)
    if variant == "missing_required_key":
        rep.pop("document_kind")
    elif variant == "unknown_verdict":
        rep["claims"][0]["verdict"]["verdict"] = "doubtful"
    elif variant == "unknown_checker":
        rep["claims"][0]["verdict"]["checker"] = "a_checker_of_another_version"
    elif variant == "wrong_type":
        rep["claims"] = "Python"
    elif variant == "not_an_object":
        rep = ["Python"]
    else:  # pragma: no cover
        raise AssertionError(variant)
    return rep


@pytest.mark.parametrize("variant", VARIANTS)
def test_each_constructed_report_really_fails_validation(variant):
    """The fixture is a control: each variant fails the real schema, the clean one passes."""
    TruthfulnessReport.model_validate(CLEAN)
    with pytest.raises(Exception):
        TruthfulnessReport.model_validate(_unreadable(variant))


def _record(kind: str, truth, state: str):
    content = (
        {"letter_data": {"body": {"paragraphs": ["x"]}}, "section_overrides": None}
        if kind == "cover_letter"
        else {"tailored_data": {"summary": "x"}, "content_snapshot": None, "section_overrides": None}
    )
    rec = SimpleNamespace(**content, ats_report=_ats(), review_state=None, origin="pipeline",
                          truthfulness_report=truth, audit_state=None)
    if state == "null":
        return rec
    if state in ("pending", "pending_stale"):
        audit_state.mark_pending(rec)
        if state == "pending_stale":
            rec.audit_state = {**rec.audit_state,
                               "at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
        return rec
    audit_state.record_audit(rec, ran=state != "not_run", reason="audit_failed" if state == "not_run" else None)
    if state == "done_content_changed":
        if kind == "cover_letter":
            rec.letter_data = {"body": {"paragraphs": ["y"]}}
        else:
            rec.tailored_data = {"summary": "y"}
    return rec


@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("variant", VARIANTS)
def test_an_unreadable_stored_report_is_an_open_point_in_every_audit_state(kind, state, variant):
    rec = _record(kind, _unreadable(variant), state)
    if state == "pending":
        # ADR-107: a running re-check is told through the agent envelope's audit_pending,
        # it is not waited for and not a point of its own
        assert audit_state.pending(rec)
        return
    assert review_signals.undecided_open_points(SimpleNamespace(status="ready", **vars(rec))) == 1
    held = review_signals.open_points_pending(rec)
    assert held is not None
    assert held["details_key"] == "terminal-review-open" and held["resolver"] == "decide_open"
    keys = [n.get("key") for n in held["notes"]]
    assert keys.count(NOT_RECHECKED) == 1, keys  # said once, never twice


@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
@pytest.mark.parametrize("state", ("null", "done"))
def test_a_readable_clean_report_names_no_open_point(kind, state):
    """The control: the check reads the report, it does not flag every document."""
    rec = _record(kind, copy.deepcopy(CLEAN), state)
    assert review_signals.open_points_pending(rec) is None
    assert review_signals.open_points_check(rec) is None


@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
def test_no_stored_report_keeps_its_meaning(kind):
    """A row with no report at all is unchanged: a legacy row (NULL audit state) names no
    point; an audit that did not run is a point through the audit state."""
    assert review_signals.open_points_check(_record(kind, None, "null")) is None
    assert review_signals.open_points_pending(_record(kind, None, "not_run")) is not None


# ── the doors (real ASGI stack + the agent tools) ───────────────────────────


@pytest_asyncio.fixture
async def client(db):  # noqa: F811
    from applire.auth import get_auth_provider
    from applire.auth.no_auth import NoAuthProvider
    from applire.db.session import get_db
    from applire.routers.cover_letter import router as letter_router
    from applire.routers.cv import router as cv_router
    from applire.routers.review import router as review_router

    app = FastAPI()
    for r in (cv_router, letter_router, review_router):
        app.include_router(r)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_auth_provider] = lambda: NoAuthProvider()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
def doc(request, kind):
    """The seeded CV or letter (one per test: both fixtures seed the same owner)."""
    return request.getfixturevalue("ready_cv" if kind == "cv" else "red_letter")


async def _doc(db, kind, rec, variant):  # noqa: F811
    """The CV or the letter, with a clean final review, an audit that ran on exactly
    this content, and a stored report that cannot be read."""
    rec.ats_report = _ats()
    rec.truthfulness_report = _unreadable(variant)
    audit_state.record_audit(rec, ran=True)
    await db.commit()
    return rec, ("cv" if kind == "cv" else "cover-letter")


def _render_patches():
    return [
        patch("applire.services.cv.get_cv_html", new=AsyncMock(return_value="<html>cv</html>")),
        patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"%PDF-1.7")),
        patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(return_value=b"%PDF-1.7")),
    ]


async def _get(client, url):
    from contextlib import ExitStack

    with ExitStack() as stack:
        for p in _render_patches():
            stack.enter_context(p)
        return await client.get(url)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
@pytest.mark.parametrize("variant", VARIANTS)
async def test_the_pdf_door_serves_a_document_whose_stored_report_cannot_be_read(
    client, db, doc, kind, variant,  # noqa: F811
):
    rec, path = await _doc(db, kind, doc, variant)
    r = await _get(client, f"/api/{path}/{rec.id}/pdf")
    assert r.status_code == 200 and r.content[:4] == b"%PDF", r.text
    assert review_signals.undecided_open_points(rec) == 1  # the person is still told


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
@pytest.mark.parametrize("variant", VARIANTS)
async def test_the_word_door_serves_a_document_whose_stored_report_cannot_be_read(
    client, db, doc, kind, variant,  # noqa: F811
):
    rec, path = await _doc(db, kind, doc, variant)
    r = await _get(client, f"/api/{path}/{rec.id}/docx")
    assert r.status_code == 200 and r.content[:2] == b"PK", r.text
    assert review_signals.undecided_open_points(rec) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
@pytest.mark.parametrize("via", ["link", "session"])
async def test_the_signed_html_link_and_the_session_preview_both_serve_it(
    db, doc, kind, via,  # noqa: F811
):
    from applire.auth.deps_links import user_or_signed_link
    from applire.db.session import get_db
    from applire.routers.cover_letter import router as letter_router
    from applire.routers.cv import router as cv_router

    rec, path = await _doc(db, kind, doc, "unknown_verdict")
    user = SimpleNamespace(id=rec.user_id)

    async def _auth(request: Request):
        if via == "link":
            request.state.signed_link = True
        return user

    app = FastAPI()
    app.include_router(cv_router)
    app.include_router(letter_router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[user_or_signed_link] = _auth
    with patch("applire.services.cv.get_cv_html", new=AsyncMock(return_value="<html>cv</html>")), \
         patch("applire.services.cover_letter.get_cover_letter_html",
               new=AsyncMock(return_value="<html>letter</html>")), \
         patch("applire.routers.cover_letter.get_cover_letter_html",
               new=AsyncMock(return_value="<html>letter</html>")):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
            r = await ac.get(f"/api/{path}/{rec.id}/html")
    assert r.status_code == 200, r.text  # ADR-107: the link serves too
    assert review_signals.undecided_open_points(rec) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
async def test_the_card_serves_it_as_not_rechecked(client, db, doc, kind):  # noqa: F811
    rec, path = await _doc(db, kind, doc, "missing_required_key")
    body = (await client.get(f"/api/{path}/{rec.id}/ats-report")).json()
    row = next(c for c in body["report"]["checks"] if c["id"] == "terminal-review")
    assert row["details_key"] == "terminal-review-open" and row["resolver"] == "decide_open"
    assert [n["key"] for n in row["notes"]] == [NOT_RECHECKED]
    assert row["details_params"] == {"count": 1}
    assert body["truthfulness"]["available"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
async def test_the_agent_status_names_it_as_an_undecided_point(db, doc, kind):  # noqa: F811
    from applire.mcp.server import get_cover_letter_status, get_cv_status

    rec, _ = await _doc(db, kind, doc, "unknown_checker")
    with patch("applire.mcp.server.get_db", return_value=_db_cm(db)), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        status = await (get_cv_status(str(rec.id)) if kind == "cv" else get_cover_letter_status(str(rec.id)))
    op = status["open_points"]
    assert op["count"] == 1 and op["decided"] is False and op["basis"]
    assert op["tell_person_before_sending"] is True
    assert "html_url" in status  # ADR-107: the link is always given


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
async def test_the_documents_list_names_it_as_an_open_point(db, doc, kind):  # noqa: F811
    from applire.services.documents import _open_points

    rec, _ = await _doc(db, kind, doc, "wrong_type")
    assert _open_points(rec) == 1


# ── the exits: "Passt so" and a re-check that writes a readable report ───────


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
async def test_passt_so_on_the_served_card_decides_it(client, db, doc, kind):  # noqa: F811
    rec, path = await _doc(db, kind, doc, "unknown_verdict")
    report = (await client.get(f"/api/{path}/{rec.id}/ats-report")).json()["report"]
    basis = next(c for c in report["checks"] if c["id"] == "terminal-review")["open_points_hash"]
    r = await client.post(f"/api/{path}/{rec.id}/review/kept",
                          json={"finding_key": TERMINAL, "keep": True, "basis": basis})
    assert r.status_code == 200, r.text
    await db.refresh(rec)
    assert review_signals.open_points_pending(rec) is None
    assert (await _get(client, f"/api/{path}/{rec.id}/docx")).status_code == 200


def _recheck_patches(kind, truth):
    """The re-check's real seam (``review_actions.recheck`` → the audit), with the
    render and the truth audit's model work replaced."""
    from applire.services import cover_letter as cl_mod
    from applire.services import cv as cv_mod

    common = [
        patch("applire.services.ats_audit.extract_text_and_pages", new=MagicMock(return_value=("text", 1))),
        patch.object(cv_mod, "get_cv_html", new=AsyncMock(return_value="<html></html>")),
        patch.object(cv_mod, "_html_to_pdf", new=AsyncMock(return_value=b"pdf")),
        patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(return_value=b"pdf")),
    ]
    if kind == "cv":
        return common + [patch.object(cv_mod, "_truth_audit", new=AsyncMock(return_value=truth))]
    return common + [patch.object(cl_mod, "_letter_truth_audit", new=AsyncMock(return_value=truth))]


async def _recheck(db, kind, rec, truth):
    from contextlib import ExitStack

    from applire.services import review_actions as ra

    with ExitStack() as stack:
        for p in _recheck_patches(kind, truth):
            stack.enter_context(p)
        await ra.recheck(kind, rec.id, db, user_id=rec.user_id)
    await db.refresh(rec)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
async def test_a_recheck_that_writes_a_readable_report_clears_the_point(client, db, doc, kind):  # noqa: F811
    rec, path = await _doc(db, kind, doc, "unknown_verdict")
    assert review_signals.open_points_pending(rec) is not None
    assert (await _get(client, f"/api/{path}/{rec.id}/docx")).status_code == 200  # served before too
    await _recheck(db, kind, rec, copy.deepcopy(CLEAN))
    TruthfulnessReport.model_validate(rec.truthfulness_report)
    assert review_signals.open_points_pending(rec) is None
    assert (await _get(client, f"/api/{path}/{rec.id}/docx")).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
async def test_a_recheck_whose_truth_audit_returns_nothing_keeps_the_point(client, db, doc, kind):  # noqa: F811
    """A re-check that cannot complete keeps the stored report — still unreadable, so
    still an open point (the file is served all the same)."""
    rec, path = await _doc(db, kind, doc, "unknown_verdict")
    await _recheck(db, kind, rec, None)
    assert json.dumps(rec.truthfulness_report) == json.dumps(_unreadable("unknown_verdict"))
    assert review_signals.open_points_pending(rec) is not None
    assert (await _get(client, f"/api/{path}/{rec.id}/docx")).status_code == 200

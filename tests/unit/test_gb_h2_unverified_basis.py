# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (holds, round 2): the "changed after the last check" card
always names the basis a "Passt so" binds to (GB-6).

The unverified card binds to ``unreviewed_changes_hash`` — the hash of the measured
delta. When no delta was measured (the measurement is fail-open, or the correction
facts could not be read), the persisted row has no hash. Such a card binds to the hash
of its state and its lines, the same fallback a held row without ``open_points_hash``
has, and the served row carries that basis. So a keep without the card's current basis
is refused on both doors, a keep with it is accepted, and a decision stored without a
basis does not count as a decision on this card. Personas are synthetic.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.services import review_signals  # noqa: E402
from applire.services.review_issues import ReviewSettle  # noqa: E402
from applire.services.terminal_review_outcome import (  # noqa: E402
    build_terminal_review_check,
    settle_to_outcome,
)

sys.path.insert(0, str(Path(__file__).parent))
from test_cv_docx_endpoint import db  # noqa: E402,F401
from test_dh1_reviewer_tags import _db_cm  # noqa: E402
from test_sorbet_l_letter_open_points import _claim, _truth, red_letter  # noqa: E402,F401

TERMINAL = review_signals.TERMINAL_REVIEW_KEY
BLOCK = "Bullet 'Led a team of 40' is not backed by the vault"
CLEAN = _truth(_claim("Python", "grounded"))


def _unverified_row() -> dict:
    """What this branch persists when a correction landed after the verdict and no
    delta was measured: the unverified state, no ``unreviewed_changes_hash``."""
    outcome = settle_to_outcome(
        ReviewSettle(path="exhausted", approved=False, blocking_issues=(BLOCK,), minor_issues=(),
                     rounds=2, settled={"summary": "d2"}, verdict_draft={"summary": "d1"}),
        chain_id="cv_terminal_review", reviewed_draft={"summary": "d1"},
    )
    return build_terminal_review_check(outcome).model_dump()


def _ats(row: dict) -> dict:
    return {"version": 1, "document": "cover_letter", "passed": 0, "failed": 0, "not_applicable": 1,
            "checks": [row], "keywords": {"present": [], "missing": [], "present_unsupported": []}}


def _rec(row: dict, state=None):
    return SimpleNamespace(letter_data={}, ats_report=_ats(row), review_state=state, origin="pipeline",
                           truthfulness_report=CLEAN, audit_state=None)


def test_this_branch_persists_an_unverified_row_without_a_delta_hash_when_no_delta_was_measured():
    row = _unverified_row()
    assert row["details_key"] == "terminal-review-unverified"
    assert row["unreviewed_changes_hash"] is None and row["unreviewed_changes"] is None


def test_the_unverified_card_without_a_delta_hash_names_a_basis_and_serves_it():
    rec = _rec(_unverified_row())
    check = review_signals.open_points_check(rec)
    basis = review_signals.decision_basis(check)
    assert isinstance(basis, str) and len(basis) == 16
    served = review_signals.with_open_points_check(rec.ats_report, rec)
    row = next(c for c in served["checks"] if c["id"] == "terminal-review")
    assert row["unreviewed_changes_hash"] == basis  # what the web card sends back
    # the basis binds to what the card shows: other lines, another basis
    other = _unverified_row()
    other["notes"] = [{**other["notes"][0], "text": "Another finding"}]
    assert review_signals.decision_basis(review_signals.open_points_check(_rec(other))) != basis


def test_a_measured_delta_hash_stays_the_basis():
    row = {**_unverified_row(), "unreviewed_changes_hash": "a" * 16,
           "unreviewed_changes": [{"section_id": "summary", "before": "d1", "after": "d2"}]}
    assert review_signals.decision_basis(review_signals.open_points_check(_rec(row))) == "a" * 16


def test_a_decision_stored_without_a_basis_is_no_decision_on_this_card():
    state = {"walked_at": None, "decisions": [{
        "finding_key": TERMINAL, "label": "terminal-review", "action": "kept", "basis": None,
        "at": "2026-11-28T10:00:00+00:00",
    }]}
    assert review_signals.open_points_pending(_rec(_unverified_row(), state)) is not None


async def _held_letter(db, red_letter):  # noqa: F811
    red_letter.ats_report = _ats(_unverified_row())
    red_letter.truthfulness_report = CLEAN
    await db.commit()
    assert review_signals.open_points_pending(red_letter) is not None
    return red_letter


async def _app(db):  # noqa: F811
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from applire.auth import get_auth_provider
    from applire.auth.no_auth import NoAuthProvider
    from applire.db.session import get_db
    from applire.routers.cover_letter import router as letter_router
    from applire.routers.review import router as review_router

    app = FastAPI()
    app.include_router(review_router)
    app.include_router(letter_router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_auth_provider] = lambda: NoAuthProvider()
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


@pytest.mark.asyncio
async def test_the_web_keep_without_the_cards_basis_is_refused_and_with_it_accepted(db, red_letter):  # noqa: F811
    cl = await _held_letter(db, red_letter)
    url = f"/api/cover-letter/{cl.id}/review/kept"
    async with await _app(db) as ac:
        for body in ({"finding_key": TERMINAL, "keep": True},
                     {"finding_key": TERMINAL, "keep": True, "basis": ""}):
            r = await ac.post(url, json=body)
            assert r.status_code == 409, r.text
            assert set(r.json()["detail"]) == {"error", "message", "reread"}
        assert review_signals.open_points_pending(cl) is not None
        report = (await ac.get(f"/api/cover-letter/{cl.id}/ats-report")).json()["report"]
        basis = next(c for c in report["checks"] if c["id"] == "terminal-review")["unreviewed_changes_hash"]
        assert basis
        r = await ac.post(url, json={"finding_key": TERMINAL, "keep": True, "basis": basis})
        assert r.status_code == 200, r.text
    await db.refresh(cl)
    assert review_signals.open_points_pending(cl) is None


async def _tool(db, name, args):  # noqa: F811
    from applire.mcp.server import mcp

    with patch("applire.mcp.server.get_db", return_value=_db_cm(db)), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        out = await mcp.call_tool(name, args)
    return out[0] if isinstance(out, tuple) else out


@pytest.mark.asyncio
async def test_the_agent_keep_without_the_cards_basis_is_refused_and_after_the_status_read_accepted(
    db, red_letter,  # noqa: F811
):
    cl = await _held_letter(db, red_letter)
    lid = str(cl.id)
    for args in ({"cover_letter_id": lid, "keep": True}, {"cover_letter_id": lid, "keep": True, "basis": ""}):
        with pytest.raises(Exception) as exc:
            await _tool(db, "decide_open_points", args)
        assert "changed since they were read" in str(exc.value)
    assert review_signals.open_points_pending(cl) is not None
    status = json.loads((await _tool(db, "get_cover_letter_status", {"cover_letter_id": lid}))[0].text)
    basis = status["open_points"]["basis"]
    assert basis and status["open_points"]["decided"] is False
    out = json.loads((await _tool(
        db, "decide_open_points", {"cover_letter_id": lid, "keep": True, "basis": basis},
    ))[0].text)
    assert out["open_points"]["decided"] is True
    await db.refresh(cl)
    assert review_signals.open_points_pending(cl) is None

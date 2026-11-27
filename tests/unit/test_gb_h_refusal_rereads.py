# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GB-6: a refused "Passt so" says that the card changed and where to read it again.

On both doors the refusal carries no state of the card. The REST 409 names the
report route to read again (``reread``); the agent tool names the status read. A
retry with a guessed basis is refused again; a retry with the basis from a fresh
read is accepted. The agent door is driven through ``mcp.call_tool`` (the real tool
registry and its error path).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.services import review_signals  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from test_cv_docx_endpoint import db  # noqa: E402,F401
from test_dh1_reviewer_tags import _db_cm  # noqa: E402
from test_sorbet_l_letter_open_points import red_letter  # noqa: E402,F401

TERMINAL = review_signals.TERMINAL_REVIEW_KEY
GUESSES = ("deadbeefdeadbeef", "0000000000000000", None)


def _current(cl) -> str:
    return review_signals.decision_basis(review_signals.open_points_check(cl))


def _served_basis(report: dict) -> str | None:
    """The basis the web card sends: the open-points check's ``open_points_hash``."""
    for c in report.get("checks") or []:
        if c.get("open_points_hash"):
            return c["open_points_hash"]
    return None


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
async def test_the_web_refusal_names_where_to_read_the_card_again(db, red_letter):  # noqa: F811
    current = _current(red_letter)
    url = f"/api/cover-letter/{red_letter.id}/review/kept"
    async with await _app(db) as ac:
        for guess in GUESSES:
            body = {"finding_key": TERMINAL, "keep": True}
            if guess:
                body["basis"] = guess
            r = await ac.post(url, json=body)
            assert r.status_code == 409, r.text
            detail = r.json()["detail"]
            assert set(detail) == {"error", "message", "reread"}
            assert detail["error"] == "open_points_changed"
            assert detail["reread"] == f"/api/cover-letter/{red_letter.id}/ats-report"
            assert current not in r.text
        assert review_signals.open_points_pending(red_letter) is not None

        report = (await ac.get(detail["reread"])).json()["report"]
        basis = _served_basis(report)
        assert basis == current
        r = await ac.post(url, json={"finding_key": TERMINAL, "keep": True, "basis": basis})
        assert r.status_code == 200, r.text
    await db.refresh(red_letter)
    assert review_signals.open_points_pending(red_letter) is None


async def _tool(db, name, args):  # noqa: F811
    from applire.mcp.server import mcp

    with patch("applire.mcp.server.get_db", return_value=_db_cm(db)), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        out = await mcp.call_tool(name, args)
    return out[0] if isinstance(out, tuple) else out


@pytest.mark.asyncio
async def test_the_agent_refusal_names_the_status_read_and_a_guess_is_refused_again(db, red_letter):  # noqa: F811
    current = _current(red_letter)
    lid = str(red_letter.id)
    for guess in GUESSES[:2]:
        with pytest.raises(Exception) as exc:
            await _tool(db, "decide_open_points", {"cover_letter_id": lid, "keep": True, "basis": guess})
        text = str(exc.value)
        assert "changed since they were read" in text
        assert "get_cover_letter_status.open_points" in text
        assert current not in text
    assert review_signals.open_points_pending(red_letter) is not None

    status = json.loads((await _tool(db, "get_cover_letter_status", {"cover_letter_id": lid}))[0].text)
    basis = status["open_points"]["basis"]
    assert basis == current
    out = json.loads((await _tool(
        db, "decide_open_points", {"cover_letter_id": lid, "keep": True, "basis": basis},
    ))[0].text)
    assert out["open_points"]["decided"] is True
    await db.refresh(red_letter)
    assert review_signals.open_points_pending(red_letter) is None

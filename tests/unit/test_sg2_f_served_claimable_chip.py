# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-103 (GB-27, SG-13): the statement check's "not backed" on a skill chip the keyword
ledger lists as claimable is a point and holds the CV; a word comparison's miss on such a
chip stays "related" (ADR-052 §3, #249) and holds nothing. Driven through the serving
function, and written to ``frontend/lib/__tests__/fixtures/served-claimable-chip-cv.json``
for the web's twin (``isRelatedClaim``); ``APPLIRE_UPDATE_SERVED_FIXTURES=1`` rewrites it.
Personas and terms synthetic."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch
import uuid

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_dh_fix2_served_one_count import _FIXTURES, _record, _truth  # noqa: E402

from applire.schemas.ats import ATSReportResponse  # noqa: E402
from applire.services import finding_registry  # noqa: E402

CALL_CHIP = "Articulate Storyline"
WORD_CHIP = "Moodle"
REASON = "The profile names e-learning projects but no authoring tool."


def _chip(text: str, checker: str, key: str, params: dict | None = None) -> dict:
    return {"claim": {"text": text, "location": "skills[8]" if text == CALL_CHIP else "skills[9]", "kind": "skill"},
            "verdict": {"verdict": "unbacked", "checker": checker, "evidence": [], "detail": "",
                        "detail_key": key, "detail_params": params or {}}}


def _served_record():
    rec = _record("cv")
    ats = copy.deepcopy(rec.ats_report)
    ats["keywords"]["claimable_concepts"] = [CALL_CHIP, WORD_CHIP]
    truth = _truth("cv")
    truth["claims"] += [
        _chip(CALL_CHIP, "statement_check", "statementNotBacked",
              {"statement_check": "not_backed", "reason_known": "yes", "reason": REASON}),
        _chip(WORD_CHIP, "grounding", "skillNoEvidence"),
    ]
    truth["counts"]["unbacked"] += 2
    finding_registry.annotate_truthfulness(truth)
    rec.ats_report, rec.truthfulness_report = ats, truth
    return rec


async def _served() -> dict:
    from applire.services import cv as svc

    rec = _served_record()
    with patch.object(svc, "_load_cv", AsyncMock(return_value=rec)):
        resp = await svc.get_cv_ats_report(rec.id, AsyncMock(), user_id=uuid.uuid4())
    assert isinstance(resp, ATSReportResponse)
    return {"ats": json.loads(resp.model_dump_json()), "truth": rec.truthfulness_report}


def _card(wire):
    (card,) = [c for c in wire["ats"]["report"]["checks"] if c["id"] == "terminal-review"]
    return card


@pytest.mark.asyncio
async def test_the_calls_not_backed_chip_is_a_point_on_the_served_card():
    card = _card(await _served())
    points = [n for n in card["notes"] if n.get("point")]
    texts = " ".join(str(n.get("text") or "") + " " + " ".join(n.get("subjects") or []) for n in points)
    assert CALL_CHIP in texts
    assert WORD_CHIP not in texts
    assert card["details_params"]["count"] == len(points)


@pytest.mark.asyncio
async def test_the_frontend_fixture_is_the_served_response():
    text = json.dumps(await _served(), ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    path = _FIXTURES / "served-claimable-chip-cv.json"
    if os.environ.get("APPLIRE_UPDATE_SERVED_FIXTURES") == "1":
        path.write_text(text, encoding="utf-8")
    if not _FIXTURES.parent.parent.parent.is_dir():
        pytest.skip("frontend tree not checked out")
    assert path.read_text(encoding="utf-8") == text, (
        "the served response changed — rerun with APPLIRE_UPDATE_SERVED_FIXTURES=1")

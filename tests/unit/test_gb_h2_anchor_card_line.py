# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ruling T-6 (GB-16) at the agent door: an advice line for a final-review finding whose
words are not in the delivered document carries ``why`` — the card's English line — through
``mcp.call_tool`` (``get_cv_status``); advice whose words were found, and a point that holds,
carry none."""
import json
import sys
from pathlib import Path

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

sys.path.insert(0, str(Path(__file__).parent))
from test_cv_docx_endpoint import client, db, ready_cv  # noqa: E402,F401
from test_dh1_reviewer_tags import _ats, _call, _finding  # noqa: E402

WHY = "Refers to text that is not in your document as written. It does not hold the download."
NOT_FOUND = {**_finding("The entry describes infrastructure-as-code through Helm charts."),
             "anchor": "infrastructure-as-code", "anchor_found": False}
FOUND_ADVICE = {**_finding("The CV does not use the posting's term Terraform.", "coverage"), "anchor": "Terraform"}
TRUTH = {**_finding("The entry claims a SOC 2 audit the profile does not record.", "truth"), "anchor": "SOC 2 audit"}


def test_the_agent_line_is_the_card_line():
    from applire.mcp.server import ANCHOR_NOT_FOUND_WHY

    en = json.loads((_backend.parent / "frontend/messages/en.json").read_text())
    assert ANCHOR_NOT_FOUND_WHY == WHY == en["ats"]["terminalReview"]["anchorNotFound"]


@pytest.mark.asyncio
async def test_an_unanchored_finding_reaches_the_agent_with_why(client, db, ready_cv):  # noqa: F811
    ready_cv.ats_report = _ats([TRUTH, NOT_FOUND, FOUND_ADVICE], count=2)
    await db.commit()
    status = json.loads((await _call(db, "get_cv_status", {"cv_id": str(ready_cv.id)}))[0].text)
    op = status["open_points"]
    assert op["count"] == 1
    whys = {a["text"]: a.get("why") for a in op["advice"]}
    assert whys == {NOT_FOUND["text"]: WHY, FOUND_ADVICE["text"]: None}
    # the point that holds is no advice line, and the line rides once
    assert TRUTH["text"] not in whys
    assert json.dumps(status).count(WHY) == 1

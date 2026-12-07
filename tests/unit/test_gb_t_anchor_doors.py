# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GB-16: a final-review point whose anchor is not in the delivered document (also after one
re-ask) is shown without holding — on the REST download and on the agent door
(``get_cv_status`` through ``mcp.call_tool``) it arrives as advice, never as a finding
to decide. The shape is re-probe CV cee43b61's (synthetic persona), trimmed."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

sys.path.insert(0, str(Path(__file__).parent))
from test_cv_docx_endpoint import client, db, ready_cv  # noqa: E402,F401
from test_dh1_reviewer_tags import _ats, _call, _finding  # noqa: E402

from applire.schemas.ats import ATSReport  # noqa: E402
from applire.services import review_signals  # noqa: E402

NOT_FOUND = {**_finding("The entry describes infrastructure-as-code through Helm charts."),
             "anchor": "infrastructure-as-code", "anchor_found": False}
TRUTH = {**_finding("The entry claims a SOC 2 audit the profile does not record.", "truth"),
         "anchor": "SOC 2 audit"}


@pytest.mark.asyncio
async def test_a_point_not_found_alone_downloads_and_reaches_the_agent_as_advice(client, db, ready_cv):  # noqa: F811
    ready_cv.ats_report = _ats([NOT_FOUND], count=1)
    await db.commit()
    r = await client.get(f"/api/cv/{ready_cv.id}/docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    status = json.loads((await _call(db, "get_cv_status", {"cv_id": str(ready_cv.id)}))[0].text)
    op = status["open_points"]
    assert (op["count"], op["decided"], op["findings"]) == (0, True, [])
    assert [a["text"] for a in op["advice"]] == [NOT_FOUND["text"]] and op["advice"][0]["blocks"] is False


@pytest.mark.asyncio
async def test_beside_a_truth_point_only_the_truth_point_is_counted(client, db, ready_cv):  # noqa: F811
    ready_cv.ats_report = _ats([TRUTH, NOT_FOUND], count=2)
    await db.commit()
    r = await client.get(f"/api/cv/{ready_cv.id}/docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"  # ADR-107: served; the person is told
    await db.refresh(ready_cv)
    assert review_signals.open_points_count(review_signals.open_points_pending(ready_cv)) == 1
    status = json.loads((await _call(db, "get_cv_status", {"cv_id": str(ready_cv.id)}))[0].text)
    op = status["open_points"]
    assert op["count"] == 1 and [a["text"] for a in op["advice"]] == [NOT_FOUND["text"]]


def test_the_anchor_marks_survive_the_report_schema_on_the_wire():
    rec = SimpleNamespace(ats_report=_ats([TRUTH, NOT_FOUND], count=2), review_state=None,
                          truthfulness_report=None, origin="pipeline", audit_state=None)
    wire = ATSReport.model_validate(review_signals.with_open_points_check(rec.ats_report, rec)).model_dump()
    notes = next(c for c in wire["checks"] if c["id"] == "terminal-review")["notes"]
    got = [(n["anchor"], n["anchor_found"], n["point"], bool(n["advice"])) for n in notes if n["kind"] == "finding"]
    assert got == [("SOC 2 audit", None, True, False), ("infrastructure-as-code", False, False, True)]

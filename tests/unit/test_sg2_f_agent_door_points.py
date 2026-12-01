# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""Sorbet SG2-F — the agent door and the web door agree on a held document.

* the status tools name the open points WITH their text (the web card's lines), not
  only their count and basis;
* a take-out the web card performs ("Entfernen") is performed at the agent door
  (`take_out_point`), also after the figure take-out could not be made cleanly.

Every promise is driven through `mcp.call_tool` (the real input schema, the identity
wrapper, the result marking), never by calling the tool function. Synthetic vault;
the placement judge, the editor and the removal rewrite are doubles; no Docker."""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse
from test_adr101_clearing_exits import _vault, seeded  # noqa: E402,F401
from test_gb_m_figure_card import (  # noqa: E402
    MES_EN, MES_EN_WORK, MAINT_EN, Editor, Judge, _content, _figure_rows, _render, _vault_for,
)
from test_mcp_render_document import _cv_patches, _db_cm, db  # noqa: E402,F401

OTHER = "Led the laboratory IT team."


async def _call(seeded, name, args, provider=None, rewrite=None):  # noqa: F811
    """One tool call through the MCP door, with the doubles of the figure card tests."""
    from applire.mcp.server import mcp
    from applire.services import review_actions as ra

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    patches = [p1, p2, p3, p4,
               patch("applire.services.cv.get_provider", return_value=Judge()),
               patch("applire.mcp.server.get_provider", return_value=provider or Editor()),
               patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])),
               patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v)]
    if rewrite is not None:
        patches.append(patch.object(ra, "_rewriter", return_value=rewrite))
    for p in patches:
        p.start()
    try:
        out = await mcp.call_tool(name, args)
    finally:
        for p in reversed(patches):
            p.stop()
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


async def _held(seeded, kind="figureOnOtherWork", content=None):  # noqa: F811
    from applire.models.cv import GeneratedCV

    await _vault(seeded["db"], _vault_for(kind))
    result = await _render(seeded, content or _content(MES_EN, OTHER))
    assert result["open_points"]["decided"] is False, result.get("open_points")
    record = await seeded["db"].get(GeneratedCV, uuid.UUID(result["document_id"]))
    return result["document_id"], record


def _removing(line):
    """The removal rewrite double: the section without ``line``."""
    seen: list = []

    async def rewrite(kind_, record_, section_id, text, forms, provider, *, language, figures_only=False, **kw):
        from applire.services.review_rewrite import RemovalRewrite

        seen.append((section_id, forms, figures_only))
        return RemovalRewrite(section_id, text, text.replace(line, "").strip(), True, 1)

    return rewrite, seen


# ── the status tools name the points ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_status_tool_names_each_open_point_with_its_text_and_a_sentence(seeded):
    cv_id, _record = await _held(seeded)
    out = await _call(seeded, "get_cv_status", {"cv_id": cv_id})
    op = out["open_points"]
    assert op["decided"] is False and op["count"] == 1
    assert [f["text"] for f in op["findings"]] == [MES_EN]
    f = op["findings"][0]
    assert f["key"] == "oracle.figure_placement" and f["point"] is True
    assert f["plain"].endswith("Did exactly this work produce that result?")
    # the points' text is the document's own wording: marked like the document
    uc = out["untrusted_content"]
    assert uc["kind"] == "generated_document"
    assert {"open_points.findings[].text", "open_points.findings[].plain"} <= set(uc["fields"])
    # the sentence quotes the document's statement: its words are marked too
    assert MES_EN.rstrip(".") in f["plain"]


@pytest.mark.asyncio
async def test_status_tool_names_as_many_points_as_it_counts(seeded):
    cv_id, _record = await _held(seeded, content=_content(MES_EN, MAINT_EN))
    op = (await _call(seeded, "get_cv_status", {"cv_id": cv_id}))["open_points"]
    assert op["count"] == 2 and sorted(f["text"] for f in op["findings"]) == sorted([MES_EN, MAINT_EN])


@pytest.mark.asyncio
async def test_kept_points_stay_named_after_the_human_kept_them(seeded):
    cv_id, _record = await _held(seeded)
    basis = (await _call(seeded, "get_cv_status", {"cv_id": cv_id}))["open_points"]["basis"]
    out = await _call(seeded, "decide_open_points", {"cv_id": cv_id, "keep": True, "basis": basis})
    assert out["open_points"]["decided"] is True
    assert [f["text"] for f in out["open_points"]["findings"]] == [MES_EN]


# ── the take-out the web card performs ────────────────────────────────────────


@pytest.mark.asyncio
async def test_agent_take_out_after_a_refused_figure_proposal_releases_the_document(seeded):
    """The gate-set case: the figure could not be taken out cleanly, the web card then
    offered "Entfernen" — the agent door now does the same."""
    cv_id, record = await _held(seeded)
    refused = await _call(seeded, "propose_figure_out", {"cv_id": cv_id, "text": MES_EN},
                          provider=Editor(MES_EN_WORK[:-1] + "; turnaround fell by 30%."))
    assert refused["offered"] is False
    assert "take_out_point" in refused["next"]
    rewrite, seen = _removing(MES_EN)
    out = await _call(seeded, "take_out_point", {"cv_id": cv_id, "text": MES_EN}, rewrite=rewrite)
    assert out["cv_id"] == cv_id and out["taken_out"] is True and out["still_listed"] is False
    assert len(out["changes"]) == 1
    change = out["changes"][0]
    assert MES_EN in change["before"] and MES_EN not in change["after"] and OTHER in change["after"]
    # the whole line, never the figure alone (the web card's figure-placement take-out)
    assert seen and seen[0][2] is False and MES_EN in seen[0][1]
    assert (out["open_points"] or {}).get("decided", True) is True, out["open_points"]
    await seeded["db"].refresh(record)
    assert _figure_rows(record) == {}
    assert out["untrusted_content"]["kind"] == "generated_document"
    # the decision is the web card's: taken out, undoable on the card
    decisions = (record.review_state or {}).get("decisions") or []
    assert any(d.get("action") == "taken_out" for d in decisions), decisions
    status = await _call(seeded, "get_cv_status", {"cv_id": cv_id})
    assert (status.get("open_points") or {}).get("decided", True) is True


@pytest.mark.asyncio
async def test_agent_take_out_of_one_point_leaves_the_other_held(seeded):
    cv_id, _record = await _held(seeded, content=_content(MES_EN, MAINT_EN))
    rewrite, _seen = _removing(MAINT_EN)
    out = await _call(seeded, "take_out_point", {"cv_id": cv_id, "text": MAINT_EN}, rewrite=rewrite)
    op = out["open_points"]
    assert op["decided"] is False and op["count"] == 1
    assert [f["text"] for f in op["findings"]] == [MES_EN]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [OTHER, "not a line of this document", ""])
async def test_agent_take_out_resolves_only_an_open_point_by_its_text(seeded, text):
    from mcp.server.fastmcp.exceptions import ToolError

    cv_id, record = await _held(seeded)
    rewrite, seen = _removing(MES_EN)
    with pytest.raises(ToolError) as exc:
        await _call(seeded, "take_out_point", {"cv_id": cv_id, "text": text}, rewrite=rewrite)
    assert "No open point with that text" in str(exc.value)
    assert seen == []
    await seeded["db"].refresh(record)
    assert MES_EN in _figure_rows(record), "nothing was written"


@pytest.mark.asyncio
async def test_agent_take_out_needs_exactly_one_document(seeded):
    from mcp.server.fastmcp.exceptions import ToolError

    with pytest.raises(ToolError, match="exactly one"):
        await _call(seeded, "take_out_point", {"text": MES_EN})


@pytest.mark.asyncio
@pytest.mark.parametrize("refusal", ["TakeOutStemOnly", "TakeOutProtectedName", "RewriteUnavailable"])
async def test_agent_take_out_the_code_cannot_make_names_the_human_s_ways(seeded, refusal):
    from mcp.server.fastmcp.exceptions import ToolError

    from applire.services import review_actions as ra

    cv_id, record = await _held(seeded)
    with patch.object(ra, "take_out", side_effect=getattr(ra, refusal)("x")):
        with pytest.raises(ToolError) as exc:
            await _call(seeded, "take_out_point", {"cv_id": cv_id, "text": MES_EN})
    msg = str(exc.value)
    assert "cannot take this point out by itself" in msg and "decide_open_points" in msg
    assert MES_EN not in msg


# ── GB-26: the optional "still missing" note, on every card state ─────────────

MISSING = {"kind": "note", "key": "cv.missing_terms", "subjects": ["Kubernetes", "Terraform"],
           "text": "Backed terms the CV does not use word for word: Kubernetes, Terraform."}


async def _with_note(seeded, record, terminal: dict | None = None):
    """Append the GB-26 note to the record's persisted ``terminal-review`` row (or
    replace the row with ``terminal``, plus the note)."""
    report = dict(record.ats_report or {})
    checks = [dict(c) for c in report.get("checks") or []]
    row = next((c for c in checks if c.get("id") == "terminal-review"), None)
    if terminal is not None:
        checks = [c for c in checks if c.get("id") != "terminal-review"] + [dict(terminal)]
        row = checks[-1]
    elif row is None:
        row = {"id": "terminal-review", "status": "fail", "details_key": "terminal-review-open"}
        checks.append(row)
    row["notes"] = [*(row.get("notes") or []), dict(MISSING)]
    report["checks"] = checks
    record.ats_report = report
    await seeded["db"].commit()


@pytest.mark.asyncio
async def test_gb26_note_on_a_held_document_is_advice_never_a_point(seeded):
    cv_id, record = await _held(seeded)
    before = (await _call(seeded, "get_cv_status", {"cv_id": cv_id}))["open_points"]
    await _with_note(seeded, record)
    op = (await _call(seeded, "get_cv_status", {"cv_id": cv_id}))["open_points"]
    assert op["count"] == before["count"] and op["findings"] == before["findings"]
    notes = [a for a in op.get("advice", []) if a["key"] == "cv.missing_terms"]
    assert len(notes) == 1 and notes[0]["blocks"] is False


@pytest.mark.asyncio
async def test_gb26_note_on_a_clean_document_reaches_the_agent_and_holds_nothing(seeded):
    """The web card shows the note under its clean line; the agent door says it too."""
    from applire.models.cv import GeneratedCV

    await _vault(seeded["db"], _vault_for("figureOnOtherWork"))
    result = await _render(seeded, _content(OTHER))
    cv_id = result["document_id"]
    record = await seeded["db"].get(GeneratedCV, uuid.UUID(cv_id))
    assert not (result.get("open_points") or {}).get("count")
    await _with_note(seeded, record, {"id": "terminal-review", "status": "pass",
                                      "details_key": "terminal-review-clean"})
    out = await _call(seeded, "get_cv_status", {"cv_id": cv_id})
    op = out["open_points"]
    assert op["count"] == 0 and op["decided"] is True and op["findings"] == []
    assert [a["key"] for a in op["advice"]] == ["cv.missing_terms"]
    assert op["advice"][0]["blocks"] is False


# ── the points' text is marked as document content on every door that returns it ──


@pytest.mark.asyncio
async def test_decide_open_points_marks_the_point_text_as_document_content(seeded):
    cv_id, _record = await _held(seeded)
    basis = (await _call(seeded, "get_cv_status", {"cv_id": cv_id}))["open_points"]["basis"]
    out = await _call(seeded, "decide_open_points", {"cv_id": cv_id, "keep": True, "basis": basis})
    assert [f["text"] for f in out["open_points"]["findings"]] == [MES_EN]
    uc = out["untrusted_content"]
    assert uc["kind"] == "generated_document"
    assert uc["fields"] == ["open_points.findings[].text", "open_points.findings[].plain"]


@pytest.mark.asyncio
async def test_apply_figure_out_marks_the_remaining_point_text_as_document_content(seeded):
    cv_id, _record = await _held(seeded, content=_content(MES_EN, MAINT_EN))
    proposal = await _call(seeded, "propose_figure_out", {"cv_id": cv_id, "text": MES_EN})
    assert proposal["offered"] is True
    out = await _call(seeded, "apply_figure_out", {"cv_id": cv_id, "text": MES_EN,
                                                   "line": proposal["line"], "basis": proposal["basis"]})
    assert [f["text"] for f in out["open_points"]["findings"]] == [MAINT_EN]
    assert out["untrusted_content"]["kind"] == "generated_document"
    assert {"open_points.findings[].text", "open_points.findings[].plain"} <= set(out["untrusted_content"]["fields"])


@pytest.mark.asyncio
async def test_take_out_point_marks_the_remaining_point_text_as_document_content(seeded):
    cv_id, _record = await _held(seeded, content=_content(MES_EN, MAINT_EN))
    rewrite, _seen = _removing(MAINT_EN)
    out = await _call(seeded, "take_out_point", {"cv_id": cv_id, "text": MAINT_EN}, rewrite=rewrite)
    assert set(out["untrusted_content"]["fields"]) >= {
        "changes[].before", "changes[].after", "open_points.findings[].text", "open_points.findings[].plain",
    }


@pytest.mark.asyncio
async def test_advice_text_on_the_status_door_is_marked_as_document_content(seeded):
    cv_id, record = await _held(seeded)
    await _with_note(seeded, record)
    out = await _call(seeded, "get_cv_status", {"cv_id": cv_id})
    assert any(a["key"] == "cv.missing_terms" for a in out["open_points"]["advice"])
    # the note's sentence (point_rules.NOTE_SENTENCES, Lead L's row) names the posting
    # terms: its words are marked like the document's
    assert {"open_points.advice[].text", "open_points.advice[].plain"} <= set(out["untrusted_content"]["fields"])


# ── ADR-103: the statement check's "not backed" on a claimable chip ───────────


def _chip(text, checker, key):
    return {"claim": {"text": text, "location": "skills[0]", "kind": "skill"},
            "verdict": {"verdict": "unbacked", "checker": checker, "evidence": [], "detail": "",
                        "detail_key": key, "detail_params": {}, "delivery_class": "A", "resolver": "ask_true"}}


@pytest.mark.asyncio
async def test_status_tool_names_the_chip_the_statement_check_holds_never_a_related_one(seeded):
    cv_id, record = await _held(seeded)
    ats = dict(record.ats_report or {})
    ats["keywords"] = {**(ats.get("keywords") or {}), "claimable_concepts": ["Articulate Storyline", "Moodle"]}
    truth = dict(record.truthfulness_report or {})
    truth["claims"] = [*(truth.get("claims") or []),
                       _chip("Articulate Storyline", "statement_check", "statementNotBacked"),
                       _chip("Moodle", "grounding", "skillNoEvidence")]
    record.ats_report, record.truthfulness_report = ats, truth
    await seeded["db"].commit()
    op = (await _call(seeded, "get_cv_status", {"cv_id": cv_id}))["open_points"]
    texts = [f["text"] for f in op["findings"]]
    assert "Articulate Storyline" in texts and "Moodle" not in texts
    assert op["count"] == len(op["findings"])


# ── Sorbet F-8: the agent reads the re-check of a saved edit like the web does ──


@pytest.mark.asyncio
async def test_the_cv_report_tool_says_pending_while_a_saved_edit_is_rechecked(seeded):
    from applire.services import audit_state

    cv_id, record = await _held(seeded)
    assert (await _call(seeded, "get_cv_ats_report", {"cv_id": cv_id}))["audit_pending"] is False
    record.section_overrides = {"summary": "Led the laboratory IT team of 40."}
    audit_state.mark_pending(record)
    await seeded["db"].commit()
    assert (await _call(seeded, "get_cv_ats_report", {"cv_id": cv_id}))["audit_pending"] is True

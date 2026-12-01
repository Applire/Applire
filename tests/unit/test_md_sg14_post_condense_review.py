# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MD-SG14 (2026-12-01): the letter's review-only round after the shortening pass is the
one review-only round every delivered letter gets (G-2, ADR-102 GARH step 3, ADR-099).

* A rejection that names nothing is asked once for its reason; still unnamed, it is one
  open point the person decides.
* A named finding is classed as everywhere: a truth point holds, advice is shown.
* Nothing rewrites the shortened letter after that review (W3-3a).

Real render path with the REAL ``review_and_refine`` on the terminal chain and a scripted
provider; synthetic persona; no provider calls."""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))
sys.path.insert(0, str(Path(__file__).parent))

import test_letter_v2 as lv2  # noqa: E402
from test_gb_h2_letter_final_review import _anchor_answer, _held, _row  # noqa: E402
from test_letter_v2 import _site_prompt_without_the_shared_context, db, v2  # noqa: E402,F401

TRUTH = "The second paragraph claims a 40 % budget cut the profile never states."
FORM = "The closing repeats the opening sentence."
_NAMELESS = {"approved": False, "feedback": "", "issues": []}
_APPROVE = {"approved": True, "feedback": "", "issues": []}
_CONDENSE_MARK = "=== CURRENT LETTER (JSON) ==="


def _reject(*issues):
    return {"approved": False, "feedback": "fix it",
            "issues": [{"severity": "blocking", "issue": t} for t in issues]}


async def _run(db, *, post_verdicts, classes=None, post_pages=1):  # noqa: F811
    """Two pages until the post-loop shortening pass has run, ``post_pages`` after it. The
    terminal loop's reviewer approves (the page fact keeps it going to its bound); the
    post-shortening reviewer answers ``post_verdicts`` in order."""
    from applire.prompts.point_class import POINT_CLASS_SYSTEM_PROMPT, POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT
    from applire.prompts.review_anchor import ANCHOR_SYSTEM_PROMPT
    from applire.prompts.review_cover_letter import V2_TERMINAL_REVIEW_SYSTEM_PROMPT as T2
    from applire.services import reviewer
    from applire.services.cover_letter import _render_cover_letter_background

    job, _profile, cl = await lv2._seed(db)
    payload = lv2._draft(lv2._ENGLISH_BODY)
    rec = {"calls": [], "audit": None, "systems": []}
    script = list(post_verdicts)
    state = {"in_terminal": False, "condenses": 0}

    def _post() -> bool:
        return state["condenses"] >= 2

    async def _aparse(prompt, system=None, **kw):
        rec["systems"].append((prompt, system))
        phase = "post" if _post() else "loop"
        if system == T2:
            rec["calls"].append((phase, "review", prompt))
            if phase == "loop":
                return copy.deepcopy(_APPROVE)
            answer = script.pop(0) if script else _APPROVE
            if isinstance(answer, Exception):
                raise answer
            return copy.deepcopy(answer)
        if system == ANCHOR_SYSTEM_PROMPT:
            rec["calls"].append((phase, "anchor", prompt))
            return _anchor_answer(prompt, "found")
        if system in (POINT_CLASS_SYSTEM_PROMPT, POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT):
            rec["calls"].append((phase, "class", prompt))
            return {"classes": [{"index": i, "class": c} for i, c in enumerate(classes or [])]}
        if _CONDENSE_MARK in prompt:
            state["condenses"] += 1
            rec["calls"].append((phase, "condense", prompt))
            return copy.deepcopy(payload)
        if state["in_terminal"]:
            rec["calls"].append((phase, "correct", prompt))
        return copy.deepcopy(payload)

    real = reviewer.review_and_refine

    async def _review(**kw):
        if kw.get("chain_id") != "letter_terminal_review":
            return kw["draft"]
        state["in_terminal"] = True
        try:
            return await real(**kw)
        finally:
            state["in_terminal"] = False

    async def _audit(cl_, db_, **kw):
        rec["audit"] = kw
        rec["letter"] = copy.deepcopy(cl_.letter_data)

    def _pages(_pdf):
        return ("text", post_pages if _post() else 2)

    provider = AsyncMock()
    provider.aparse_json = AsyncMock(side_effect=_aparse)
    with patch("applire.services.cover_letter.AsyncSessionLocal") as sl, (
        patch("applire.services.cover_letter.get_provider", return_value=provider)), (
        patch("applire.services.cover_letter.review_and_refine", side_effect=_review)), (
        patch("applire.services.cover_letter.LLM_REVIEW_MAX_RETRIES", 2)), (
        patch("applire.services.cover_letter_pdf.render_pdf", AsyncMock(return_value=b"%PDF"))), (
        patch("applire.services.ats_audit.extract_text_and_pages", new=MagicMock(side_effect=_pages))):
        with patch("applire.services.cover_letter._update_ats_report_letter", side_effect=_audit):
            sl.return_value.__aenter__.return_value = db
            await _render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id)
    return rec


def _post_calls(rec, kind=None):
    return [p for ph, k, p in rec["calls"] if ph == "post" and (kind is None or k == kind)]


def _reasks(rec) -> int:
    from applire.services.reviewer import UNNAMED_REJECTION_REASK

    return sum(1 for p in _post_calls(rec, "review") if p.endswith(UNNAMED_REJECTION_REASK))


@pytest.mark.asyncio
async def test_a_nameless_rejection_after_the_shortening_is_asked_once_then_one_open_point(db, v2):  # noqa: F811
    from applire.services.terminal_review_outcome import UNNAMED_REJECTION_KEY

    rec = await _run(db, post_verdicts=[_NAMELESS, _NAMELESS])
    assert len(_post_calls(rec, "condense")) == 0  # the shortening itself is counted before "post"
    assert len(_post_calls(rec, "review")) == 2 and _reasks(rec) == 1
    assert _post_calls(rec, "correct") == []  # nothing rewrites the shortened letter
    row = _row(rec)
    assert [n.get("key") for n in row["notes"] if n.get("kind") == "code"].count(UNNAMED_REJECTION_KEY) == 1
    assert _held(row) == 1
    assert rec["letter"]["body"]["paragraphs"] == lv2._ENGLISH_BODY


@pytest.mark.asyncio
async def test_a_reask_that_names_a_truth_point_holds_by_that_point(db, v2):  # noqa: F811
    rec = await _run(db, post_verdicts=[_NAMELESS, _reject(TRUTH)], classes=["truth"])
    assert _reasks(rec) == 1
    row = _row(rec)
    assert [n["text"] for n in row["notes"] if n.get("kind") == "finding"] == [TRUTH]
    assert _held(row) == 1
    assert _post_calls(rec, "correct") == []


@pytest.mark.asyncio
async def test_a_named_truth_finding_after_the_shortening_holds_and_is_not_asked_again(db, v2):  # noqa: F811
    rec = await _run(db, post_verdicts=[_reject(TRUTH)], classes=["truth"])
    assert _reasks(rec) == 0 and len(_post_calls(rec, "review")) == 1
    row = _row(rec)
    assert _held(row) == 1
    assert _post_calls(rec, "correct") == []


@pytest.mark.asyncio
async def test_named_advice_after_the_shortening_is_shown_and_holds_nothing(db, v2):  # noqa: F811
    rec = await _run(db, post_verdicts=[_reject(FORM)], classes=["form"])
    row = _row(rec)
    assert [n.get("tag") for n in row["notes"] if n.get("kind") == "finding"] == ["form"]
    assert _held(row) is None


@pytest.mark.asyncio
async def test_an_approval_after_the_shortening_is_the_clean_row(db, v2):  # noqa: F811
    rec = await _run(db, post_verdicts=[_APPROVE])
    assert _reasks(rec) == 0
    assert _row(rec)["details_key"] == "terminal-review-clean"

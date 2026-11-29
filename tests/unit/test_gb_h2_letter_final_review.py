# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING G-2 (founder, 2026-11-28; GB-16 2026-11-29): the letter's final review ends like
the CV's. When the corrector's last revision at the re-entry bound changed the letter,
ONE review-only call (the existing terminal reviewer, no corrector after it) reads the
letter that ships; the terminal-review row is then "reviewed" with that call's points and
the download is held only by points that hold, never by "the letter changed after its
last review" because nobody looked.

Real render path (``_render_cover_letter_background``) with the REAL ``review_and_refine``
on the terminal chain and a scripted provider; the drafting loop is passed through.
Personas synthetic. No provider calls."""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))
sys.path.insert(0, str(Path(__file__).parent))

import test_letter_v2 as lv2  # noqa: E402
from test_letter_v2 import _site_prompt_without_the_shared_context, db, v2  # noqa: E402,F401

TRUTH = "The second paragraph claims a 40 % budget cut the profile never states."
TRUTH2 = "The third paragraph claims a team of 30 the profile never records."
COVER = "The letter does not use the posting's term SAP S/4HANA."
FORM = "The closing repeats the opening sentence."


def _reject(*issues):
    return {"approved": False, "feedback": "fix it",
            "issues": [{"severity": "blocking", "issue": t} for t in issues]}


_APPROVE = {"approved": True, "feedback": "", "issues": []}
_MINOR = {"approved": False, "feedback": "", "issues": [{"severity": "minor", "issue": FORM}]}


UNANCHORED = "Kubernetes operator certification programme"


def _anchor_answer(prompt: str, mode: str) -> dict:
    """GB-16's anchor call: ``found`` names words the delivered letter contains (the
    opening words of its longest line), ``unanchored`` names words it does not contain."""
    doc = prompt.split("DELIVERED DOCUMENT:\n", 1)[1].split("\n\nISSUES:\n", 1)[0]
    issues = prompt.split("\n\nISSUES:\n", 1)[1].strip().splitlines()
    line = max(doc.splitlines(), key=lambda ln: len(ln.split()))
    found = " ".join(line.split()[:4])

    def _words(n: int) -> str:
        if mode == "found" or (mode == "first-found" and n == 1):
            return found
        return UNANCHORED

    return {"anchors": [{"n": n, "anchor": _words(n), "missing": False} for n in range(1, len(issues) + 1)]}


async def _run(db, *, verdicts, classes=None, corrector_changes=True, hold_round=False, anchors="found"):
    from applire.prompts.point_class import POINT_CLASS_SYSTEM_PROMPT, POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT
    from applire.prompts.review_anchor import ANCHOR_SYSTEM_PROMPT
    from applire.prompts.review_cover_letter import V2_TERMINAL_REVIEW_SYSTEM_PROMPT as T2
    from applire.services import reviewer
    from applire.services.cover_letter import _render_cover_letter_background

    job, _profile, cl = await lv2._seed(db)
    payload = lv2._draft(lv2._ENGLISH_BODY)
    rec = {"calls": [], "audit": None}
    script = list(verdicts)
    state = {"in_terminal": False, "rev": 0}
    real = reviewer.review_and_refine

    async def _aparse(prompt, system=None, **kw):
        if system == T2:
            rec["calls"].append(("review", prompt))
            v = script.pop(0) if script else _APPROVE
            if isinstance(v, Exception):
                raise v
            if isinstance(v, str):
                import json

                raise json.JSONDecodeError("bad", v, 0)
            return copy.deepcopy(v)
        if system == ANCHOR_SYSTEM_PROMPT:
            rec["calls"].append(("anchor", prompt))
            return _anchor_answer(prompt, anchors)
        if system in (POINT_CLASS_SYSTEM_PROMPT, POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT):
            rec["calls"].append(("class", prompt))
            return {"classes": [{"index": i, "class": c} for i, c in enumerate(classes or [])]}
        if state["in_terminal"]:
            rec["calls"].append(("correct", prompt))
            if not corrector_changes:
                return copy.deepcopy(payload)
            state["rev"] += 1
            body = list(lv2._ENGLISH_BODY)
            body[2] = f"{body[2]} I also led revision {state['rev']} of the closing calendar."
            return lv2._draft(body)
        return copy.deepcopy(payload)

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

    provider = AsyncMock()
    provider.aparse_json = AsyncMock(side_effect=_aparse)
    from contextlib import ExitStack

    from applire.services.attribution_round import TruthRoundResult

    stack = ExitStack()
    if hold_round:
        asked = {"n": 0}

        def _stop_and_fix(_cl):
            asked["n"] += 1
            return asked["n"] == 1

        async def _truth_round(draft, **_kw):
            body = list(lv2._ENGLISH_BODY)
            body[1] = f"{body[1]} The hold round corrected this sentence."
            return TruthRoundResult(draft=lv2._draft(body), findings=[], removed=[], applied=True)

        stack.enter_context(patch("applire.services.cover_letter._letter_stop_and_fix", _stop_and_fix))
        stack.enter_context(patch("applire.services.attribution_round.run_truth_round", _truth_round))
    with stack, patch("applire.services.cover_letter.AsyncSessionLocal") as sl, (
        patch("applire.services.cover_letter.get_provider", return_value=provider)), (
        patch("applire.services.cover_letter.review_and_refine", side_effect=_review)), (
        patch("applire.services.cover_letter.LLM_REVIEW_MAX_RETRIES", 2)), (
        patch("applire.services.cover_letter_pdf.render_pdf", AsyncMock(return_value=b"%PDF"))), (
        patch("applire.services.ats_audit.extract_text_and_pages",
              new=MagicMock(side_effect=lv2._pages_fn(1, None, {"systems": []})))), (
        patch("applire.services.cover_letter._update_ats_report_letter", side_effect=_audit)):
        sl.return_value.__aenter__.return_value = db
        await _render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id)
    return rec


def _row(rec) -> dict:
    from applire.services import finding_registry
    from applire.services.terminal_review_outcome import build_terminal_review_check

    outcome = rec["audit"]["terminal_review"]
    check = build_terminal_review_check(outcome, document="cover_letter").model_dump(mode="json", exclude_none=True)
    report = {"checks": [check], "keywords": {}}
    finding_registry.annotate_report(report)
    return report["checks"][0]


def _held(row) -> int | None:
    from applire.services import review_signals

    record = SimpleNamespace(ats_report={"checks": [row]}, truthfulness_report=None, review_state=None,
                             audit_state=None, letter_data={"body": {"paragraphs": ["x"]}})
    check = review_signals.open_points_pending(record)
    return review_signals.open_points_count(check) if check is not None else None


def _kinds(rec):
    return [k for k, _ in rec["calls"]]


# ── the bound: two corrector rounds, then one review-only call ─────────────────────


@pytest.mark.asyncio
async def test_the_last_revision_at_the_bound_is_read_by_one_review_only_call(db, v2):  # noqa: F811
    rec = await _run(db, verdicts=[_reject(TRUTH), _reject(TRUTH), _reject(TRUTH)], classes=["truth"])
    kinds = [k for k in _kinds(rec) if k != "class"]
    # GB-16: the review-only verdict holds a blocking point, so its anchor is checked
    assert kinds == ["review", "correct", "review", "correct", "review", "anchor"]
    # the review-only call read the delivered letter (the second revision), and nothing
    # rewrote it after that verdict
    last_review = [p for k, p in rec["calls"] if k == "review"][-1]
    assert "revision 2 of the closing calendar" in last_review
    assert "revision 2 of the closing calendar" in str(rec["letter"])
    row = _row(rec)
    assert row["details_key"] == "terminal-review-open"
    assert _held(row) == 1


@pytest.mark.asyncio
async def test_the_review_only_round_looks_its_anchors_up_in_the_delivered_letter(db, v2):  # noqa: F811
    """GB-16 seam: the review-only round passes the anchor kwargs, so its verdict's
    anchors are looked up in the composed letter that ships."""
    rec = await _run(db, verdicts=[_reject(TRUTH), _reject(TRUTH), _reject(TRUTH)], classes=["truth"])
    anchor_prompts = [p for k, p in rec["calls"] if k == "anchor"]
    assert len(anchor_prompts) == 1
    assert "revision 2 of the closing calendar" in anchor_prompts[0]
    row = _row(rec)
    finding = next(n for n in row["notes"] if n.get("kind") == "finding")
    assert finding.get("anchor") and finding.get("anchor_found") is not False
    assert _held(row) == 1


@pytest.mark.asyncio
async def test_a_review_only_point_whose_words_are_not_in_the_letter_holds_nothing(db, v2):  # noqa: F811
    """GB-16: the anchor fails, goes back to the reviewer once, fails again: the point is
    shown with ``anchor_found: False`` and holds nothing."""
    rec = await _run(db, verdicts=[_reject(TRUTH), _reject(TRUTH), _reject(TRUTH), _reject(TRUTH)],
                     classes=["truth"], anchors="unanchored")
    kinds = [k for k in _kinds(rec) if k != "class"]
    assert kinds[-4:] == ["review", "anchor", "review", "anchor"]
    row = _row(rec)
    assert row["details_key"] == "terminal-review-open"
    finding = next(n for n in row["notes"] if n.get("kind") == "finding")
    assert finding["anchor_found"] is False
    assert _held(row) is None


@pytest.mark.asyncio
async def test_a_review_only_round_with_one_anchored_point_holds_by_that_point(db, v2):  # noqa: F811
    rec = await _run(db, verdicts=[_reject(TRUTH), _reject(TRUTH), _reject(TRUTH, TRUTH2), _reject(TRUTH, TRUTH2)],
                     classes=["truth", "truth"], anchors="first-found")
    row = _row(rec)
    found = {n["text"]: n.get("anchor_found") for n in row["notes"] if n.get("kind") == "finding"}
    assert found[TRUTH] is not False and found[TRUTH2] is False
    assert _held(row) == 1


@pytest.mark.asyncio
async def test_a_coverage_only_verdict_on_the_delivered_letter_holds_nothing(db, v2):  # noqa: F811
    """The re-probe's letter 37d99987: two coverage-only findings held it as an unverified
    revision. Read by the review-only call, they are advice."""
    rec = await _run(db, verdicts=[_reject(TRUTH), _reject(TRUTH), _reject(COVER, FORM)],
                     classes=["coverage", "form"])
    row = _row(rec)
    assert row["details_key"] == "terminal-review-open"
    assert _held(row) is None
    assert {n.get("tag") for n in row["notes"] if n.get("kind") == "finding"} == {"coverage", "form"}


@pytest.mark.asyncio
async def test_a_clean_verdict_on_the_delivered_letter_releases_it(db, v2):  # noqa: F811
    rec = await _run(db, verdicts=[_reject(TRUTH), _reject(TRUTH), _APPROVE])
    row = _row(rec)
    assert row["details_key"] == "terminal-review-clean"
    assert _held(row) is None


@pytest.mark.asyncio
async def test_a_minor_observation_on_the_delivered_letter_releases_it(db, v2):  # noqa: F811
    """The review-only verdict is the row, also when it is neither a clean approval nor a
    blocking finding: the earlier rounds' verdicts read letters that no longer ship."""
    rec = await _run(db, verdicts=[_reject(TRUTH), _reject(TRUTH), _MINOR], classes=["truth"])
    row = _row(rec)
    assert row["details_key"] == "terminal-review-observations"
    assert _held(row) is None


@pytest.mark.asyncio
async def test_the_review_only_verdict_keeps_a_truth_point_the_earlier_rounds_also_named(db, v2):  # noqa: F811
    rec = await _run(db, verdicts=[_reject(COVER), _reject(COVER), _reject(TRUTH, COVER)],
                     classes=["truth", "coverage"])
    row = _row(rec)
    assert _held(row) == 1
    from applire.services import review_signals

    served = review_signals.open_points_check(SimpleNamespace(
        ats_report={"checks": [row]}, truthfulness_report=None, review_state=None, audit_state=None,
        letter_data={"body": {"paragraphs": ["x"]}}))
    assert [n["text"] for n in served["notes"] if n.get("point")] == [TRUTH]


# ── a review-only call that gives no verdict never releases the letter ──────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["outage", "malformed"])
async def test_a_review_only_call_without_a_verdict_keeps_the_letter_held(db, v2, failure):  # noqa: F811
    from applire.exceptions import LLMProviderUnavailableError

    bad = LLMProviderUnavailableError("down") if failure == "outage" else "{not json"
    rec = await _run(db, verdicts=[_reject(COVER), _reject(COVER), bad], classes=["coverage"])
    row = _row(rec)
    # the earlier rounds' state stands: changed after its last review, held
    assert row["details_key"] == "terminal-review-unverified"
    assert _held(row) is not None


# ── cost: nothing extra when the loop already ended on a verdict ────────────────────


@pytest.mark.asyncio
async def test_no_extra_call_when_the_first_verdict_approves(db, v2):  # noqa: F811
    rec = await _run(db, verdicts=[_APPROVE])
    assert [k for k in _kinds(rec) if k != "class"] == ["review"]
    assert _row(rec)["details_key"] == "terminal-review-clean"


@pytest.mark.asyncio
async def test_no_extra_call_when_the_re_entered_round_approves(db, v2):  # noqa: F811
    rec = await _run(db, verdicts=[_reject(TRUTH), _APPROVE])
    assert [k for k in _kinds(rec) if k != "class"] == ["review", "correct", "review"]
    assert _row(rec)["details_key"] == "terminal-review-clean"


# ── the hold round's re-entry: its verdict on the letter that ships is the row ──────


@pytest.mark.asyncio
async def test_the_re_entry_verdict_on_the_delivered_letter_supersedes_the_first_invocation(db, v2):  # noqa: F811
    """The first invocation ends reviewed with a truth point on the letter it delivered;
    the hold round then changes the letter and the re-entered review reads the change and
    finds only a minor observation. The row is that verdict, not the first one's point
    about a letter that no longer ships."""
    rec = await _run(db, verdicts=[_reject(TRUTH), _reject(TRUTH), _reject(TRUTH), _MINOR],
                     classes=["truth"], hold_round=True)
    reviews = [p for k, p in rec["calls"] if k == "review"]
    assert len(reviews) == 4 and "The hold round corrected this sentence." in reviews[-1]
    row = _row(rec)
    assert row["details_key"] == "terminal-review-observations"
    assert _held(row) is None

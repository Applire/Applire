# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (WP-H) — GARH step 3: a rejection always says why.

* The review loop asks the reviewer ONCE for its reason when a verdict rejects the
  draft and names nothing; the answer to that question is the round's verdict.
* A final verdict that still names nothing is ONE open point (``review.unnamed``) on
  the card, named on both doors until the person decides (ADR-107: served all the same), with a fixed sentence.

No Docker, no real LLM: a scripted provider; the doors through the real report schema."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))
sys.path.insert(0, str(Path(__file__).parent))

from applire.schemas.ats import ATSReport  # noqa: E402
from applire.services import point_rules, review_signals  # noqa: E402
from applire.services.review_issues import ReviewSettle  # noqa: E402
from applire.services.reviewer import UNNAMED_REJECTION_REASK, review_and_refine  # noqa: E402
from applire.services.terminal_review_outcome import (  # noqa: E402
    UNNAMED_REJECTION_KEY,
    UNNAMED_REJECTION_PLAIN,
    TerminalReviewOutcome,
    build_terminal_review_check,
    settle_to_outcome,
)
from test_cv_docx_endpoint import client, db, ready_cv  # noqa: E402,F401
from test_dh1_reviewer_tags import _call  # noqa: E402

_NAMELESS = {"approved": False, "feedback": "", "issues": []}
_NAMED = {"approved": False, "feedback": "fix it",
          "issues": [{"severity": "blocking", "check": "1", "issue": "The summary claims 10 years."}]}
_APPROVE = {"approved": True, "feedback": "", "issues": []}


class _Scripted:
    def __init__(self, verdicts, *, reask_exc=None):
        self.verdicts = list(verdicts)
        self.reviewed: list[str] = []
        self.corrector_calls = 0
        self.reask_exc = reask_exc

    async def aparse_json(self, prompt, system=None, **_kw):
        if system == "rev":
            self.reviewed.append(prompt)
            if self.reask_exc and prompt.endswith(UNNAMED_REJECTION_REASK):
                raise self.reask_exc
            return self.verdicts.pop(0)
        self.corrector_calls += 1
        return {"summary": f"d{self.corrector_calls}"}


async def _run(provider, *, max_retries=1, checks_fn=None):
    seen: list[ReviewSettle] = []
    out = await review_and_refine(
        source="src", draft={"summary": "d0"},
        generator_prompt_fn=lambda d, f, s: f"correct {d['summary']}", generator_system="gen",
        reviewer_prompt_fn=lambda s, d: d["summary"], reviewer_system="rev",
        provider=provider, max_retries=max_retries, on_settle=seen.append, final_review=True,
        checks_fn=checks_fn,
    )
    return out, seen


def _reasks(p) -> int:
    return sum(1 for r in p.reviewed if r.endswith(UNNAMED_REJECTION_REASK))


# ── the loop asks once ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_nameless_rejection_is_asked_once_and_the_answer_is_the_verdict():
    p = _Scripted([_NAMELESS, _NAMED, _APPROVE])
    out, (settle,) = await _run(p)
    assert p.reviewed[0] == "d0" and p.reviewed[1] == f"d0\n\n{UNNAMED_REJECTION_REASK}"
    assert _reasks(p) == 1
    assert p.corrector_calls == 1, "the named reason ran the corrector"
    assert settle.path == "approved" and out == {"summary": "d1"}


@pytest.mark.asyncio
async def test_a_reask_that_approves_ends_the_round_clean():
    p = _Scripted([_NAMELESS, _APPROVE])
    _out, (settle,) = await _run(p)
    assert _reasks(p) == 1 and p.corrector_calls == 0 and settle.path == "approved"


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [_APPROVE, _NAMED])
async def test_an_approval_or_a_named_rejection_is_never_asked_again(verdict):
    p = _Scripted([verdict, _APPROVE, _APPROVE])
    await _run(p)
    assert _reasks(p) == 0


@pytest.mark.asyncio
async def test_a_rejection_a_blocking_check_explains_is_not_asked_again():
    from applire.services.reviewer import CheckFinding

    def checks(draft):
        return [CheckFinding(check="cv.role_budget", text="Over budget.", blocking=True)] if draft["summary"] == "d0" else []

    p = _Scripted([_NAMELESS, _APPROVE])
    await _run(p, checks_fn=checks)
    assert _reasks(p) == 0


@pytest.mark.asyncio
async def test_a_failed_reask_keeps_the_nameless_verdict_and_it_is_one_open_point():
    p = _Scripted([_NAMELESS], reask_exc=RuntimeError("down"))
    out, (settle,) = await _run(p, max_retries=0)
    assert _reasks(p) == 1 and out == {"summary": "d0"}
    outcome = settle_to_outcome(settle, chain_id="cv_terminal_review", reviewed_draft=out)
    assert outcome.status == "fail"
    check = build_terminal_review_check(outcome)
    assert (check.details_key, check.details_params) == ("terminal-review-open", {"count": 1})


@pytest.mark.asyncio
async def test_a_reask_that_still_names_nothing_is_asked_only_once_per_round():
    p = _Scripted([_NAMELESS, _NAMELESS, _NAMELESS, _NAMELESS])
    _out, (settle,) = await _run(p, max_retries=1)
    # round 1: verdict + re-ask; the nameless rejection runs the corrector; the final
    # round: verdict + re-ask; then the loop ends.
    assert len(p.reviewed) == 4 and _reasks(p) == 2
    assert settle.blocking_issues == () and settle.path in ("exhausted", "cycle_detected")


# ── the final nameless rejection is one point ───────────────────────────────


def _o(path, *, rounds=2):
    return TerminalReviewOutcome(chain_id="cv_terminal_review", path=path, approved=False,
                                 blocking_issues=(), minor_issues=(), rounds=rounds)


def _stored(outcome) -> dict:
    check = build_terminal_review_check(outcome).model_dump(mode="json", exclude_none=True)
    ats = {"version": 1, "document": "cv", "passed": 0, "failed": 1, "not_applicable": 0,
           "checks": [check], "keywords": {"present": [], "missing": [], "present_unsupported": []}}
    return json.loads(json.dumps(ATSReport.model_validate(ats).model_dump(mode="json")))


@pytest.mark.parametrize("path", ["cycle_detected", "generator_call_failed", "review_malformed"])
def test_a_final_nameless_rejection_is_one_point_with_its_fixed_line(path):
    check = build_terminal_review_check(_o(path))
    assert check.status == "fail"
    assert (check.details_key, check.details_params) == ("terminal-review-open", {"count": 1})
    (note,) = [n for n in check.notes if n.key == UNNAMED_REJECTION_KEY]
    assert note.kind == "code" and note.plain == UNNAMED_REJECTION_PLAIN
    assert check.open_points_hash
    stored = _stored(_o(path))
    rec = SimpleNamespace(ats_report=stored, review_state=None, truthfulness_report=None,
                          origin="pipeline", audit_state=None)
    served = review_signals.open_points_check(rec)
    assert served is not None and served["details_params"]["count"] == 1
    (line,) = [n for n in served["notes"] if n.get("key") == UNNAMED_REJECTION_KEY]
    assert line["point"] is True and point_rules.plain_sentence(line) == UNNAMED_REJECTION_PLAIN


def test_no_verdict_at_all_stays_incomplete_not_a_nameless_rejection():
    check = build_terminal_review_check(_o("review_malformed", rounds=0))
    assert check.details_key == "terminal-review-incomplete"
    assert all(n.key != UNNAMED_REJECTION_KEY for n in check.notes)


def test_the_card_line_is_in_both_catalogs():
    root = Path(__file__).resolve().parents[2] / "frontend" / "messages"
    key = UNNAMED_REJECTION_KEY.replace(".", "-")
    for lang in ("de", "en"):
        cat = json.loads((root / f"{lang}.json").read_text(encoding="utf-8"))
        assert cat["ats"]["terminalReview"]["code"][key].strip(), lang


@pytest.mark.asyncio
async def test_a_nameless_rejection_is_a_point_on_every_door_until_the_person_decides(client, db, ready_cv):  # noqa: F811
    ready_cv.ats_report = _stored(_o("cycle_detected"))
    await db.commit()
    r = await client.get(f"/api/cv/{ready_cv.id}/docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"  # ADR-107: served; the person is told
    await db.refresh(ready_cv)
    assert review_signals.open_points_count(review_signals.open_points_pending(ready_cv)) == 1

    status = json.loads((await _call(db, "get_cv_status", {"cv_id": str(ready_cv.id)}))[0].text)
    op = status["open_points"]
    assert op["count"] == 1 and op["decided"] is False
    report = json.loads((await _call(db, "get_cv_ats_report", {"cv_id": str(ready_cv.id)}))[0].text)
    assert UNNAMED_REJECTION_PLAIN in json.dumps(report, ensure_ascii=False)

    await _call(db, "decide_open_points", {"cv_id": str(ready_cv.id), "keep": True, "basis": op["basis"]})
    r = await client.get(f"/api/cv/{ready_cv.id}/docx")
    assert r.status_code == 200


def test_a_declared_truth_fact_is_the_reason_and_no_nameless_line_is_added():
    text = "[letter.names] Nordwind AG is not a recorded name."
    o = TerminalReviewOutcome(chain_id="letter_terminal_review", path="cycle_detected", approved=False,
                              blocking_issues=(text,), minor_issues=(), rounds=2,
                              check_issues=((text, "letter.names"),))
    keys = [n.key for n in build_terminal_review_check(o).notes]
    assert keys == ["letter.names"]


def test_a_declared_advice_fact_is_the_reason_too():
    """The same rule as the loop's re-ask: a check fact in the round explains it."""
    text = "[letter.page_length] The letter renders on 2 pages; the norm is 1."
    o = TerminalReviewOutcome(chain_id="letter_terminal_review", path="cycle_detected", approved=False,
                              blocking_issues=(text,), minor_issues=(), rounds=2,
                              check_issues=((text, "letter.page_length"),))
    assert UNNAMED_REJECTION_KEY not in [n.key for n in build_terminal_review_check(o).notes]


@pytest.mark.asyncio
async def test_a_rejection_that_gives_its_reason_as_feedback_is_not_asked_again():
    p = _Scripted([{"approved": False, "issues": [], "feedback": "Paragraph 2 invents a figure."}, _APPROVE])
    await _run(p)
    assert _reasks(p) == 0 and p.corrector_calls == 1

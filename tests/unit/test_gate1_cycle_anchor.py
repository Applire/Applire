# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gate run 1 (2026-12-01), CVs A4 and A17: a final-review point about words the CV does
not contain held the download.

The trace (stored review, LLM log): in the second terminal invocation the reviewer's
FIRST verdict raised a blocking point on text the document it read does not say (A4: a
skills entry the skills list does not hold; A17: two bullets "joined" that stand
separate). The corrector, given nothing to fix, returned the same draft; the loop saw a
cycle and settled on that draft with the verdict's point open. GB-16's anchor step ran
only on a verdict at the LAST attempt (``attempt >= max_retries``), so a loop that ended
on a cycle never asked which words the point is about: ``anchor_found`` was empty on both
stored points, and both held.

The rule (GB-16, unchanged): the verdict the person decides about names its words; a
point whose words are nowhere in the document goes back to the reviewer once and, still
not found, is shown without holding. A cycle that settles on the very draft the last
verdict read makes that verdict the one the person decides about.

Real ``review_and_refine``; a scripted provider; the shapes of A4 and A17 with the
synthetic personas' wording."""
from __future__ import annotations

import asyncio

from applire.prompts.review_anchor import ANCHOR_SYSTEM_PROMPT
from applire.services.review_issues import ReviewSettle
from applire.services.reviewer import review_and_refine

SKILLS = "Skills: Adult intensive care, Ventilation, CRRT, SBAR, Cerner, ECMO, Preceptorship"
PROJECT = "Project: Nursing qualification recognition application. Filed the application; adaptation course."
BULLETS = (
    "Supported demand planning for dry assortments and analysed forecast deviations weekly in Excel.\n"
    "Recalculated safety stocks for 60 A-items for the bachelor's thesis; a twelve-month simulation "
    "showed 18% lower stock at the same 98% service level."
)
A4_DOC = f"{SKILLS}\n{PROJECT}"
#: A4's point: a skills entry the delivered skills list does not hold.
A4 = ("The skills list claims German qualification recognition as a skill. The profile describes "
      "an application, a deficit notice, and enrollment in an adaptation course.",
      "German qualification recognition", False)
#: A17's point: the two bullets are separate in the document it read.
A17 = ("Check 5: the forecast-deviation analysis is said to be prepared with the simulation result, "
       "implying the 18% reduction resulted from that weekly work.",
       "forecast-deviation analysis was prepared with the simulation result", False)
#: a point whose words ARE in the document
ECMO = ("The skills list claims ECMO as a skill; the profile records care for ECMO patients only.",
        "ECMO", False)


class _Provider:
    """The reviewer answers ``verdicts`` in order; the anchor call answers each issue's
    scripted anchor; the corrector returns ``corrections`` in order (default: the draft it
    was given, unchanged: the A4/A17 corrector, which had nothing to fix)."""

    def __init__(self, verdicts, *, corrections=None):
        self.verdicts = list(verdicts)
        self.corrections = list(corrections or [])
        self.anchor_of = {t: (a, m) for v in self.verdicts if not isinstance(v, dict) for t, a, m in v}
        self.reviewed: list[str] = []
        self.anchor_calls: list[str] = []
        self.corrector_calls = 0

    async def aparse_json(self, prompt, system=None, **_kw):
        if system == ANCHOR_SYSTEM_PROMPT:
            self.anchor_calls.append(prompt)
            issues = [ln.split(". ", 1)[1] for ln in prompt.split("ISSUES:\n", 1)[1].splitlines()]
            return {"anchors": [{"n": n, "anchor": self.anchor_of[t][0], "missing": self.anchor_of[t][1]}
                                for n, t in enumerate(issues, start=1)]}
        if system == "rev":
            self.reviewed.append(prompt)
            v = self.verdicts.pop(0)
            if isinstance(v, dict):
                return v
            return {"approved": False, "feedback": "fix",
                    "issues": [{"severity": "blocking", "issue": t} for t, _, _ in v]}
        self.corrector_calls += 1
        if self.corrections:
            return {"doc": self.corrections.pop(0)}
        return {"doc": prompt.split("DRAFT:", 1)[1] if "DRAFT:" in prompt else ""}


def _loop(p, doc, *, max_retries=2, final_review=True, anchored=True) -> ReviewSettle:
    seen: list[ReviewSettle] = []
    asyncio.run(review_and_refine(
        source="src", draft={"doc": doc},
        generator_prompt_fn=lambda d, f, s: f"DRAFT:{d['doc']}", generator_system="gen",
        reviewer_prompt_fn=lambda s, d: d["doc"], reviewer_system="rev",
        provider=p, max_retries=max_retries, on_settle=seen.append, final_review=final_review,
        anchor_text=(lambda d: d["doc"]) if anchored else None,
    ))
    return seen[-1]


def _reasks(p) -> int:
    return sum("CODE CHECK OF YOUR ISSUES" in r for r in p.reviewed)


# ── the fix: a cycle on the reviewed draft gets the anchor step ─────────────────────────

def test_a4_a_point_on_a_skills_entry_the_cv_lacks_is_released_after_a_cycle():
    p = _Provider([[A4], [A4]])
    settle = _loop(p, A4_DOC)
    assert settle.path == "cycle_detected" and p.corrector_calls == 1
    assert len(p.anchor_calls) == 2 and _reasks(p) == 1      # sent back once
    assert settle.anchor_facts == ((A4[0], A4[1], False),)    # shown, not holding


def test_a17_a_point_on_a_joint_the_cv_does_not_make_is_released_after_a_cycle():
    p = _Provider([[A17], [A17]])
    settle = _loop(p, BULLETS)
    assert settle.path == "cycle_detected"
    assert settle.anchor_facts == ((A17[0], A17[1], False),)


def test_the_reviewer_withdrawing_the_point_on_the_reask_is_the_verdict():
    p = _Provider([[A4], {"approved": True, "feedback": "", "issues": []}])
    settle = _loop(p, A4_DOC)
    assert _reasks(p) == 1 and settle.blocking_issues == () and settle.approved


def test_a_cycle_in_the_first_non_final_invocation_is_anchored_too():
    p = _Provider([[A4], [A4]])
    settle = _loop(p, A4_DOC, final_review=False)
    assert settle.path == "cycle_detected"
    assert settle.anchor_facts == ((A4[0], A4[1], False),)


# ── the complement ─────────────────────────────────────────────────────────────────────

def test_a_point_whose_words_are_in_the_cv_keeps_holding_after_a_cycle():
    p = _Provider([[ECMO]])
    settle = _loop(p, A4_DOC)
    assert settle.path == "cycle_detected" and _reasks(p) == 0 and len(p.anchor_calls) == 1
    assert settle.blocking_issues == (ECMO[0],)
    assert settle.anchor_facts == ((ECMO[0], ECMO[1], True),)


def test_a_truth_point_the_corrector_did_not_fix_keeps_holding_at_the_last_verdict():
    # the corrector changes other words twice; the point's words stay; the last verdict
    # (the final review) anchors it, as before
    p = _Provider([[ECMO], [ECMO], [ECMO]],
                  corrections=[A4_DOC + " Revised once.", A4_DOC + " Revised twice."])
    settle = _loop(p, A4_DOC)
    assert settle.path == "exhausted" and len(p.anchor_calls) == 1
    assert settle.anchor_facts == ((ECMO[0], ECMO[1], True),)


def test_a_cycle_back_to_an_earlier_draft_than_the_last_reviewed_one_is_not_anchored_here():
    # the delivered draft is not the one the last verdict read: the caller re-reviews it
    # (CV: the next re-entry or the review-only round), so no anchor call on a stale verdict
    p = _Provider([[ECMO], [A4]], corrections=[A4_DOC + " Revised.", A4_DOC])
    settle = _loop(p, A4_DOC)
    assert settle.path == "cycle_detected" and p.anchor_calls == []
    assert settle.anchor_facts == ()


def test_without_an_anchor_text_a_cycle_settles_as_before():
    p = _Provider([[A4]])
    settle = _loop(p, A4_DOC, anchored=False)
    assert settle.path == "cycle_detected" and p.anchor_calls == [] and settle.anchor_facts == ()
    assert settle.blocking_issues == (A4[0],)


def test_an_approved_draft_never_reaches_the_anchor_step():
    p = _Provider([{"approved": True, "feedback": "", "issues": []}])
    settle = _loop(p, A4_DOC)
    assert settle.path == "approved" and p.anchor_calls == []


def test_the_released_point_is_shown_on_the_card_and_holds_nothing():
    from applire.services import point_rules
    from applire.services.terminal_review_outcome import _check_notes, settle_to_outcome

    p = _Provider([[A4, ECMO], [A4, ECMO]])
    settle = _loop(p, A4_DOC)
    notes = {n["text"]: n for n in _check_notes(settle_to_outcome(settle, chain_id="cv_terminal_review"))
             if n["kind"] == "finding"}
    assert notes[A4[0]]["anchor_found"] is False and point_rules.is_advice(notes[A4[0]])
    assert point_rules.is_point(notes[ECMO[0]])  # its words are there: it holds

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Founder ruling GB-26 (ADR-048 amended 2026-11-30): a missing posting term is a hint to
the writer and an optional note — never a rejection, a demand, a waiver or a hold.

Fixtures are synthetic (no persona text)."""
from __future__ import annotations

import asyncio
import dataclasses

from applire.prompts import review_cover_letter as letter_prompts
from applire.prompts import review_cv_tailoring as cv_prompts
from applire.prompts.review_anchor import ANCHOR_SYSTEM_PROMPT
from applire.services import keyword_ledger as kl
from applire.services import point_rules
from applire.services.point_class import _open_findings
from applire.services.review_anchor import backed_terms
from applire.services.review_issues import ReviewSettle
from applire.services.reviewer import review_and_refine
from applire.services.terminal_review_outcome import (
    TerminalNote,
    TerminalReviewOutcome,
    _check_notes,
    settle_to_outcome,
    with_missing_terms_note,
)


def _row(concept, forms=(), *, claimable=True, status="direct", **extra):
    return {"concept": concept, "surface_forms": [concept, *forms], "claimable": claimable,
            "status": status, "evidence": f"{concept} in role one", **extra}


LEDGER = [
    _row("Schichtbetrieb", ["Mehrschichtbetrieb"]),
    _row("Lean Management", ["Lean"]),
    _row("SAP PP", ["SAP"]),
    _row("Six Sigma Black Belt", claimable=False, status="gap"),
]
CV = {
    "summary": "Produktionsleiter mit Lean-Erfahrung.",
    "work_history": [{"id": "w1", "company": "Muster GmbH", "title": "Leiter",
                      "bullets": ["Führte den Lean Management Rollout in zwei Werken."]}],
    "skills": ["Lean Management"],
}


# --- 1. no reviewer, no loop demands, rejects or waives a missing term -----------------

def test_the_coverage_demand_block_no_longer_exists():
    for name in ("coverage_reviewer_prompt_fn", "render_verified_coverage_block",
                 "rank_gate_missing_claimable", "rank_coverage_demand", "cv_coverage_budget",
                 "letter_coverage_budget", "LETTER_COVERAGE_BY_EVIDENCE"):
        assert not hasattr(kl, name), name


def test_the_reviewers_ledger_block_says_a_missing_term_is_never_an_issue():
    block = kl.render_ledger_reviewer_block(LEDGER)
    assert "VERIFIED COVERAGE CHECK" not in block
    assert "A term on this list that the draft does not show is NEVER an issue" in block
    assert "do not raise, demand or waive it" in block


def test_every_cv_reviewer_door_states_the_rule_and_carries_no_coverage_demand():
    for name in ("REVIEW_SYSTEM_PROMPT", "TERMINAL_REVIEW_SYSTEM_PROMPT",
                 "V2_REVIEW_SYSTEM_PROMPT", "V2_TERMINAL_REVIEW_SYSTEM_PROMPT"):
        p = getattr(cv_prompts, name, None)
        if p is None:
            continue
        assert "COVERAGE IS NOT A FINDING" in p, name
        flat = " ".join(p.split())
        assert ("a CLAIMABLE keyword the CV does not show is never an issue — do not raise it, "
                "demand it or waive it, as blocking or as minor.") in flat, name
        assert "VERIFIED COVERAGE" not in p, name
        assert "set approved=false and name it in your issues so the writer surfaces it" not in p
        assert "incomplete against what the ledger required" not in p


def test_every_letter_reviewer_door_states_the_rule_and_carries_no_coverage_demand():
    doors = [v for k, v in vars(letter_prompts).items()
             if k.isupper() and k.endswith("SYSTEM_PROMPT") and isinstance(v, str) and "DETERMINISTIC BLOCK" in v]
    assert doors
    for p in doors:
        assert "VERIFIED COVERAGE CHECK" not in p
        assert "COVERAGE IS NOT A FINDING" in p
        flat = " ".join(p.split())
        assert ("a CLAIMABLE ledger term the letter does not use is never an issue — do not raise "
                "it, demand it or waive it, as blocking or as minor.") in flat
        assert "GROUNDING WAIVER" not in p


# --- 2. the note: what is still missing, once, on the delivered document ---------------

def test_the_note_names_the_backed_terms_the_document_does_not_show_in_ledger_order():
    assert kl.backed_terms_not_shown(CV, LEDGER) == ["Schichtbetrieb", "SAP PP"]
    # a gap is never listed: it is not backed
    assert "Six Sigma Black Belt" not in kl.backed_terms_not_shown(CV, LEDGER)
    assert kl.backed_terms_not_shown(CV, LEDGER, limit=1) == ["Schichtbetrieb"]
    assert kl.backed_terms_not_shown(None, LEDGER) == [] and kl.backed_terms_not_shown(CV, None) == []


def _outcome(**kw):
    base = dict(chain_id="cv_terminal_review", path="approved", approved=True,
                blocking_issues=(), minor_issues=(), rounds=1)
    base.update(kw)
    return TerminalReviewOutcome(**base)


def test_the_note_is_one_note_line_that_holds_nothing():
    out = with_missing_terms_note(_outcome(), key="cv.missing_terms", document=CV, keyword_ledger=LEDGER)
    notes = [n for n in out.notes if n.key == "cv.missing_terms"]
    assert len(notes) == 1 and notes[0].kind == "note"
    assert notes[0].subjects == ("Schichtbetrieb", "SAP PP")
    card = _check_notes(out)
    line = next(x for x in card if x.get("key") == "cv.missing_terms")
    assert not point_rules.is_point(line)
    # status untouched: a clean review stays clean
    assert out.status == "pass"


def test_the_note_is_measured_again_on_a_re_entry_and_vanishes_when_nothing_is_missing():
    once = with_missing_terms_note(_outcome(), key="cv.missing_terms", document=CV, keyword_ledger=LEDGER)
    full = dict(CV, summary=CV["summary"] + " Schichtbetrieb und SAP PP.")
    again = with_missing_terms_note(once, key="cv.missing_terms", document=full, keyword_ledger=LEDGER)
    assert not [n for n in again.notes if n.key == "cv.missing_terms"]
    assert with_missing_terms_note(None, key="cv.missing_terms", document=CV, keyword_ledger=LEDGER) is None


def test_the_agent_sentence_names_the_terms_and_says_optional():
    # RULING SG-8 (founder, 2026-11-30): the EN card sentence, word for word
    for key, doc in (("cv.missing_terms", "the CV"), ("letter.missing_terms", "the letter")):
        assert point_rules.NOTE_SENTENCES[key] == (
            "Optional: these job-posting terms are backed by your profile, and "
            f"{doc} does not use them word for word: {{terms}}."
        )


# --- 3. a term-absent finding never holds -------------------------------------------

def test_a_backed_term_is_a_claimable_row_that_is_not_scope_or_positioning():
    is_backed = backed_terms(LEDGER)
    assert is_backed("Mehrschichtbetrieb") and is_backed("„SAP PP“") and is_backed("lean management")
    assert not is_backed("Six Sigma Black Belt")  # a gap
    assert not is_backed("Kanban") and not is_backed("")
    adjacent = _row("Kubernetes", status="partial", adjacent_evidence="Docker Swarm")
    assert kl.is_positioning_only(adjacent)
    assert not backed_terms([adjacent])("Kubernetes")  # the candidate does NOT hold it


def _verdict(*texts):
    return {"approved": False, "feedback": "fix",
            "issues": [{"severity": "blocking", "issue": t} for t in texts]}


class _Scripted:
    """reviewer → one verdict; anchor call → (anchor, missing) per issue text."""

    def __init__(self, verdict_texts, anchors):
        self.verdict_texts, self.anchors = verdict_texts, anchors
        self.reviewed: list[str] = []
        self.anchor_calls = 0

    async def aparse_json(self, prompt, system=None, **_kw):
        if system == ANCHOR_SYSTEM_PROMPT:
            self.anchor_calls += 1
            issues = [ln.split(". ", 1)[1] for ln in prompt.split("ISSUES:\n", 1)[1].splitlines()]
            return {"anchors": [{"n": n, "anchor": self.anchors[t][0], "missing": self.anchors[t][1]}
                                for n, t in enumerate(issues, start=1)]}
        self.reviewed.append(prompt)
        return _verdict(*self.verdict_texts)


DOC = "Führte den Lean Management Rollout und den Mehrschichtbetrieb in zwei Werken."
ABSENT_PRESENT = "The CV does not show Mehrschichtbetrieb, which the posting requires."
ABSENT_GONE = "The CV does not name SAP PP although the profile backs it."
GAP_ABSENT = "The CV does not show Lean Six Sigma."
TRUTH = "The bullet claims two plants the profile does not record."


def _final(provider, ledger=LEDGER):
    seen: list[ReviewSettle] = []
    asyncio.run(review_and_refine(
        source="src", draft={"summary": DOC},
        generator_prompt_fn=lambda d, f, s: "correct", generator_system="gen",
        reviewer_prompt_fn=lambda s, d: d["summary"], reviewer_system="rev",
        provider=provider, max_retries=0, on_settle=seen.append,
        final_review=True, anchor_ledger=ledger, anchor_text=lambda d: d["summary"],
    ))
    return seen[-1]


def test_a_finding_anchored_missing_on_a_backed_term_is_coverage_present_or_not():
    p = _Scripted([ABSENT_PRESENT, ABSENT_GONE, TRUTH], {
        ABSENT_PRESENT: ("Mehrschichtbetrieb", True),  # in the document: today MISSING_PRESENT holds
        ABSENT_GONE: ("SAP PP", True),
        TRUTH: ("in zwei Werken", False),
    })
    settle = _final(p)
    assert p.anchor_calls == 1 and not any("CODE CHECK OF YOUR ISSUES" in r for r in p.reviewed)
    assert set(settle.coverage_points) == {ABSENT_PRESENT, ABSENT_GONE}
    card = {n["text"]: n for n in _check_notes(settle_to_outcome(settle, chain_id="cv_terminal_review"))
            if n["kind"] == "finding"}
    assert card[ABSENT_PRESENT]["tag"] == "coverage" and not point_rules.is_point(card[ABSENT_PRESENT])
    assert card[ABSENT_GONE]["tag"] == "coverage" and not point_rules.is_point(card[ABSENT_GONE])
    assert point_rules.is_point(card[TRUTH])


def test_a_missing_term_with_no_claimable_row_keeps_the_fail_closed_hold():
    p = _Scripted([GAP_ABSENT], {GAP_ABSENT: ("Six Sigma Black Belt", True)})
    settle = _final(p)
    assert settle.coverage_points == ()
    card = [n for n in _check_notes(settle_to_outcome(settle, chain_id="c")) if n["kind"] == "finding"]
    assert point_rules.is_point(card[0])


def test_a_coverage_point_is_not_sent_to_the_class_call():
    settle = ReviewSettle(path="review_only", approved=False, blocking_issues=(ABSENT_GONE, TRUTH),
                          minor_issues=(), rounds=1, settled={}, coverage_points=(ABSENT_GONE,))
    texts, _ = _open_findings(settle_to_outcome(settle, chain_id="c"))
    assert texts == [TRUTH]


def test_the_coverage_points_survive_the_outcome_fold():
    a = settle_to_outcome(ReviewSettle(path="review_only", approved=False, blocking_issues=(ABSENT_GONE,),
                                       minor_issues=(), rounds=1, settled={},
                                       coverage_points=(ABSENT_GONE,)), chain_id="c")
    b = settle_to_outcome(ReviewSettle(path="approved", approved=True, blocking_issues=(),
                                       minor_issues=(), rounds=1, settled={}), chain_id="c")
    assert a.after(b).coverage_points == (ABSENT_GONE,)
    assert b.after(a).coverage_points == (ABSENT_GONE,)


def test_a_finding_restating_the_missing_terms_note_is_coverage():
    note = TerminalNote(kind="note", key="letter.missing_terms", subjects=("SAP PP",), text="x")
    f = "Der Brief nennt SAP PP nicht."
    settle = ReviewSettle(path="review_only", approved=False, blocking_issues=(f,), minor_issues=(),
                          rounds=1, settled={}, anchor_facts=((f, "SAP PP", True),))
    out = dataclasses.replace(settle_to_outcome(settle, chain_id="letter_terminal_review"), notes=(note,))
    line = next(n for n in _check_notes(out) if n["kind"] == "finding")
    assert line["tag"] == "coverage" and not point_rules.is_point(line)


def test_the_point_class_prompt_reads_a_term_absent_finding_as_coverage():
    from applire.prompts.point_class import POINT_CLASS_SYSTEM_PROMPT

    assert "only says that a job-posting term or requirement the profile records is absent" in POINT_CLASS_SYSTEM_PROMPT


def test_both_missing_terms_note_keys_are_registered_as_notes():
    """ADR-099 registry (MD-SG1): the key is passed as a variable through
    ``with_missing_terms_note``, so the AST census of literal ``TerminalNote`` keys
    cannot see it — pinned here by name."""
    from applire.services import finding_registry as fr
    from applire.services.point_rules import MISSING_TERMS_NOTE_KEYS

    for key in MISSING_TERMS_NOTE_KEYS:
        hit = fr.resolve(fr.note_kinds({"kind": "note", "key": key}))
        assert hit is not None and hit[0] == f"terminal:note:{key}", (key, hit)


def test_the_claim_balance_checks_agree_with_the_coverage_rule():
    """The under-claim half of claim balance (CV check 9, letter check 7) asks for
    evidence, never a posting term: it agrees with CV check 6(a) / letter check 5."""
    def flat(s):
        return " ".join(s.split())

    cv_all = [v for k, v in vars(cv_prompts).items() if k.endswith("SYSTEM_PROMPT") and isinstance(v, str)]
    letter_all = [v for k, v in vars(letter_prompts).items() if k.endswith("SYSTEM_PROMPT") and isinstance(v, str)]
    cv_balance = [p for p in cv_all if "CLAIM BALANCE" in p]
    letter_balance = [p for p in letter_all if "CLAIM BALANCE" in p]
    assert cv_balance and letter_balance
    for prompt in cv_balance:
        assert "A posting term or keyword the CV does not use is not this finding" in flat(prompt)
    for prompt in letter_balance:
        assert "A posting term the letter does not use is not this finding" in flat(prompt)


def test_no_writer_or_corrector_prompt_points_at_a_waiver_or_a_coverage_issue():
    from applire.prompts import cover_letter as letter_writer

    for prompt in (letter_prompts.COVER_LETTER_REFINEMENT_PROMPT, letter_writer.SYSTEM_PROMPT):
        low = " ".join(prompt.lower().split())
        assert "grounding waiver" not in low
        assert "absent-claimable coverage issue" not in low


def test_no_prompt_text_still_says_a_review_asks_for_coverage():
    """GB-26: no review asks for a missing term any more, so no rule may say "also when
    a review asks for coverage of it" (listed-only rule, CV and letter correctors)."""
    import applire.prompts.cv_tailoring as cv_writer

    texts = [v for m in (cv_writer, cv_prompts, letter_prompts) for v in vars(m).values() if isinstance(v, str)]
    assert texts
    for t in texts:
        assert "asks for coverage" not in " ".join(t.split())

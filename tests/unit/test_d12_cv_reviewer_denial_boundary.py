# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Founder ruling D1-2 = A (783:L12, Hazelnut build 2) — the candidate's interview answer
is evidence on both documents.

The CV writer's STATED LIMITS block and the letter call a capability named INSIDE a denial
statement as something the candidate DOES have a strength; v1's CV reviewer said denial
text "NEVER grounds anything". The v2 reviewer doors (prose + terminal) keep the half that
protects the candidate — a denial never affirms what it denies — and drop the contradiction.
v1 is byte-identical (R-3 / R-10).
"""

from applire.prompts import review_cv_tailoring as r


def test_v1_doors_keep_the_v1_boundary():
    for prompt in (r.REVIEW_SYSTEM_PROMPT, r.TERMINAL_REVIEW_SYSTEM_PROMPT):
        assert r._V1_DENIAL_BOUNDARY in prompt
        assert r._V2_DENIAL_BOUNDARY not in prompt


def test_both_v2_doors_carry_the_aligned_boundary_and_never_the_old_one():
    for prompt in (r.V2_REVIEW_SYSTEM_PROMPT, r.V2_TERMINAL_REVIEW_SYSTEM_PROMPT):
        assert prompt.count(r._V2_DENIAL_BOUNDARY) == 1
        assert "NEVER grounds anything" not in prompt


def test_the_v2_boundary_still_forbids_affirming_the_denied_concept():
    text = r._V2_DENIAL_BOUNDARY
    assert "never grounds the concept it\ndenies" in text
    assert "never affirmed by its own denial" in text
    # and the DO NOT CLAIM half of the same paragraph is untouched
    assert "a DO NOT CLAIM concept in the skills list is a fabrication" in r.V2_REVIEW_SYSTEM_PROMPT


def _without_bundle_ca(text: str) -> str:
    """ADR-104 bundle C-A: v2's check 5 also carries the registry's foreign-cause and
    invented-limit paragraphs (v1 keeps its copies, cl. 2) — the third named difference."""
    from applire.rules.registry import REGISTRY

    rules = {x.id: x for x in REGISTRY}
    for rid, loc in (("cv.figure_subject", "cv_tailoring:reviewer|cv_terminal_review:reviewer#s.cause"),
                     ("cv.limits", "cv_tailoring:reviewer|cv_terminal_review:reviewer#s.invented"),
                     # bundle C-B: the skills-list and listed-only paragraphs
                     ("cv.skills_list", "cv_tailoring:reviewer|cv_terminal_review:reviewer#s.skills"),
                     ("ledger.listed_only", "cv_tailoring:reviewer|cv_terminal_review:reviewer#s.cv")):
        part = rules[rid].reviewer.by_location[loc]
        assert text.count(part) == 1, rid
        text = text.replace(part, "")
    # bundle C-B (MD-RR28): check 5's framing remedy takes GB-31's bar
    remedy = rules["cv.figure_subject"].reviewer.by_location[
        "cv_tailoring:reviewer|cv_terminal_review:reviewer#s.remedy"]
    assert text.count(remedy) == 1
    return text.replace(remedy, "the relationship the profile states, a figure joined only to the work its own "
                                "statement\n   names.")


def test_v2_differs_from_v1_only_in_the_boundary():
    # Sorbet WP-Q7 (ruling Q7-1): v2 also widens check 5's title clause — the
    # second named difference; bundle C-A's two check-5 paragraphs are the third.
    assert r._CHECKS.replace(r._V1_DENIAL_BOUNDARY, r._V2_DENIAL_BOUNDARY).replace(
        r._V1_TITLE_CLAUSE, r._V2_TITLE_CLAUSE
    ) == _without_bundle_ca(r._V2_CHECKS)
    assert _without_bundle_ca(r.V2_REVIEW_SYSTEM_PROMPT).replace(r._V2_DENIAL_BOUNDARY, r._V1_DENIAL_BOUNDARY).replace(
        r._V2_TITLE_CLAUSE, r._V1_TITLE_CLAUSE
    ).count(r._CHECKS) == 1

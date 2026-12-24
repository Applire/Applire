# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""TF-12 (founder, 2026-12-23) — two content errors of a delivered CV.

1. The summary gave one company's figures to another: "Founder of <A>. Track record
   includes 1,200 installations", with the installations at company B.
2. A bullet ended in a remark about the profile ("the profile records a figure without
   defining what it measures"): the corrector copied the reviewer's finding.

These tests pin that the measured rules reach the calls; what the models do with them
was measured on two models (the numbers are in the pull request), never by a mock.
"""
from applire.prompts import cv_tailoring as ct


def test_the_summary_figure_rule_stands_in_rule_5_of_the_v2_writer():
    prompt = ct.V2_SYSTEM_PROMPT
    assert prompt.count(ct.V2_SUMMARY_FIGURE_RULE) == 1
    at = prompt.index(ct.V2_SUMMARY_FIGURE_RULE)
    assert prompt.index("5. SUMMARY.") < at < prompt.index("6. CLAIM STRENGTH.")


def test_the_rule_names_the_employer_and_leaves_career_totals_alone():
    rule = ct.V2_SUMMARY_FIGURE_RULE
    assert "names that employer in the same sentence" in rule
    assert "taken from one employer's entry" in rule  # years of experience have no entry


def test_the_v2_corrector_is_told_the_document_never_talks_about_the_profile():
    assert ct.V2_TAILORING_REFINEMENT_PROMPT.count(ct.V2_NO_PROFILE_REMARK_RULE) == 1
    assert '"recorded"' in ct.V2_NO_PROFILE_REMARK_RULE
    assert '"not specified"' in ct.V2_NO_PROFILE_REMARK_RULE


def test_the_segmented_summary_writer_carries_the_same_rule():
    from applire.prompts.cv_segmented import SUMMARY_SECTION_SYSTEM_PROMPT, segmented_system_prompt
    from applire.rules import default_rule_set

    assert SUMMARY_SECTION_SYSTEM_PROMPT.count(ct.V2_SUMMARY_FIGURE_RULE) == 1
    assert ct.V2_SUMMARY_FIGURE_RULE in segmented_system_prompt("summary", default_rule_set("cv"))

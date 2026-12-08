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

"""ADR-104 cl. 7, bundle C-A — CV claims: figure and cause (GB-31), agency (#289), stated
limits (ADR-075), and the CV side of figure.equality and fix.keeps_claim.

The CV writer's achievement sentence takes GB-31's bar; both CV reviewers gain the
foreign-cause and invented-limit paragraphs; both CV correctors (drafting and terminal) are
assembled from the registry and gain the fix, figure and agency wordings; the writer's
STATED LIMITS block reads its rule text from ``cv.limits`` byte for byte. The CV wording of
the judge follows the CV constant (v4+C1), not the letter one."""

from __future__ import annotations

import hashlib

from applire.prompts import statement_check as sc
from applire.prompts.cv_tailoring import V2_TAILORING_REFINEMENT_PROMPT, v2_refinement_prompt, v2_system_prompt
from applire.prompts.review_cv_tailoring import V2_REVIEW_SYSTEM_PROMPT, V2_TERMINAL_REVIEW_SYSTEM_PROMPT
from applire.rules.registry import REGISTRY

RULES = {r.id: r for r in REGISTRY}
CAUSE_CUES = ('"thereby"', '"through"', '"dadurch"', "reducing X by 30 %")


def test_the_writer_states_gb31s_bar_not_the_stricter_join_ban():
    w = v2_system_prompt()
    assert "may stand in the same bullet as other work of that same role or project" in w
    assert 'joined into its bullet by ";" or "and"' not in w
    assert all(c in w for c in CAUSE_CUES)


def test_both_reviewers_carry_the_cause_and_limit_paragraphs_inside_check_5():
    for system in (V2_REVIEW_SYSTEM_PROMPT, V2_TERMINAL_REVIEW_SYSTEM_PROMPT):
        assert system.count("A FIGURE WITH A FOREIGN CAUSE (GB-31)") == 1
        assert system.count("AN INVENTED LIMIT IS AN UNGROUNDED CLAIM (ADR-075)") == 1
        remedy = system.index("the opposite defect and is equally damaging.\n")
        cause = system.index("A FIGURE WITH A FOREIGN CAUSE")
        limit = system.index("AN INVENTED LIMIT IS")
        ledger = system.index("6. KEYWORD LEDGER (ADR-048)")
        assert remedy < cause < limit < ledger
        assert all(c in system[cause:limit] for c in CAUSE_CUES)


def test_both_correctors_are_assembled_with_the_three_wordings_before_the_output_bullet():
    drafting = v2_refinement_prompt(None, "cv_tailoring:corrector")
    terminal = v2_refinement_prompt(None, "cv_terminal_review:corrector")
    assert drafting == terminal == V2_TAILORING_REFINEMENT_PROMPT
    out = drafting.index("- Output ONLY the corrected prose JSON")
    marks = [drafting.index(m) for m in ("- A FINDING IS MET BY FIXING THE CLAIM (ADR-021, #565)",
                                         "- A FIGURE KEEPS ITS SUBJECT AND ITS CAUSE (#375, GB-31)",
                                         "- AGENCY, NOT PROXIMITY (#289): a finding")]
    assert marks == sorted(marks) and marks[-1] < out
    assert "Never drop the figure" in drafting


def test_the_cv_judge_wording_follows_the_cv_constant():
    nofig = RULES["cv.figure_subject"].judge.by_location["statement_check:cv#s.no_figure"]
    assert sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV.count(nofig) == 1
    assert nofig not in sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER  # the letter's line differs (O-8)


def test_the_stated_limits_block_reads_the_entry_byte_for_byte():
    from applire.services.cross_document import render_stated_limits_block

    got = hashlib.sha256(render_stated_limits_block(["x", "y"]).encode("utf-8")).hexdigest()
    assert got == "424dde54fd831fb85ab83630dccaa428284e6083cb693f609f251fe8b4a93c5a"  # fe0f1d83's text
    block = RULES["cv.limits"].author.by_location["block:stated_limits"]
    assert render_stated_limits_block(["x"]).startswith(block + "\n")


def test_the_three_cv_entries_left_legacy_and_keep_their_predicates_in_code():
    for rid in ("cv.figure_subject", "cv.agency", "cv.limits"):
        assert RULES[rid].legacy is False
    assert RULES["cv.figure_subject"].rewriter is not None and RULES["cv.agency"].rewriter is not None
    assert RULES["cv.limits"].rewriter is None  # C-A gives the CV limits no corrector wording


def test_bundle_cb_the_framing_remedy_and_the_join_sentence_hold_gb31s_bar():
    # MD-RR28: fs_c failed on ';' joins; the remedy no longer asks for a figure "joined only to the
    # work its own statement names", and the cause paragraph says such a join is not a finding.
    for system in (V2_REVIEW_SYSTEM_PROMPT, V2_TERMINAL_REVIEW_SYSTEM_PROMPT):
        assert "a figure joined only to the work its own statement" not in system
        assert "a figure kept with work of its own role or\n   project and never given a cause" in system
        assert "join of a role's work\n   and that role's recorded result is not a finding" in system

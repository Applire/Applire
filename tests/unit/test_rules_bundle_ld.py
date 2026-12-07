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

"""ADR-104 cl. 7, bundle L-D — figures and fixes (families 3 and 14, figure equality).

figure.cause and figure.whole_career enter the registry with a reviewer wording (SG-24); the
judge wordings are fragments of the LETTER judge constant, byte for byte; the writer's cause
rule takes GB-31's bar; the corrector states the reviewer's "fix the claim" bar."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.prompts.statement_check import (  # noqa: E402
    STATEMENT_CHECK_SYSTEM_PROMPT_CV,
    STATEMENT_CHECK_SYSTEM_PROMPT_LETTER,
)
from applire.rules.registry import REGISTRY, RULES_LEFT_OUT  # noqa: E402


def _rule(rule_id):
    return next(r for r in REGISTRY if r.id == rule_id)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _letter_prompts():
    from applire.prompts import review_cover_letter as rcl
    from applire.prompts.cover_letter import build_system_prompt

    return {
        "writer": build_system_prompt("de", pipeline="v2"),
        "reviewer": rcl.V2_REVIEW_SYSTEM_PROMPT,
        "terminal": rcl.V2_TERMINAL_REVIEW_SYSTEM_PROMPT,
        "corrector": rcl.V2_COVER_LETTER_REFINEMENT_PROMPT,
        "corrector_final": rcl.v2_corrector_system_prompt(site="letter_terminal_review:corrector"),
    }


def test_the_figure_entries_are_in_the_registry_and_no_longer_left_out():
    assert {"figure.cause", "figure.whole_career"} <= {r.id for r in REGISTRY}
    assert not any(k.startswith(("L3 ", "L4 ")) for k in RULES_LEFT_OUT)


def test_the_judge_wordings_are_fragments_of_the_letter_constant_byte_for_byte():
    # MD-RR31: the two wordings name both judge sites, as their text stands in both
    # pinned constants (test_d_every_judge_wording_names_every_pinned_constant_it_stands_in).
    for rule_id in ("figure.cause", "figure.whole_career"):
        judge = _rule(rule_id).wording("judge")
        assert list(judge.by_location) == ["statement_check:letter|statement_check:cv"], rule_id
        for text in judge.by_location.values():
            assert text in STATEMENT_CHECK_SYSTEM_PROMPT_LETTER, rule_id


def test_the_letter_no_figure_line_differs_from_the_cvs_and_the_entries_do_not_quote_either():
    letter = "a statement that gives that work a figure as its result is not backed."
    assert letter in STATEMENT_CHECK_SYSTEM_PROMPT_LETTER and letter not in STATEMENT_CHECK_SYSTEM_PROMPT_CV
    for rule_id in ("figure.cause", "figure.whole_career"):
        for text in _rule(rule_id).wording("judge").by_location.values():
            assert "Work the person said has no figure" not in text


def test_both_letter_reviewers_state_the_cause_and_the_whole_career_bars_once():
    p = _letter_prompts()
    for name in ("reviewer", "terminal"):
        flat = _flat(p[name])
        assert flat.count("A FIGURE WITH A FOREIGN CAUSE (GB-31)") == 1, name
        assert flat.count("- A FIGURE KEEPS WHAT IT COUNTS (784:134): a figure the source") == 1, name
        assert "never to drop the figure" in flat, name


def test_the_writer_states_gb31s_bar_not_the_stricter_line_rule():
    flat = _flat(_letter_prompts()["writer"])
    assert "A FIGURE KEEPS ITS OWN ACHIEVEMENT (#856, GB-31)" in flat
    assert "may stand in the same sentence as other work of that same role or project" in flat
    assert "never put it into a sentence about another line's work" not in flat
    assert "reducing X by 30" not in flat


def test_the_corrector_keeps_what_it_counts_and_states_the_fix_bar_before_it():
    p = _letter_prompts()
    for name in ("corrector", "corrector_final"):
        text = p[name]
        fix = text.index("- A FINDING IS MET BY FIXING THE CLAIM (ADR-021, #565)")
        counts = text.index("- A FIGURE KEEPS WHAT IT COUNTS (784:134): when you merge")
        assert fix < counts, name
        assert text.count("A FIGURE KEEPS WHAT IT COUNTS (784:134)") == 1, name


def test_figure_equality_and_fix_keeps_claim_serve_both_documents():
    for rule_id in ("figure.equality", "fix.keeps_claim"):
        assert _rule(rule_id).documents == frozenset({"letter", "cv"}), rule_id


def test_the_writer_the_reviewers_and_the_judge_name_the_same_cause_cues():
    rule = _rule("figure.cause")
    for audience in ("author", "reviewer", "judge"):
        text = "\n".join(rule.wording(audience).by_location.values())
        for cue in ('"thereby"', '"through"', '"which led to"', '"dadurch"'):
            assert cue in text, (audience, cue)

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

"""ADR-104 bundle C-B (CV lists): the SG-24 rows enter with reviewer wordings, the cv_language
sites are wired, the CV redundancy entry is new. Moves are byte-identical; the new wordings are
the writer's skill-backing sentence and the reviewers' skills-list and listed-only paragraphs."""

from applire.prompts import cv_tailoring as ct
from applire.prompts import review_cv_language as rl
from applire.prompts.review_cv_tailoring import V2_REVIEW_SYSTEM_PROMPT, V2_TERMINAL_REVIEW_SYSTEM_PROMPT
from applire.rules.legacy import assemble
from applire.rules.registry import REGISTRY, RULES_LEFT_OUT
from applire.services.keyword_ledger import LISTED_ONLY_MARKER

RULES = {r.id: r for r in REGISTRY}


def test_the_sg24_rows_entered_and_only_two_rows_stay_out():
    assert set(RULES_LEFT_OUT) == {"L19 closing.paragraph", "V6 cv.titles"}
    for rid in ("cv.skills_list", "cv.role_budget", "cv.redundancy", "cv.language"):
        r = RULES[rid]
        assert r.author is not None and r.reviewer is not None, rid
    assert RULES["ledger.listed_only"].documents == frozenset({"letter", "cv"})


def test_the_skills_cap_line_comes_from_the_registry_with_its_number():
    block = ct.build_v2_fields_block({"work_experience": []}, skills_cap=17)
    assert "SKILLS LIST CAP: at most 17 entries, the most relevant to this job first." in block


def test_the_writer_states_the_judges_skill_backing_bar():
    writer = assemble("cv:writer", ct._V2_WRITER_BASE, kind="cv")
    assert ("A skill or tool may be backed by the profile's work descriptions or a role's technologies, "
            "not only by its skills list.") in writer
    judge = RULES["cv.skills_list"].judge
    assert "A skill or tool may be backed by the work descriptions" in "\n".join(judge.by_location.values())


def test_both_cv_reviewers_state_the_skills_list_and_listed_only_bars_once():
    for system in (V2_REVIEW_SYSTEM_PROMPT, V2_TERMINAL_REVIEW_SYSTEM_PROMPT):
        assert system.count("SKILLS LIST CAP AND BULLET SKILLS (writer rule 7)") == 1
        assert system.count("   LISTED-ONLY TERMS (ruling V-1).") == 1
        assert system.count("BUDGET RULE (v2): ROLE BULLET BUDGETS") == 1
        assert system.index("(b) FORBIDDEN CLAIM") < system.index("LISTED-ONLY TERMS") < system.index("7. PINNED FACT")


def test_the_cv_language_prompts_are_assembled_and_byte_identical_to_their_bases():
    assert rl.cv_language_review_system_prompt() == rl._CV_LANGUAGE_REVIEW_BASE
    assert rl.cv_language_refinement_prompt() == rl._CV_LANGUAGE_REFINEMENT_BASE
    assert rl.CV_LANGUAGE_REVIEW_SYSTEM_PROMPT == rl._CV_LANGUAGE_REVIEW_BASE


def test_the_redundant_pair_remedy_reads_the_registry():
    from applire.services.bullet_redundancy_signal import _issue_text

    text = _issue_text("w0.b1", "A", "w0.b2", "B")
    assert text.startswith('two delivered bullets state the same achievement — [w0.b1] "A" and [w0.b2] "B". ')
    assert text.endswith("never invent a difference to justify keeping them.")


def test_the_cv_reviewer_ledger_view_carries_the_listed_only_marker():
    from applire.rules import default_rule_set
    from applire.services.keyword_ledger import render_ledger_reviewer_block

    ledger = [{"concept": "SQL", "surface_forms": ["SQL"], "claimable": True, "listed_only": True,
               "evidence": "skills"}]
    assert LISTED_ONLY_MARKER in render_ledger_reviewer_block(ledger, default_rule_set("cv"))

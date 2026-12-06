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

"""ADR-104 cl. 7, bundle L-B — the ledger (families 4, 9, 10).

The letter states one bar per entry in every audience that reads it; a code block's rule
sentences come from the entry; the CV reads what it read before (C-B measures the CV)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.rules import block_text, default_rule_set  # noqa: E402
from applire.rules.registry import REGISTRY  # noqa: E402
from applire.services.keyword_ledger import LISTED_ONLY_MARKER  # noqa: E402


def _rule(rule_id):
    return next(r for r in REGISTRY if r.id == rule_id)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _all(rule_id: str, audience: str) -> str:
    w = _rule(rule_id).wording(audience)
    assert w is not None, (rule_id, audience)
    return _flat("\n".join(w.by_location.values()))


def _letter_prompts():
    from applire.prompts import review_cover_letter as rcl
    from applire.prompts.cover_letter import build_system_prompt

    return {
        "writer": build_system_prompt("de", pipeline="v2"),
        "condense": build_system_prompt("de", pipeline="v2", site="letter_condense:writer"),
        "reviewer": rcl.V2_REVIEW_SYSTEM_PROMPT,
        "terminal": rcl.V2_TERMINAL_REVIEW_SYSTEM_PROMPT,
        "corrector": rcl.V2_COVER_LETTER_REFINEMENT_PROMPT,
        "corrector_final": rcl.v2_corrector_system_prompt(site="letter_terminal_review:corrector"),
    }


def _v1_prompts():
    from applire.prompts import review_cover_letter as rcl
    from applire.prompts.cover_letter import SYSTEM_PROMPT

    return [SYSTEM_PROMPT, rcl.REVIEW_SYSTEM_PROMPT, rcl.TERMINAL_REVIEW_SYSTEM_PROMPT,
            rcl.COVER_LETTER_REFINEMENT_PROMPT]


_ENTRIES = [
    {"concept": "Kafka", "surface_forms": ["Kafka"]},
    {"concept": "PostgreSQL", "surface_forms": ["PostgreSQL"]},
]

_LEDGER = [
    {"concept": "Python", "claimable": True, "status": "direct", "surface_forms": ["Python"],
     "evidence": "Built Python services", "narrative_backed": True},
    {"concept": "SQL", "claimable": True, "status": "direct", "surface_forms": ["SQL"],
     "evidence": "SQL", "listed_only": True},
    {"concept": "PSD2", "claimable": False, "status": "unknown"},
]


# ── family 4: the missing posting term and the keep list (C-L4) ───────────────

def test_f4_the_letter_correctors_keep_list_is_the_condenses_soft_list():
    from applire.services.keyword_ledger import render_coverage_retention_block

    block = render_coverage_retention_block(_ENTRIES, default_rule_set("letter"))
    assert "MUST still contain" not in block
    assert block.endswith(block_text("ledger.missing_term", "block:coverage_retention#letter", kind="letter"))
    flat = _flat(block)
    assert "inside a sentence that carries its evidence" in flat
    assert "drop the term" in flat and "no term may be kept by writing something untrue" in flat
    # middle form (MD-RR20): a kept sentence keeps its term; a cut sentence's term moves
    # only into a kept sentence that carries its evidence.
    assert "a sentence you keep or rewrite carries its grounded term over" in flat
    assert "move each grounded term it carried into a sentence you keep" in flat


def test_f4_the_cv_keeps_its_keep_list_until_c_b():
    from applire.services.keyword_ledger import render_coverage_retention_block

    block = render_coverage_retention_block(_ENTRIES, default_rule_set("cv"))
    assert "Your corrected draft MUST still contain every one of them." in block
    assert block.endswith(block_text("ledger.missing_term", "block:coverage_retention", kind="cv"))


def test_f4_the_condense_reads_its_placement_rule_from_the_entry():
    from applire.prompts.cover_letter import render_condense_retained_terms

    block = render_condense_retained_terms(["MES", "OEE"])
    assert block == ("JOB-POSTING TERMS ALREADY IN THIS LETTER (code scan): MES, OEE.\n"
                     + block_text("ledger.missing_term", "block:retained_terms", kind="letter"))


def test_f4_every_letter_audience_states_one_bar():
    author, reviewer = _all("ledger.missing_term", "author"), _all("ledger.missing_term", "reviewer")
    rewriter = _flat(_rule("ledger.missing_term").wording("rewriter").at("block:coverage_retention#letter"))
    assert "ONLY where the listed profile evidence supports it" in author
    assert "inside a sentence that carries its evidence" in author
    assert "inside a sentence that carries its evidence" in rewriter
    assert "optional note" in reviewer and "optional note" in rewriter
    assert re.search(r"never\s+an issue", reviewer)


# ── family 9: listed-only terms (V-1, SG-24) ──────────────────────────────────

def test_f9_every_audience_states_name_never_narrate():
    for audience in ("author", "reviewer", "rewriter"):
        text = _all("ledger.listed_only", audience)
        assert "list of tools or methods" in text, audience
        assert re.search(r"responsibility, (an )?ownership or (an )?outcome", text), audience
        assert "[listed only — no role bullet or story states it]" in text, audience
    assert LISTED_ONLY_MARKER in _all("ledger.listed_only", "reviewer")


def test_f9_the_letter_prompts_carry_the_rule_once_and_v1_does_not():
    p = _letter_prompts()
    for name in ("writer", "condense"):
        assert p[name].count("LISTED-ONLY TERMS: a KEYWORD LEDGER row marked") == 1, name
    for name in ("reviewer", "terminal"):
        assert p[name].count("LISTED-ONLY TERMS (ruling V-1). A CLAIMABLE") == 1, name
    for name in ("corrector", "corrector_final"):
        assert p[name].count("- LISTED-ONLY TERMS (ruling V-1): a KEYWORD LEDGER row marked") == 1, name
    assert all("LISTED-ONLY" not in v1 for v1 in _v1_prompts())


def test_f9_the_corrector_role_text_holds_no_private_copy():
    from applire.prompts import review_cover_letter as rcl

    assert "LISTED-ONLY" not in rcl._V2_CORRECTOR_ROLE_RULES
    assert rcl._V2_CORRECTOR_ROLE_RULES.startswith("- A FIGURE KEEPS WHAT IT COUNTS (784:134)")


def test_f9_the_letter_reviewers_ledger_rows_carry_the_marker_and_the_cvs_do_not():
    from applire.services.keyword_ledger import render_ledger_reviewer_block

    letter = render_ledger_reviewer_block(_LEDGER, default_rule_set("letter"))
    cv = render_ledger_reviewer_block(_LEDGER, default_rule_set("cv"))
    assert f"  - SQL [forms: SQL] {LISTED_ONLY_MARKER}" in letter
    assert "  - Python [forms: Python]\n" in letter + "\n"  # an unmarked row stays unmarked
    assert LISTED_ONLY_MARKER not in cv
    assert "  - SQL [forms: SQL]\n" in cv + "\n"


# ── family 10: DO NOT CLAIM ───────────────────────────────────────────────────

def test_f10_the_corrector_states_the_bar_and_v1_does_not():
    p = _letter_prompts()
    for name in ("corrector", "corrector_final"):
        assert p[name].count("- DO NOT CLAIM (ADR-048 §8):") == 1, name
        flat = _flat(p[name])
        assert flat.index("- DO NOT CLAIM (ADR-048 §8):") < flat.index("- A FIGURE KEEPS WHAT IT COUNTS")
    assert all("DO NOT CLAIM (ADR-048 §8)" not in v1 for v1 in _v1_prompts())


def test_f10_every_audience_names_has_done_knows_and_the_allowed_forms():
    author, reviewer, rewriter = (_all("ledger.do_not_claim", a) for a in ("author", "reviewer", "rewriter"))
    for text in (author, reviewer, rewriter):
        assert re.search(r"has, has done,? or knows", text)
    assert "ASPIRATION" in reviewer and "aspiration" in rewriter
    assert "job_description" in rewriter and "gap_positioning" in rewriter
    assert "EMPLOYER" in author and "EMPLOYER" in reviewer


def test_f10_the_presence_blocks_rule_sentences_come_from_the_entry():
    from applire.services.keyword_ledger import render_forbidden_presence_block

    rule = block_text("ledger.do_not_claim", "block:dnc_presence", kind="letter")
    for present in ([], ["PSD2"]):
        block = render_forbidden_presence_block(present, default_rule_set("letter"))
        assert block.endswith("\n\n" + rule)
    assert "never as a POSSESSION" in rule and "QUOTE" in rule


# ── what L-B leaves alone ─────────────────────────────────────────────────────

def test_no_l_b_entry_has_a_judge_wording():
    for rule_id in ("ledger.missing_term", "ledger.listed_only", "ledger.do_not_claim"):
        assert _rule(rule_id).wording("judge") is None, rule_id


def test_the_cv_listed_only_rule_waits_for_c_b():
    from applire.rules.registry import RULES_LEFT_OUT

    assert "V7 cv.listed_only" in RULES_LEFT_OUT
    assert _rule("ledger.listed_only").documents == frozenset({"letter"})

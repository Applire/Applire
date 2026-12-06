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

"""ADR-104 cl. 7, bundle L-C — gaps and limits (families 5, 7, 12).

The stated-limits entry, the invented-limit code finding and the G-1 sentence rule read their
rule sentences from the entries; the gap ladder states one bar to every audience that reads it."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.rules import block_text  # noqa: E402
from applire.services import cover_letter as cl  # noqa: E402
from applire.services.cross_document import KeyGap, gap_ladder_rule, render_gap_ladder_block  # noqa: E402
from applire.services.limit_grounding import UngroundedLimit  # noqa: E402


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _gap(label, *, scope=False, statement=None):
    return KeyGap(label=label, concepts=(label,), statement=statement, weight=1.0, mentions=1,
                  first_position=0, scope=scope)


def _block(name: str) -> str:
    return block_text("gap.ladder", f"block:{name}", kind="letter")


def test_the_stated_limits_entry_reads_both_entries():
    text = cl._stated_limits_not_owed()
    assert text == (block_text("limits.stated", "block:not_owed", kind="letter") + " "
                    + block_text("withheld.detail", "block:not_owed", kind="letter"))
    assert text.startswith("CONSTRAINT ONLY — owed nothing.")
    assert text.endswith("never write the withholding into the letter (RULING DEL-1).")
    assert cl._constraining_stated_limits_entry(["Nein."])["instruction"] == text


def test_the_invented_limit_finding_reads_the_entry():
    issue = UngroundedLimit(concept="Python", sentence="I have no Python experience.", paragraph_index=1).issue_text()
    assert block_text("limits.stated", "block:invented_limit_finding", kind="letter") in issue
    assert issue.startswith("Invented limit: the letter states that the candidate lacks 'Python'")
    assert issue.endswith('Sentence: "I have no Python experience."')


def test_the_gap_sentence_rule_states_the_three_bars_from_the_entry():
    rule = gap_ladder_rule("en", [_gap("Power BI")])
    for name in ("gap_sentence", "clause_free"):
        assert _block(name) and _block(name) in rule
    flat = _flat(rule).lower()
    assert "stated as the recorded fact" in flat
    assert "never rests on the transfer" in flat
    assert "never stands as a sentence of its own" in flat
    # MD6-2 keeps the transfer before the clause: the rule never forbids both in one sentence
    assert "never both" not in flat
    assert "a transfer goes before the clause" in flat
    # the einarbeiten carve-out and D-29 are unchanged
    assert "the einarbeiten clause (ruling g-1, md6-2)" in flat
    assert "one home per fact" in flat


def test_the_own_frame_bar_renders_only_with_a_scope_step():
    plain = gap_ladder_rule("de", [_gap("Power BI")])
    scope = gap_ladder_rule("de", [_gap("150 Mitarbeitende", scope=True, statement="150 habe ich nicht geführt.")])
    assert _block("scope_own_frame") not in plain
    assert _block("scope_own_frame") in scope
    assert "RULING Q2-2 = C" in scope


def test_every_door_of_the_letter_reads_the_same_gap_rule():
    named = [_gap("Power BI")]
    writer = render_gap_ladder_block(named, named, "en")
    entry = cl.build_gap_positioning_entry(named, named, "en")["instruction"]
    for text in (writer, entry):
        assert _block("gap_sentence") in text and _block("clause_free") in text


def test_the_corrector_keeps_the_same_bar():
    from applire.rules.registry import REGISTRY

    rule = next(r for r in REGISTRY if r.id == "gap.ladder")
    text = _flat(" ".join(rule.wording("rewriter").by_location.values()))
    assert "stated as the recorded fact" in text
    assert "never resting on the transfer" in text

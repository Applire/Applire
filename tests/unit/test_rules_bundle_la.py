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

"""ADR-104 cl. 7, bundle L-A — where a fact may come from (families 6, 8, 11, 13).

One bar per entry, stated by every audience that reads it; a code finding's rule
sentence comes from the entry; the judge is untouched."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.rules import block_text  # noqa: E402
from applire.rules.registry import REGISTRY  # noqa: E402


def _rule(rule_id):
    return next(r for r in REGISTRY if r.id == rule_id)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _at(rule_id: str, audience: str, location: str | None = None) -> str:
    w = _rule(rule_id).wording(audience)
    assert w is not None, (rule_id, audience)
    items = w.by_location
    if location is None:
        (text,) = [t for k, t in items.items() if not k.startswith("block:") and "#" not in k]
        return _flat(text)
    return _flat(items[location])


def _prompts():
    from applire.prompts import review_cover_letter as rcl

    return rcl


# ── family 6: titles and names (R-2, #321, W2-3) ─────────────────────────────

def test_f6_every_audience_states_the_cross_language_title_rule():
    author = _at("titles.names", "author")
    reviewer = _at("titles.names", "reviewer", "block:role_titles")
    rewriter = _at("titles.names", "rewriter")
    for where, text in (("author", author), ("reviewer", reviewer), ("rewriter", rewriter)):
        assert re.search(r"ONE recorded title", text), where
        assert "at the same level" in text, where
        assert re.search(r"responsibility, (an )?achievement, (a )?certification or (a )?ledger term", text), where


def test_f6_the_reviewer_no_longer_forbids_the_translation_the_author_must_make():
    both = _at("titles.names", "reviewer", "block:role_titles#both")
    assert "never ask for one to be translated" not in both
    assert "ask for a translation only where the rule above makes one" in both
    assert "never ask for a title this list does not carry" in both


def test_f6_the_corrector_reads_the_title_rule_on_every_mount():
    rcl = _prompts()
    text = _rule("titles.names").wording("rewriter").by_location
    corrector = next(v for k, v in text.items() if not k.startswith("block:"))
    assert rcl.V2_COVER_LETTER_REFINEMENT_PROMPT.count(corrector) == 1
    assert corrector not in rcl.COVER_LETTER_REFINEMENT_PROMPT  # v1 keeps its copy


def test_f6_the_name_finding_takes_its_rule_sentence_from_the_entry():
    from applire.services.letter_v2 import NameMembership

    m = NameMembership(kind="company", span="Schwarzwald", stored="Schwarzwald Präzision GmbH", aliases=())
    rule = block_text("titles.names", "block:name_finding", kind="letter")
    assert rule and m.text().endswith(rule)
    assert m.text().startswith('"Schwarzwald" is not a name the candidate recorded for Schwarzwald Präzision GmbH')


# ── family 8: availability only from input (784:L31) ─────────────────────────

def test_f8_every_audience_says_only_as_given():
    for audience in ("author", "reviewer", "rewriter"):
        assert re.search(r"(then )?only as given", _at("availability.input", audience)), audience
    assert '"flexible" and "immediate"' in _at("availability.input", "reviewer")


def test_f8_the_code_finding_takes_its_rule_sentence_from_the_entry():
    from applire.services.cover_letter import _letter_v2_findings

    letter = {"body": {"paragraphs": ["Dear Sir or Madam,",
                                      "My notice period is three months, so I could start on 1 April."]}}
    found = [f for f in _letter_v2_findings(letter, profile_json={}, keyword_ledger=[], denied_concepts=[],
                                            availability_given=False) if f.family == "availability"]
    assert len(found) == 1
    rule = block_text("availability.input", "block:availability_finding", kind="letter")
    assert rule and found[0].text.endswith(rule)
    assert "notice period is three months" in found[0].text
    given = [f for f in _letter_v2_findings(letter, profile_json={}, keyword_ledger=[], denied_concepts=[],
                                            availability_given=True) if f.family == "availability"]
    assert given == []  # the predicate is unchanged: a given availability is no finding



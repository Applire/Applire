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

"""ADR-104 family P (MD-SG28): the point-class rule (ADR-040 §4, DH-1b, ADR-102).

Step 1 moves the class call's definitions — truth | coverage | form, the two tie-breaks,
and the with-profile sentence (MD-SG19) — into the registry entry ``point.class``, byte for
byte. The class call is its own audience (``classifier``): it is not the judge (cl. 8) and
it writes nothing. No other prompt states these classes in the same words, so the entry
has one audience; the neighbouring definitions (the reviewers' severity sentences, ADR-099's
advice, ``point_rules``' key lists) differ and are listed in the step-0a report, not
collapsed here.
"""
from __future__ import annotations

import hashlib

import pytest

pytest.importorskip("applire.rules")

from applire.rules import AUDIENCES  # noqa: E402
from applire.rules.registry import REGISTRY  # noqa: E402
from applire.rules.render import default_render  # noqa: E402
from applire.rules.sites import site_audience  # noqa: E402

SITE = "terminal_point_class:classifier"

#: The class call's two system prompts on 938689ea, before the move (also in the golden
#: ``builders`` scenario).
SHA_PLAIN = "9682c27bdc8af94bcdfb5a6fdd16451093410c57c6d01a9a59e95c461d95c414"
SHA_PROFILE = "748f0d00e909c1e5dd3d369222934902433ddd6de98b79afe81a6237d8eb5567"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _entry():
    return next(r for r in REGISTRY if r.id == "point.class")


def test_both_class_prompts_are_byte_identical_to_the_pre_move_prompts():
    from applire.prompts import point_class as pc

    assert _sha(pc.POINT_CLASS_SYSTEM_PROMPT) == SHA_PLAIN
    assert _sha(pc.POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT) == SHA_PROFILE
    assert pc.point_class_system_prompt(with_profile=False) == pc.POINT_CLASS_SYSTEM_PROMPT
    assert pc.point_class_system_prompt(with_profile=True) == pc.POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT


def test_the_class_definitions_come_from_the_entry():
    from applire.prompts import point_class as pc

    parts = default_render("letter", SITE).parts
    assert set(parts) == {"point.class", "point.class#s.profile"}
    assert pc.POINT_CLASS_SYSTEM_PROMPT.count(parts["point.class"]) == 1
    truth_line = parts["point.class"].split("\n", 1)[0]
    assert truth_line.startswith("- truth: ")
    assert pc.POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT == pc.POINT_CLASS_SYSTEM_PROMPT.replace(
        truth_line, truth_line + parts["point.class#s.profile"], 1)
    # the CV's default set reads the same entry (one class call for both documents)
    assert default_render("cv", SITE).parts == parts


def test_the_class_call_is_its_own_audience_and_the_entry_speaks_only_to_it():
    assert "classifier" in AUDIENCES
    assert site_audience(SITE) == "classifier"
    e = _entry()
    assert e.documents == frozenset({"letter", "cv"}) and e.blocks == "never" and not e.legacy
    for audience in ("author", "reviewer", "rewriter", "judge"):
        assert e.wording(audience) is None, audience
    assert set(e.wording("classifier").locations) == {SITE, SITE + "#s.profile"}
    assert [r.id for r in REGISTRY if r.wording("classifier") is not None] == ["point.class"]


def test_the_entry_keeps_every_class_and_both_tie_breaks():
    text = _entry().wording("classifier").at(SITE)
    lines = text.split("\n")
    assert [ln.split(":", 1)[0] for ln in lines[:3]] == ["- truth", "- coverage", "- form"]
    assert text.endswith("A finding that is about both truth and something else is truth. "
                         "When you are unsure, answer truth.")
    # MD-SG28: the shipped wording stays until a measured family changes it
    assert lines[0].endswith("attributed to the wrong role, or the same claim said twice.")


def test_the_owner_names_the_records_that_decide_the_class():
    assert all(x in _entry().owner for x in ("ADR-040 §4", "DH-1", "ADR-102", "MD-SG28"))

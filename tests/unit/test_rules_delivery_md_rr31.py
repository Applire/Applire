# Copyright (C) 2026 Tobias Rosenbaum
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

"""ADR-104, delivery tier (MD-RR31): the segmented CV writer and the CV's pinned facts read
the registry.

The adversarial pass found the segmented writer (``prompts/cv_segmented``, the single call's
fallback and the small-output-cap path) restating cv.figure_subject, cv.agency, cv.language,
cv.role_budget and cv.skills_list by hand, and the CV's PINNED FACTS blocks (``pin_reach``)
with no entry at all. Both moved byte-identical; the golden scenarios ``cv_segmented_en``
and ``blocks`` (captured from fc6ca8b7's code before the move) prove the bytes. These tests
prove the wiring: a changed registry wording reaches the call.
"""

from __future__ import annotations

import dataclasses
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from applire.prompts import cv_segmented as cs
from applire.rules.compile import compile_rules, default_rule_set
from applire.rules.facts import DocumentFacts
from applire.rules.legacy import SEG
from applire.rules.model import Wording
from applire.rules.registry import REGISTRY

RULES = {r.id: r for r in REGISTRY}
_PROBE = " PROBE-MD-RR31"


def _registry_with(rule_id: str, audience: str, location: str):
    """The production registry with one wording of one entry changed."""
    rule = RULES[rule_id]
    w = getattr(rule, audience)
    changed = dataclasses.replace(rule, **{audience: Wording({**w.by_location,
                                                              location: w.by_location[location] + _PROBE})})
    return tuple(changed if r.id == rule_id else r for r in REGISTRY)


def _probe_set():
    reg = _registry_with("cv.agency", "author", SEG)
    return compile_rules("cv", DocumentFacts.for_document("cv", language="en", pipeline="v2"), registry=reg,
                         registry_token="md-rr31-probe")


def test_the_segmented_prompts_are_the_module_constants_byte_for_byte():
    rs = default_rule_set("cv")
    for section, base in (("outline", cs.OUTLINE_SYSTEM_PROMPT), ("work", cs.WORK_SECTION_SYSTEM_PROMPT),
                          ("summary", cs.SUMMARY_SECTION_SYSTEM_PROMPT),
                          ("skills", cs.SKILLS_SECTION_SYSTEM_PROMPT),
                          ("projects", cs.PROJECTS_SECTION_SYSTEM_PROMPT)):
        assert cs.segmented_system_prompt(section, rs) is base
        assert cs.segmented_system_prompt(section, None) is base


def test_a_changed_registry_wording_reaches_every_segmented_call():
    rs = _probe_set()
    for section in ("outline", "work", "summary", "skills", "projects"):
        assert _PROBE in cs.segmented_system_prompt(section, rs), section


def _seg_provider(systems: list[str]):
    async def aparse(prompt, system=None, **kw):
        systems.append(system or "")
        if system and system.startswith("You are a DACH cv outline planner"):
            return {"role_order": [], "summary_angle": "", "skills_focus": [], "per_role_themes": {}}
        if system and system.startswith("You are a DACH cv work experience writer"):
            return {"bullets": ["Built services."], "projects": []}
        if system and system.startswith("You are a DACH cv summary writer"):
            return {"summary": "Engineer."}
        if system and system.startswith("You are a DACH cv skills writer"):
            return {"skills": ["Python"]}
        return {"projects": []}

    provider = MagicMock()
    provider.aparse_json = AsyncMock(side_effect=aparse)
    return provider


_PROFILE = {"contact": {"first_name": "A", "last_name": "B"},
            "work_experience": [{"id": "w1", "company": "Acme GmbH", "role": "Engineer",
                                 "start_date": "2020-01", "responsibilities": ["Built services."]}]}


@pytest.mark.asyncio
async def test_the_fallback_hands_the_generations_rule_set_to_the_segmented_writer():
    """Through ``_tailor_cv_with_fallback`` on the small-output-cap path: every segmented
    call's system prompt is assembled from the generation's set, not the module constant."""
    from applire.services import cv as svc

    systems: list[str] = []
    with patch.object(svc, "_should_segment_upfront", new=AsyncMock(return_value=True)):
        await svc._tailor_cv_with_fallback(
            {"role_title": "Engineer"}, _PROFILE, [], output_language="en",
            provider=_seg_provider(systems), rule_set=_probe_set())
    assert len(systems) == 5, systems
    assert all(_PROBE in s for s in systems)


@pytest.mark.asyncio
async def test_without_a_rule_set_the_segmented_writer_sends_the_constants():
    """v1 (no rule set) keeps its copy (ADR-104 cl. 2)."""
    from applire.services import cv as svc

    systems: list[str] = []
    await svc.generate_cv_segmented({"role_title": "Engineer"}, _PROFILE, [], output_language="en",
                                    provider=_seg_provider(systems))
    assert systems == [cs.OUTLINE_SYSTEM_PROMPT, cs.WORK_SECTION_SYSTEM_PROMPT,
                       cs.SUMMARY_SECTION_SYSTEM_PROMPT, cs.SKILLS_SECTION_SYSTEM_PROMPT,
                       cs.PROJECTS_SECTION_SYSTEM_PROMPT]


@pytest.mark.parametrize("audience,location,render", [
    ("author", "block:pinned_cv_writer#de", "writer"),
    ("rewriter", "block:pinned_cv_corrector", "corrector"),
    ("reviewer", "block:pinned_cv_check#demand", "check"),
])
def test_the_cv_pinned_blocks_read_the_registry(audience, location, render):
    from applire.schemas.application import FactPin
    from applire.schemas.profile import MasterProfileData
    from applire.services import pin_reach as pr

    pin = FactPin(entry_type="work", entry_id="w1", quote="Built services.", targets=["cv"])
    prof = MasterProfileData.model_validate(_PROFILE)

    def draw() -> str:
        if render == "check":
            return pr.render_pinned_facts_check_block(demand=[(pin, "work")], conflicted=[])
        return pr.render_pinned_facts_block([pin], prof, target="cv", language="de",
                                            audience="corrector" if render == "corrector" else "writer")

    w = getattr(RULES["cv.pinned"], audience)
    original = dict(w.by_location)
    object.__setattr__(w, "by_location", {**original, location: original[location] + _PROBE})
    try:
        assert _PROBE in draw()
    finally:
        object.__setattr__(w, "by_location", original)
    assert _PROBE not in draw()

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GB-16 on the mock stack: the anchor call changes no mock document's held state.

The mock reviewers approve every final review (``{"approved": true, "issues": []}`` for
the v2 terminal CV door, "cv quality auditor", and the letter door, "the subject test"),
so on the mock personas the anchor call never runs. When a final verdict does hold
points, the mock's anchor answer names words the draft contains, so every anchor
verifies and every point keeps holding. Both are proved through the real
``review_and_refine`` on ``MockLLMProvider()``."""
import asyncio

import pytest

from applire.prompts import review_cover_letter as letter_prompts
from applire.prompts import review_cv_tailoring as cv_prompts
from applire.prompts.review_anchor import ANCHOR_SYSTEM_PROMPT, render_anchor_prompt
from applire.providers.llm.mock import MockLLMProvider
from applire.services import point_rules
from applire.services.load_bearing import stringify_draft
from applire.services.review_issues import ReviewSettle
from applire.services.reviewer import review_and_refine
from applire.services.terminal_review_outcome import _check_notes, settle_to_outcome

DRAFT = {
    "summary": "Senior Backend Engineer mit 8 Jahren Erfahrung in Python-Services.",
    "work_history": [{"id": "w1", "company": "Nordlicht Logistik GmbH",
                      "bullets": ["Betrieb eine Kafka-Pipeline mit 1,2 Mio. Events pro Tag."]}],
}


class _Counting:
    """MockLLMProvider, counting the calls by system prompt; optionally a reviewer that
    holds two blocking points (everything else — the anchor call too — is the mock's)."""

    def __init__(self, reviewer_system: str | None = None):
        self.mock = MockLLMProvider()
        self.blocking_reviewer = reviewer_system
        self.systems: list[str] = []

    async def aparse_json(self, prompt, system=None, **kw):
        self.systems.append(system or "")
        if self.blocking_reviewer is not None and system == self.blocking_reviewer:
            return {"approved": False, "feedback": "fix", "issues": [
                {"severity": "blocking", "issue": "w1: the bullet states a figure the profile does not record."},
                {"severity": "blocking", "issue": "The summary claims a seniority the profile does not record."},
            ]}
        return await self.mock.aparse_json(prompt, system=system, **kw)

    def anchor_calls(self) -> int:
        return sum(s == ANCHOR_SYSTEM_PROMPT for s in self.systems)


def _settle(provider, reviewer_system, *, anchored):
    seen: list[ReviewSettle] = []
    asyncio.run(review_and_refine(
        source="src", draft=DRAFT,
        generator_prompt_fn=lambda d, f, s: "correct", generator_system="unused",
        reviewer_prompt_fn=lambda s, d: stringify_draft(d), reviewer_system=reviewer_system,
        provider=provider, max_retries=0, final_review=True, on_settle=seen.append,
        anchor_text=(lambda d: stringify_draft(d)) if anchored else None, anchor_ledger=[],
    ))
    return seen[-1]


def _held(settle) -> list[str]:
    return [n["text"] for n in _check_notes(settle_to_outcome(settle, chain_id="cv_terminal_review"))
            if point_rules.is_point(n)]


DOORS = [cv_prompts.V2_TERMINAL_REVIEW_SYSTEM_PROMPT, letter_prompts.V2_TERMINAL_REVIEW_SYSTEM_PROMPT]


@pytest.mark.parametrize("system", DOORS)
def test_the_mock_final_review_approves_so_the_anchor_call_never_runs(system):
    with_anchor, without = _Counting(), _Counting()
    a, b = _settle(with_anchor, system, anchored=True), _settle(without, system, anchored=False)
    assert a.approved and a.blocking_issues == () and with_anchor.anchor_calls() == 0
    assert (a.path, a.blocking_issues, _held(a)) == (b.path, b.blocking_issues, _held(b))


@pytest.mark.parametrize("system", DOORS)
def test_a_held_mock_document_holds_the_same_with_the_anchor_call(system):
    with_anchor, without = _Counting(system), _Counting(system)
    a, b = _settle(with_anchor, system, anchored=True), _settle(without, system, anchored=False)
    assert with_anchor.anchor_calls() == 1 and without.anchor_calls() == 0
    assert all(found for _, _, found in a.anchor_facts) and len(a.anchor_facts) == 2
    assert a.blocking_issues == b.blocking_issues and len(_held(a)) == 2
    assert _held(a) == _held(b)


def test_the_mock_anchor_answer_has_the_real_shape_and_names_the_drafts_words():
    resp = asyncio.run(MockLLMProvider().aparse_json(
        render_anchor_prompt(stringify_draft(DRAFT), ["first point", "second point"]), system=ANCHOR_SYSTEM_PROMPT))
    assert [r["n"] for r in resp["anchors"]] == [1, 2]
    assert all(r["missing"] is False and r["anchor"] and r["anchor"] in stringify_draft(DRAFT) for r in resp["anchors"])

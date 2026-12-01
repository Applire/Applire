# Copyright (C) 2024-2026 Tobias Rosenbaum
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

"""US213 (#122, ADR-048 amended 2026-07-04) and its withdrawal by GB-26 (founder ruling
2026-11-30, ADR-048 amended 2026-11-30).

The deterministic claimable-coverage scan (``verified_missing_claimable``, the shared
presence predicate of US212) stays: it is the content of the optional
``cv.missing_terms`` / ``letter.missing_terms`` note and of the keyword panel. What
GB-26 withdrew is the DEMAND: the VERIFIED COVERAGE CHECK block that fed the scan's
result into every reviewer round as "ground truth" with "You MUST set approved=false",
its grounding waiver, and the ADR-076 clause 6 rank gate / budget that bounded it.
No reviewer, corrector or final review rejects, demands or waives a term the document
does not show.
"""

from unittest.mock import AsyncMock

import pytest

from applire.services.keyword_ledger import verified_missing_claimable
from applire.services.reviewer import review_and_refine

_LEDGER = [
    {"concept": "education technology", "surface_forms": ["EdTech"], "claimable": True,
     "status": "partial", "sources": ["keyword"], "fit_weight": 0.0,
     "evidence": "educational games development at Rheinau"},
    {"concept": "code review practices", "surface_forms": ["Code reviews"], "claimable": True,
     "status": "direct", "sources": ["keyword"], "fit_weight": 0.0,
     "evidence": "enforced code review standards"},
    {"concept": "SaaS", "surface_forms": ["SaaS"], "claimable": False,
     "status": "gap", "sources": ["keyword"], "fit_weight": 0.0, "evidence": ""},
]

_DRAFT_WITHOUT_EDTECH = {
    "summary": "Senior IT leader enforcing code review standards.",
    "work_history": [
        {"company": "Rheinau", "role": "Apprentice",
         "bullets": ["Developed educational games using Flash"]},
    ],
    "skills": ["Technical Leadership"],
}

_DRAFT_WITH_EDTECH = {
    "summary": "Senior IT leader with EdTech experience, enforcing code review standards.",
    "work_history": [
        {"company": "Rheinau", "role": "Apprentice",
         "bullets": ["Developed educational games (EdTech) using Flash"]},
    ],
    "skills": ["Technical Leadership"],
}


class TestVerifiedMissingClaimable:
    def test_absent_claimable_entry_reported(self):
        """#122 'EdTech': claimable, evidence-adjacent prose in the draft, but the
        literal (and every surface form) absent → verified miss."""
        missing = verified_missing_claimable(_DRAFT_WITHOUT_EDTECH, _LEDGER)
        assert [e["concept"] for e in missing] == ["education technology"]

    def test_present_via_fold_not_reported(self):
        """'Code reviews' (plural form) is covered by 'code review standards' via the
        US212 morphological fold — never a verified miss."""
        missing = verified_missing_claimable(_DRAFT_WITHOUT_EDTECH, _LEDGER)
        assert "code review practices" not in [e["concept"] for e in missing]

    def test_honest_gap_never_reported(self):
        missing = verified_missing_claimable({"summary": "empty"}, _LEDGER)
        assert "SaaS" not in [e["concept"] for e in missing]

    def test_no_ledger_returns_empty(self):
        assert verified_missing_claimable(_DRAFT_WITHOUT_EDTECH, None) == []
        assert verified_missing_claimable(_DRAFT_WITHOUT_EDTECH, []) == []

    def test_nested_draft_strings_are_searched(self):
        """Coverage looks at every string in the draft, however deeply nested."""
        draft = {"a": {"b": [{"c": ["deep EdTech mention"]}]}}
        missing = verified_missing_claimable(draft, _LEDGER)
        assert "education technology" not in [e["concept"] for e in missing]


class TestTheDemandIsWithdrawn:
    """GB-26: the block, its wrapper and the rank gate no longer exist; a reviewer
    round sees no coverage state of the draft."""

    def test_the_block_and_its_wrapper_are_gone(self):
        import applire.services.keyword_ledger as kl

        for name in ("render_verified_coverage_block", "coverage_reviewer_prompt_fn",
                     "rank_gate_missing_claimable", "rank_coverage_demand",
                     "cv_coverage_budget", "letter_coverage_budget", "CoverageBudget",
                     "LETTER_COVERAGE_BY_EVIDENCE"):
            assert not hasattr(kl, name), name

    @pytest.mark.asyncio
    async def test_a_verified_miss_is_approved_and_never_reaches_the_reviewer_prompt(self):
        """Was: the reviewer saw the block, rejected, the refiner surfaced the term. Now
        the base reviewer prompt is all a round carries; a missing term alone ends the
        loop approved at round 1 with no corrector call."""
        assert verified_missing_claimable(_DRAFT_WITHOUT_EDTECH, _LEDGER)
        provider = AsyncMock()
        provider.aparse_json.side_effect = [{"approved": True, "issues": [], "feedback": ""}]
        prompts: list[str] = []

        def base(source, draft):
            prompts.append(f"review source={source}")
            return prompts[-1]

        result = await review_and_refine(
            source="src",
            draft=_DRAFT_WITHOUT_EDTECH,
            generator_prompt_fn=lambda draft, feedback, source: "retry",
            generator_system="gen-sys",
            reviewer_prompt_fn=base,
            reviewer_system="rev-sys",
            provider=provider,
            max_retries=2,
        )
        assert result == _DRAFT_WITHOUT_EDTECH
        assert provider.aparse_json.await_count == 1
        assert all("VERIFIED" not in p and "EdTech" not in p for p in prompts)


class TestReviewerSystemPromptsNeverDemandCoverage:
    """GB-26: both reviewers are told a claimable term the draft does not show is
    never an issue — no demand, no waiver."""

    def test_cv_reviewer_system_prompt(self):
        from applire.prompts.review_cv_tailoring import REVIEW_SYSTEM_PROMPT as p
        low = " ".join(p.lower().split())
        assert "do not raise it, demand it or waive it" in low
        assert "verified coverage" not in low

    def test_cover_letter_reviewer_system_prompt(self):
        from applire.prompts.review_cover_letter import REVIEW_SYSTEM_PROMPT as p
        low = " ".join(p.lower().split())
        assert "do not raise it, demand it or waive it" in low
        assert "verified coverage" not in low


# --- #122 follow-up (UAT 2026-07-04): the language pass is the last writer ---------
#
# The cv_language chain runs AFTER the gated tailoring loop and rewrites wording
# (translation). It regressed coverage: "efficiency improvement" (a surface form)
# was translated to "Effizienzsteigerung", which matches no surface form — the
# tailoring gate had passed, the panel then honestly reported the term missing.
# Fix: the same coverage wrapper feeds the language reviewer, whose boundary is
# WORD CHOICE — use the exact required-language surface form when rewording, never
# insert new content.

_LEDGER_DE = [
    {"concept": "Produktivitätsgewinne", "claimable": True, "status": "direct",
     "sources": ["keyword"], "fit_weight": 0.0,
     "surface_forms": ["Produktivitätsgewinne", "Productivity Gains", "Efficiency Improvements"],
     "evidence": "60% efficiency improvement in AI automation project"},
]

_DRAFT_DE_SYNONYM = {
    "summary": "IT-Führungskraft mit Fokus auf Effizienzsteigerung.",
    "work_history": [
        {"company": "NordPharm SE", "role": "Associate Director",
         "bullets": ["KI-Projekt zur Effizienzsteigerung der Dokumentenerstellung"]},
    ],
    "skills": ["Produktivitätssteigerung"],
}

_DRAFT_DE_EXACT = {
    "summary": "IT-Führungskraft mit Fokus auf Produktivitätsgewinne.",
    "work_history": [
        {"company": "NordPharm SE", "role": "Associate Director",
         "bullets": ["KI-Projekt zur Effizienzsteigerung der Dokumentenerstellung"]},
    ],
    "skills": ["Produktivitätsgewinne"],
}


class TestLanguagePassCoverage:
    """786:L43 (Hazelnut build 3 ruling, 2026-10-22): the language pass carries NO
    coverage demand any more. Before, the US213 block rode into this reviewer and a
    term the draft did not contain blocked the LAST writer, whose remedy is word
    choice (Luna replay of 8 captured calls: 2/24 approved, every blocking issue a
    coverage term; without the block 24/24 approved, 0 blocking). The #122 trade-off
    is accepted: a translated surface form is no longer asked back by THIS pass —
    the terminal review and the ATS coverage report still see it."""

    @pytest.mark.asyncio
    async def test_language_review_prompt_never_carries_the_coverage_block(self):
        from applire.services.cv import _review_cv_language

        assert verified_missing_claimable(_DRAFT_DE_SYNONYM, _LEDGER_DE), (
            "fixture must really miss a claimable term, or this test proves nothing"
        )
        provider = AsyncMock()
        provider.aparse_json.return_value = {"approved": True, "issues": [], "feedback": ""}
        await _review_cv_language(
            _DRAFT_DE_SYNONYM, "de", provider, keyword_ledger=_LEDGER_DE
        )
        prompt = provider.aparse_json.call_args_list[0].args[0]
        assert "VERIFIED COVERAGE CHECK" not in prompt

    @pytest.mark.asyncio
    async def test_language_review_without_ledger_has_no_block(self):
        from applire.services.cv import _review_cv_language

        provider = AsyncMock()
        provider.aparse_json.return_value = {"approved": True, "issues": [], "feedback": ""}
        await _review_cv_language(_DRAFT_DE_SYNONYM, "de", provider)
        prompt = provider.aparse_json.call_args_list[0].args[0]
        assert "VERIFIED COVERAGE CHECK" not in prompt

    def test_language_system_prompts_judge_language_only(self):
        from applire.prompts.review_cv_language import (
            CV_LANGUAGE_REFINEMENT_PROMPT,
            CV_LANGUAGE_REVIEW_SYSTEM_PROMPT,
        )

        low = CV_LANGUAGE_REVIEW_SYSTEM_PROMPT.lower()
        assert "language reviewer" in low  # MockLLMProvider keys this chain off it
        assert "verified coverage check" not in low
        assert "keyword coverage" in low  # named as out of scope
        assert "job-description keyword" not in CV_LANGUAGE_REFINEMENT_PROMPT.lower()


# --- ADR-076 clause 6 (#543): withdrawn with the demand it bounded (GB-26) --------


class TestNarrativeCorpusView:
    def test_the_adapter_is_the_shared_one(self):
        """ADR-066: the under-claim signal and the coverage budget read ONE
        adapter, not two — ``cv_gap_hints`` re-exports the ledger's."""
        from applire.services.cv_gap_hints import narrative_corpus_view as hints_view
        from applire.services.keyword_ledger import narrative_corpus_view as ledger_view

        assert hints_view is ledger_view

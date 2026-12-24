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

"""F4 (blind PQ 2026-07-02) — stance guidance in the gap-analysis prompts.

The gap classifier receives the WHOLE profile JSON — including
``metadata.enrichment_history``, where interview-sourced records carry the
candidate's prior gap-interview answers. A written denial ("I have no hands-on
Azure experience") therefore reaches the LLM as unlabeled profile text: a
token-matching model reads "Azure" as a signal FOR the skill. These tests pin:

1. the SYSTEM prompt carries explicit stance rules (denial = evidence AGAINST →
   "gap"; compound requirements never alias unsupported technologies into a
   claimable concept's surface forms);
2. the user prompt renders interview-sourced content ONLY inside a labeled
   CANDIDATE INTERVIEW STATEMENTS section that states the denial rule, and the
   CANDIDATE PROFILE block no longer smuggles the enrichment trail;
3. the MockLLMProvider still recognises the gap chain after the prompt edit
   (the "three-category gap analysis" fingerprint — the MOCK RULE).
"""

import asyncio

from applire.prompts.gap_analysis import SYSTEM_PROMPT, build_user_prompt
from applire.services.gap_inference import experience_facts

_DENIAL = "My cloud experience is AWS, not Azure - I have no hands-on Azure experience."

_JOB = {
    "role_title": "IT Quality Manager",
    "required_skills": ["Cloud environment qualification (AWS, Azure)"],
    "nice_to_have_skills": [],
    "keywords": ["AWS", "Azure"],
    "seniority_level": "senior",
    "company_culture_signals": [],
    "language_requirement": "DE",
}


def _profile_with_interview_denial() -> dict:
    return {
        "personal_info": {"first_name": "Max", "last_name": "Muster"},
        "work_experience": [
            {"company": "Rheinpharm", "role": "IT Quality Lead", "start_date": "2018-01"}
        ],
        "skills": [{"name": "AWS", "category": "technical", "proficiency": "advanced"}],
        "education": [],
        "languages": [],
        "metadata": {
            "completeness_score": 0.8,
            "enrichment_history": [
                {
                    "source": "cv_upload",
                    "changes": [
                        {"section": "*", "field": "*", "action": "added", "new_value": "initial import"}
                    ],
                },
                {
                    "source": "interview",
                    "changes": [
                        {
                            "section": "work_experience",
                            "field": "achievements",
                            "action": "merged",
                            "new_value": ["Qualified the company's first GxP cloud environment (AWS)"],
                            "rationale": f'Candidate answered: "{_DENIAL}"',
                        }
                    ],
                },
            ],
        },
    }


def _build(profile: dict) -> str:
    return build_user_prompt(_JOB, profile, experience_facts(_JOB, profile))


# ── SYSTEM prompt stance rules ────────────────────────────────────────────────


def test_system_prompt_states_denial_is_evidence_against():
    assert "evidence AGAINST" in SYSTEM_PROMPT
    assert 'never "direct" or "partial"' in SYSTEM_PROMPT


def test_compound_requirements_keep_the_candidates_standing_out_of_surface_forms():
    """The F4 rule (blind PQ 2026-07-02), as RECONCILED by ruling B-3/B-3b (2026-09-20).

    This test used to assert the v4 wording verbatim — "a technology with no
    profile signal ... must NOT appear among a claimable concept's surface forms".
    That sentence was measured to be the reason a candidate's denial of "vector
    databases" could not floor the requirement "RAG methods" (#731 / founder-UAT
    F-2): `_enforce_denial_stance` reaches a parent only through the parent's own
    surface forms, so the instruction to omit the component made the denial
    invisible to every consumer.

    What F4 was actually protecting against is NOT membership in the forms list —
    it is a claimable concept READING as supported when part of it is not. That
    protection is what this test now pins, in the two places that carry it: the
    COMPOUND rule's own status/reason clause, and the component's own entry.
    Measured on the change that made the swap (real provider, n=8 per arm,
    `openai/gpt-5.6-luna`): 0 of 20 runs produced a still-claimable row carrying a
    component the profile does not support, and the ATS `keywords.present` count
    did not move (mean 8.6 -> 8.5). Evidence:
    `Documents/Runs/Nougat/founder-uat-fixes/b/report.md`.
    """
    low = " ".join(SYSTEM_PROMPT.lower().split())  # collapse line-wrapping
    assert "compound" in low
    # The protection, in the writer's own words: the parent may not CLAIM a part
    # the profile does not support, and the part is classified on its own.
    assert (
        'never let the compound concept\'s own "status" or "reason" claim a technology '
        "the profile does not support" in low
    )
    assert "each named technology also gets its own entry" in low
    # And the v4 sentence must stay gone — re-adding it silently reverts the #731
    # bridge that ADR-059 (as amended by WP-A) names as the only sanctioned one.
    assert "must not appear among a claimable concept's surface forms" not in low


def test_system_prompt_keeps_the_mock_fingerprint():
    # MOCK RULE: MockLLMProvider keys the gap chain off this exact substring.
    assert "three-category gap analysis" in SYSTEM_PROMPT.lower()


def test_mock_provider_still_recognises_the_gap_chain():
    from applire.providers.llm.mock import MockLLMProvider

    profile = _profile_with_interview_denial()
    data = asyncio.run(
        MockLLMProvider().aparse_json(_build(profile), system=SYSTEM_PROMPT)
    )
    assert isinstance(data, dict) and "classifications" in data, (
        "the mock must still route the edited system prompt to the gap-analysis chain"
    )


# ── User prompt: labeled candidate-statements section ─────────────────────────


def test_denial_appears_only_inside_labeled_statements_section():
    prompt = _build(_profile_with_interview_denial())

    assert "CANDIDATE INTERVIEW STATEMENTS" in prompt, (
        "interview-sourced content must be surfaced under an explicit label"
    )
    i_profile = prompt.index("CANDIDATE PROFILE:")
    i_stmts = prompt.index("CANDIDATE INTERVIEW STATEMENTS")
    i_pre = prompt.index("EXPERIENCE FACTS")
    assert i_profile < i_stmts < i_pre, "statements section sits between profile and the experience facts"

    profile_block = prompt[i_profile:i_stmts]
    assert _DENIAL not in profile_block, (
        "the denial must NOT sit unlabeled inside the CANDIDATE PROFILE dump"
    )
    stmts_block = prompt[i_stmts:i_pre]
    assert _DENIAL in stmts_block, "the denial must be present in the labeled section"
    # The label itself carries the stance rule.
    assert "DENY" in stmts_block and '"gap"' in stmts_block


def test_profile_block_no_longer_contains_the_metadata_trail():
    prompt = _build(_profile_with_interview_denial())
    assert "enrichment_history" not in prompt
    assert "completeness_score" not in prompt
    # Non-interview enrichment records are not rendered anywhere.
    assert "initial import" not in prompt


def test_no_statements_section_without_interview_records():
    profile = _profile_with_interview_denial()
    profile["metadata"]["enrichment_history"] = [
        r for r in profile["metadata"]["enrichment_history"] if r["source"] != "interview"
    ]
    prompt = _build(profile)
    assert "CANDIDATE INTERVIEW STATEMENTS" not in prompt
    assert "CANDIDATE PROFILE:" in prompt and "EXPERIENCE FACTS" in prompt


def test_prompt_tolerates_profile_without_metadata():
    profile = _profile_with_interview_denial()
    del profile["metadata"]
    prompt = _build(profile)
    assert "CANDIDATE INTERVIEW STATEMENTS" not in prompt
    assert "CANDIDATE PROFILE:" in prompt


def test_build_user_prompt_does_not_mutate_the_profile_dict():
    profile = _profile_with_interview_denial()
    _build(profile)
    assert "metadata" in profile, "the caller's profile dict must stay intact"
    assert profile["metadata"]["enrichment_history"], "enrichment trail must stay intact"

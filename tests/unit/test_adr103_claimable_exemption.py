# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-103 / GB-27 / SG-13: the statement check decides. The #249 "related" display state
(ADR-052 §3: an ``unbacked`` skill chip whose text is a claimable Keyword Ledger concept
is not a group-1 row) compensated a word comparison that missed related profile
evidence. The statement call reads that evidence itself (the whole profile, the person's
limit statements), so its "not backed" on a skill chip is a group-1 row and holds the
document whatever the ledger calls claimable. A skill verdict of any other checker keeps
the related state."""
from __future__ import annotations

from applire.services.review_state import group_one_findings


ATS = {"keywords": {"present_unsupported": [], "present_unsupported_matches": {},
                    "claimable_concepts": ["Articulate Storyline"]}}


def _chip(checker: str, key: str, verdict: str = "unbacked") -> dict:
    return {"claim": {"text": "Articulate Storyline", "kind": "skill", "location": "skills[8]"},
            "verdict": {"verdict": verdict, "checker": checker, "detail_key": key}}


def test_the_calls_not_backed_on_a_claimable_chip_is_a_point():
    rows = group_one_findings(ATS, {"claims": [_chip("statement_check", "statementNotBacked")]})
    assert [r.claim_text for r in rows] == ["Articulate Storyline"]
    assert rows[0].claim_detail_key == "statementNotBacked"


def test_a_word_comparison_on_a_claimable_chip_stays_related():
    assert group_one_findings(ATS, {"claims": [_chip("grounding", "skillNoEvidence")]}) == []


def test_the_held_chip_holds_the_document():
    from applire.services.truthfulness_summary import summarize

    truth = {"document_kind": "cv", "claims": [_chip("statement_check", "statementNotBacked")]}
    assert summarize(truth, ATS).flagged == 1

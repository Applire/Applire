# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#592 — the DO-NOT-CLAIM list vs the vault's own text (ADR-048 amended).

The delivered defect is a STALE LEDGER, not a classification error. Measured
over every captured gap-classification call (1608 calls / 7497 ``gap`` rows),
the classifier returns ``gap`` against a term the same prompt's profile carries
in 9 rows (0.12 %) — and all nine are true gaps (six candidate denials, three a
different sense of an English common noun). At the DELIVERY point the picture is
different: of 4119 forbidden-term instances in 932 captured writer prompts, 30
(0.73 %) are carried by the same prompt's own vault text.

The mechanism, pinned against the captured artefacts:
``backend/logs/llm/2026-08-24.jsonl`` record 18 (gap analysis, 16:09 UTC) shows
the Anna-Bauer vault with two work entries carrying ZERO responsibilities and
ZERO achievements — ``REST APIs`` / ``microservices`` / ``backend`` /
``Kubernetes`` were genuinely absent and the ``gap`` verdicts were correct.
``backend/logs/llm/2026-08-25.jsonl`` record 4 (CV writer, 17:11 UTC) shows the
same profile with 2+2 and 2+1 bullets carrying all four terms — and a
DO-NOT-CLAIM block still forbidding them.

``reevaluate_gap_ledger_against_vault`` existed for exactly this (#274/#284/#273) and
#592 ran it at every generation read.

**Withdrawn 2026-12-25 (issue 859).** A word found in a profile sentence no longer raises
a row. "Pulled the weekly list from SAP IS-H" made the requirement "SAP IS-H" met.
``refresh_ledger_against_vault`` now only lowers rows and re-derives stamps, so the tests
below pin that a gap row stays a gap, with or without a listed skill of the same name.
The staleness #592 found is answered by one model call on the new profile entries
(``refresh_persist_and_rescore``; ``test_859_ledger_new_evidence.py``).
"""
from __future__ import annotations

import pytest

from applire.services.keyword_ledger import (
    DENIED_EVIDENCE,
    refresh_ledger_against_vault,
    split_ledger_for_prompt,
)


def _vault(*, bullets: list[str], denied: list[dict] | None = None) -> dict:
    return {
        "work_experience": [
            {
                "id": "w1",
                "company": "TechVision GmbH",
                "position": "Senior Software Engineer",
                "responsibilities": list(bullets),
                "achievements": [],
            }
        ],
        "skills": [],
        "metadata": {"denied_concepts": denied or []},
    }


def _gap_row(concept: str, forms: list[str] | None = None) -> dict:
    return {
        "concept": concept,
        "surface_forms": forms or [concept],
        "sources": ["required"],
        "fit_weight": 1.0,
        "status": "gap",
        "evidence": "",
        "claimable": False,
    }


def test_refresh_leaves_a_gap_row_alone_whose_word_a_sentence_uses():
    """The #592 shape (the ledger was built before the bullet existed), after 859: the
    bullet uses the word, and that raises nothing. Only a judgement of the new entry
    can."""
    ledger = [_gap_row("REST APIs")]
    vault = _vault(
        bullets=["Built and maintained REST APIs in FastAPI serving 2 million-plus daily requests."]
    )

    refreshed, changed = refresh_ledger_against_vault(ledger, vault, seam="test")

    assert changed is False
    row = refreshed[0]
    assert row["status"] == "gap"
    assert row["claimable"] is False
    _claimable, forbidden = split_ledger_for_prompt(refreshed)
    assert "REST APIs" in forbidden


def test_refresh_does_not_raise_a_gap_row_even_when_a_listed_skill_has_its_name():
    """The refresh only lowers. Meeting a requirement by a listed item of the same name
    is `reevaluate_gap_ledger_against_vault`'s job, for reopened denied rows only."""
    ledger = [_gap_row("Kubernetes")]
    vault = _vault(bullets=["Built and maintained REST APIs in FastAPI."])
    vault["skills"] = [{"name": "Kubernetes", "category": "technical"}]

    refreshed, changed = refresh_ledger_against_vault(ledger, vault, seam="test")

    assert changed is False
    assert refreshed[0]["status"] == "gap"
    assert refreshed[0]["claimable"] is False


def test_refresh_leaves_a_genuine_gap_alone():
    """A term the vault still does not carry stays forbidden."""
    ledger = [_gap_row("GraphQL")]
    vault = _vault(bullets=["Built and maintained REST APIs in FastAPI."])

    refreshed, changed = refresh_ledger_against_vault(ledger, vault, seam="test")

    assert changed is False
    assert refreshed[0]["status"] == "gap"
    _claimable, forbidden = split_ledger_for_prompt(refreshed)
    assert forbidden == ["GraphQL"]


def test_refresh_never_lifts_a_denied_concept_the_vault_prose_also_mentions():
    """The ADR-059 floor outranks vault presence at this seam too.

    Ten of the thirty measured delivery-point contradictions are terms that are
    ALSO on the denial rail (``Produktion`` in the Marcus case, ``RAG`` in the
    Priya case). A refresh that lifted those would overrule the candidate's own
    testimony — the exact failure the 2026-08-28 side branch was refuted for.
    """
    ledger = [_gap_row("Produktion")]
    vault = _vault(
        bullets=[
            "Vorbereitung der ISO-45001-Zertifizierung für die Produktion begleitet.",
        ],
        denied=[
            {
                "concept": "Produktion",
                "denial_level": "direct",
                "statement": "Ich habe keine direkte Produktionsverantwortung getragen.",
            }
        ],
    )

    refreshed, changed = refresh_ledger_against_vault(ledger, vault, seam="test")

    assert changed is False
    assert refreshed[0]["status"] == "gap"
    assert refreshed[0]["claimable"] is False
    # Positive control for the re-evaluation that does raise: the same row, the same
    # profile, a listed skill of the same name and no denial. Only the denial differs.
    from applire.services.keyword_ledger import reevaluate_gap_ledger_against_vault

    listed = {**vault, "skills": [{"name": "Produktion", "category": "technical"}]}
    raised, _ = reevaluate_gap_ledger_against_vault(ledger, {**listed, "metadata": {"denied_concepts": []}})
    assert raised[0]["status"] == "direct", "control: without the denial the listed skill meets it"
    held, _ = reevaluate_gap_ledger_against_vault(ledger, listed)
    assert held[0]["status"] == "gap", "with the denial the row stays open"


def test_refresh_never_touches_a_row_already_written_as_denied():
    ledger = [
        {
            **_gap_row("Kubernetes"),
            "status": "denied",
            "evidence": DENIED_EVIDENCE,
            "denial_level": "direct",
        }
    ]
    vault = _vault(bullets=["Right-sized Kubernetes node pools across three clusters."])

    refreshed, changed = refresh_ledger_against_vault(ledger, vault, seam="test")

    assert changed is False
    assert refreshed[0]["status"] == "denied"
    assert refreshed[0]["evidence"] == DENIED_EVIDENCE


def test_refresh_does_not_demote_a_claimable_row_at_a_read_seam():
    """The stated carve-out: ADR-061/#318's affirmative invariant runs at every
    ledger PERSIST seam (`refresh_persist_and_rescore`, #670, lowers it there), and
    this helper alone is a READ. A claimable row whose vault backing
    has since disappeared is NOT demoted here — that direction stays on the
    write paths, so a generation can never silently ship less than the persisted
    analysis authorised. Pinned in both directions so the carve-out cannot be
    widened by accident."""
    ledger = [
        {
            "concept": "Kubernetes",
            "surface_forms": ["Kubernetes"],
            "sources": ["required"],
            "fit_weight": 1.0,
            "status": "direct",
            "evidence": "ran production Kubernetes",
            "claimable": True,
        }
    ]
    vault = _vault(bullets=["Built and maintained REST APIs in FastAPI."])

    refreshed, changed = refresh_ledger_against_vault(ledger, vault, seam="test")

    assert refreshed[0]["status"] == "direct"
    assert refreshed[0]["claimable"] is True
    assert changed is False


def test_refresh_is_a_no_op_on_an_already_current_ledger():
    """Idempotence: the second refresh over the same vault reports no change and returns
    the same rows."""
    ledger = [_gap_row("REST APIs")]
    vault = _vault(bullets=["Built and maintained REST APIs in FastAPI."])

    once, changed_1 = refresh_ledger_against_vault(ledger, vault, seam="test")
    twice, changed_2 = refresh_ledger_against_vault(once, vault, seam="test")

    assert changed_1 is False
    assert changed_2 is False
    assert twice == once


def test_refresh_tolerates_an_absent_vault_and_an_empty_ledger():
    assert refresh_ledger_against_vault([], {"work_experience": []}, seam="t") == ([], False)
    ledger = [_gap_row("REST APIs")]
    assert refresh_ledger_against_vault(ledger, None, seam="t") == (ledger, False)


def test_refresh_does_not_mutate_its_input():
    ledger = [_gap_row("REST APIs")]
    snapshot = [dict(row) for row in ledger]
    vault = _vault(bullets=["Built and maintained REST APIs in FastAPI."])

    refresh_ledger_against_vault(ledger, vault, seam="test")

    assert ledger == snapshot


@pytest.mark.parametrize(
    "concept,should_heal",
    [
        ("REST APIs", False),
        ("microservices", False),
        ("backend", False),
        ("GraphQL", False),
        ("Redis", False),
    ],
)
def test_refresh_reproduces_the_592_capture(concept: str, should_heal: bool):
    """The concepts of the captured 2026-08-25 Anna-Bauer DO-NOT-CLAIM block, against
    the vault as the CV writer received it that day. Before 859 the first three healed
    because their word occurs in a bullet; now none heals without a judgement of the
    new entries, so every term stays forbidden. (`should_heal` is kept to show the
    column that changed.)"""
    vault = {
        "work_experience": [
            {
                "id": "w0",
                "company": "TechVision GmbH",
                "position": "Senior Software Engineer",
                "responsibilities": [
                    "Architected and led the migration of a monolithic Django application "
                    "into 12 independently deployable microservices, coordinating a team of "
                    "6 engineers across 3 time zones over an 18-month rollout that touched "
                    "every customer-facing endpoint in production."
                ],
                "achievements": [
                    "Reduced infrastructure costs by 42% (380k dollars per year) by "
                    "right-sizing Kubernetes node pools."
                ],
            },
            {
                "id": "w1",
                "company": "StartupX AG",
                "position": "Backend Engineer",
                "responsibilities": [
                    "Built and maintained REST APIs in FastAPI serving 2 million-plus "
                    "daily requests."
                ],
                "achievements": [
                    "Delivered the company's first automated test suite, raising backend "
                    "coverage from 12% to 81%."
                ],
            },
        ],
        "skills": [],
        "metadata": {"denied_concepts": []},
    }
    ledger = [_gap_row(concept)]

    refreshed, _changed = refresh_ledger_against_vault(ledger, vault, seam="test")
    _claimable, forbidden = split_ledger_for_prompt(refreshed)

    assert (concept not in forbidden) is should_heal


# ── the substring bound, found by measuring the change over the whole corpus ──


def test_refresh_refuses_a_lift_the_vault_carries_only_as_a_SUBSTRING():
    """Since 859 no word lifts any row, so this holds a fortiori; the corpus case stays
    as a pin. (History: measured, not imagined. Replaying this refresh over all 932 captured
    writer prompts lifted 23 forbidden terms, and three of them were wrong for
    one reason: ``reevaluate_gap_ledger_against_vault`` grounds with
    ``surface_present``, a SUBSTRING match, because it is THE shared coverage
    predicate and the loop that grades a document may not disagree with the loop
    that heals a ledger row about "present". Real hits from the corpus:
    ``Bias`` inside *Tobias Rosenbaum*, and ``ML`` inside *UML*.

    A substring is enough to say a term is COVERED; it is not enough to say the
    candidate may CLAIM it. This seam therefore keeps only the lifts whose cited
    vault sentence carries the term at a token boundary (``term_present``, the
    predicate ``pin_ledger_conflicts`` and ``annotate_evidence_owners`` use for
    the same question). Strictly narrowing, and only here — the shared predicate
    is untouched, and a refused lift keeps its persisted row exactly.)
    """
    ledger = [_gap_row("Bias"), _gap_row("ML")]
    vault = {
        "personal_info": {"name": "Tobias Rosenbaum"},
        "work_experience": [
            {
                "id": "w1",
                "company": "Acme",
                "responsibilities": ["Modelled the domain in UML before implementation."],
                "achievements": [],
            }
        ],
        "skills": [],
        "metadata": {"denied_concepts": []},
    }

    refreshed, changed = refresh_ledger_against_vault(ledger, vault, seam="test")

    assert changed is False
    assert [e["status"] for e in refreshed] == ["gap", "gap"]
    assert [e["claimable"] for e in refreshed] == [False, False]
    _claimable, forbidden = split_ledger_for_prompt(refreshed)
    assert forbidden == ["Bias", "ML"]


def test_refresh_does_not_lift_a_term_carried_as_a_whole_token_either():
    """The whole-token bound is gone because nothing lifts any more: a term the vault
    carries as a whole token stays a gap too, until a judgement of the entry raises it."""
    ledger = [_gap_row("Supply Chain")]
    vault = _vault(
        bullets=["Schnittstelle zu Einkauf, Qualitätssicherung und Supply Chain."]
    )

    refreshed, changed = refresh_ledger_against_vault(ledger, vault, seam="test")

    assert changed is False
    assert refreshed[0]["status"] == "gap"


# ── the write-side allowlist audit, executable ─────────────────────────────


def test_the_refresh_introduces_no_status_outside_the_write_side_allowlists():
    """#592's 2026-08-28 design added a FIFTH status value (`contested`) and was
    refuted; this one adds none, which is why four write-side allowlists need no
    change. Pinned rather than argued, because the ADR-048 3→4 widening already
    broke `match_score` once (#383) by exactly this route.

    The four gates, and why each is satisfied:
      * `keyword_ledger._VALID_STATUS` — the re-evaluation emits only `direct`;
      * `upgrade_ledger_for_concepts`'s `upgrade_status` coercion
        (`status if status in {"direct","partial"} else "direct"`) — called with
        its default;
      * `match_score._FACTOR` — every emitted status is already a key;
      * `gap.askable_gap_inputs` — reads the PERSISTED row, which this
        read-only seam never rewrites.
    """
    from applire.services.keyword_ledger import _VALID_STATUS
    from applire.services.match_score import _FACTOR

    vault = _vault(
        bullets=[
            "Built and maintained REST APIs in FastAPI serving 2 million-plus daily requests.",
            "Right-sized Kubernetes node pools across three clusters.",
        ]
    )
    ledger = [_gap_row("REST APIs"), _gap_row("Kubernetes"), _gap_row("GraphQL")]
    vault["skills"] = [{"name": "Kubernetes", "category": "technical"}]

    refreshed, _changed = refresh_ledger_against_vault(ledger, vault, seam="test")
    assert {row["status"] for row in refreshed} == {"gap"}, "the refresh raises nothing"

    # The re-evaluation is the one place a row is raised (a listed skill of the same name).
    from applire.services.keyword_ledger import reevaluate_gap_ledger_against_vault

    raised, _ = reevaluate_gap_ledger_against_vault(ledger, vault)
    statuses = {row["status"] for row in raised}
    assert statuses <= _VALID_STATUS, f"a status outside the builder's allowlist: {statuses}"
    assert statuses <= set(_FACTOR), f"a status match_score cannot weigh: {statuses}"
    assert statuses == {"direct", "gap"}

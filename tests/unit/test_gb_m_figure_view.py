# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 (ADR-101 am. 2026-11-27): the writer's evidence view ties a figure to
its own statement and never calls it a result of the anchor's work."""
from applire.services.vault_evidence import render_vault_evidence_block, select_vault_evidence

LEDGER = [{"concept": "MES", "claimable": True, "surface_forms": ["MES"]}]
PROFILE = {
    "work_experience": [
        {
            "id": "w1",
            "role": "Leiterin Labor-IT",
            "company": "Veltrup Diagnostik GmbH",
            "responsibilities": [
                "MES der Reagenzienproduktion an die Laborsysteme gekoppelt.",
            ],
            "achievements": ["Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt."],
        }
    ]
}


def _items():
    return select_vault_evidence(LEDGER, "", PROFILE)


def test_a_figure_of_the_same_entry_is_labelled_as_its_own_statement():
    items = {i.path: i for i in _items()}
    fig = items.get("work_experience[0].achievements[0]")
    assert fig is not None, "the figure-bearing statement still reaches the view"
    assert "same-initiative" not in fig.concept
    assert "its own statement" in fig.concept


def test_both_blocks_say_a_figure_stays_with_its_item():
    items = _items()
    for chain in ("cv", "letter"):
        block = render_vault_evidence_block(items, chain=chain)
        assert "same-initiative" not in block
        assert "A figure belongs to the" in block and "item it is written in" in block

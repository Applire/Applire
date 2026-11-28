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


def test_both_cv_import_prompts_keep_one_achievement_whole():
    """#856 (ADR-046 amended 2026-11-27): a source line stating work and its result is ONE
    achievement on the upload door (whole-CV and segmented detail prompts); the examples
    are held out from the measured personas."""
    from applire.prompts.cv_extraction import GENERIC_CV_EXTRACTION_PROMPT
    from applire.prompts.cv_extraction_segmented import EXTRACTION_DETAIL_SYSTEM_PROMPT

    for p in (GENERIC_CV_EXTRACTION_PROMPT, EXTRACTION_DETAIL_SYSTEM_PROMPT):
        assert "ONE ACHIEVEMENT IS ONE ITEM" in p
        assert "never split it into a responsibility plus a separate result" in p
        assert "Never join two separate source bullets into one" in p
        assert "Shopfloor" not in p and "Kubernetes" not in p.split("ONE ACHIEVEMENT IS ONE ITEM")[1][:600]

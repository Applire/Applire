# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""FIG-3 (founder ruling, Hazelnut build 5): an organisation-scale figure the profile
holds in an entry is written CONNECTED to that entry's work ("contributed to the
company's €X revenue by rolling out …"). Never a sentence of its own, never
"separately", never a figure from another entry, and no adjective the profile does
not hold. The reviewer never flags or splits that connection.

Delivery run 4 trace: the writer joined it, the tailoring reviewer asked to split it
4/5, the corrector wrote "Kestrel Biologics reported €4 billion …", and the terminal corrector
added "Separately". These pins hold the wording; compliance was measured by replay.

#856 (Sorbet gate-blockers WP-M, MD-GB4; narrows FIG-3, flagged to the founder): the
connection is written only where ONE profile statement holds the figure with the work;
a figure joined to ANOTHER statement's work is the finding, and every writer says a
figure keeps its own achievement."""

from __future__ import annotations

from applire.prompts import cv_segmented, cv_tailoring, review_cv_tailoring


def _flat(s: str) -> str:
    return " ".join(s.split())


def test_every_writer_connects_the_figure_to_its_entrys_work():
    for prompt in (cv_tailoring.SYSTEM_PROMPT, cv_tailoring.V2_SYSTEM_PROMPT,
                   cv_segmented.WORK_SECTION_SYSTEM_PROMPT):
        p = _flat(prompt)
        assert "contributed to the company's €X revenue by rolling out" in p
        assert '"separately"' in p
        assert "another entry" in p
        assert "adjective" in p


def test_every_reviewer_keeps_the_connection_and_flags_the_split():
    for prompt in (review_cv_tailoring.REVIEW_SYSTEM_PROMPT, review_cv_tailoring.TERMINAL_REVIEW_SYSTEM_PROMPT,
                   review_cv_tailoring.V2_REVIEW_SYSTEM_PROMPT,
                   review_cv_tailoring.V2_TERMINAL_REVIEW_SYSTEM_PROMPT):
        p = _flat(prompt)
        assert "never flag or split it" in p
        assert "A figure ONE profile statement holds with the work" in p
        assert "joined to ANOTHER statement's work (#856), or taken from another entry, is a finding" in p
        assert 'in a sentence of its own or "separately"' not in p  # the re-join demand is gone
        assert "scale of the operation" not in p  # the framing that drove the split
        # D-20 (r5 replay, 15 captured terminal reviews of joined drafts): a "subject"
        # clause raised false flags 1/15 -> 7/15; the FIG-3 example form stays.
        assert 'joined as "contributed to €N … by <that work>", is correct' in p
        assert "whose subject is" not in p


def test_one_home_per_fact_at_the_writer_and_the_corrector():
    """D-20 (r5 bench + panel: "the project restates the role"): the vault holds the
    same work in an entry line AND its nested project; the home is the project."""
    for prompt in (cv_tailoring.SYSTEM_PROMPT, cv_tailoring.V2_SYSTEM_PROMPT):
        p = _flat(prompt)
        assert "never duplicated into the entry's bullets" in p
        assert "state the same work or result, write it in the project only" in p
    corrector = _flat(cv_tailoring.V2_TAILORING_REFINEMENT_PROMPT)
    assert "keep it in the project's bullets and remove it from the entry's bullets" in corrector
    assert "Never drop the project for it" in corrector


def test_every_writer_keeps_a_figure_on_its_own_achievement():
    """#856: a figure the profile states on its own is never written as the result
    of another statement's work; the connection needs ONE statement holding both."""
    for prompt in (cv_tailoring.SYSTEM_PROMPT, cv_segmented.WORK_SECTION_SYSTEM_PROMPT):
        p = _flat(prompt)
        assert "another statement's work" in p
        assert "SAME entry as the work" not in p
    # ADR-104 bundle C-A: the v2 writer states GB-31's bar (the judge's): the same role's work
    # may stand beside its result, a cause the profile does not record is never written, and a
    # figure never goes into another role's or project's bullet.
    p = _flat(cv_tailoring.V2_SYSTEM_PROMPT)
    assert "never put a figure into a bullet about another role's or project's work" in p
    assert "Never write that the work CAUSED the result" in p
    assert "SAME entry as the work" not in p

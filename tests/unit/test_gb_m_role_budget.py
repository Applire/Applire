# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 (Sorbet gate blockers, WP-M): the `cv.role_budget` finding never offers a
bullet with a measured result as a plain drop while the role keeps a bullet without
a figure.

Stored corrector rounds (gb-del 2026-11-29, calls 63 and 171): the budget ranking
protects the only carriers of a claimable concept first, so the figure-free bullets
stayed and the strongest result bullet was the one candidate, "to merge or drop;
your call", beside the sentence "never ... a measured outcome". Both fresh CVs lost
their latency result. Across the stored logs, 141 over-budget rounds offered a
result bullet the profile holds while the role kept one without; 24 lost it.
Synthetic data.
"""
from __future__ import annotations

import sys
from pathlib import Path

_here = Path(__file__).parent
for p in (_here, _here.parent.parent / "backend"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import dataclasses  # noqa: E402

from test_e068_cv_pipeline_v2 import W1, W2, _budget, _by_check, _checks, _prose, _vault  # noqa: E402

RESULT = "Senkte die Rüstzeit der Linie 3 von 50 auf 20 Minuten."
SC = "Diente als Schnittstelle zu Einkauf und Supply Chain."
KVP = "Moderierte die KVP-Workshops der Montage."
LEAD = "Führte die Montage mit zwölf Mitarbeitenden."
OEE = "Steigerte die OEE der Montage von 61 % auf 73 %."
SCRAP = "Senkte die Ausschussquote von 4,1 % auf 2,3 %."
CREW = "Führte die Montage mit 38 Mitarbeitenden im Dreischichtbetrieb."

LABEL = "states a measured result"


def _row(concept):
    return {"concept": concept, "surface_forms": [concept], "status": "direct",
            "claimable": True, "fit_weight": 1.0, "sources": ["required"]}


def _text(bullets, cap=2, ledger=("Supply Chain", "KVP"), held=(RESULT, SC, KVP, LEAD, OEE, SCRAP, CREW)):
    vault = _vault()
    vault["work_experience"][0]["responsibilities"] = list(held)
    prose = _prose()
    prose["work"][0]["bullets"] = list(bullets)
    # production's budget carries the claimable concept groups the sole-carrier tier reads
    budget = dataclasses.replace(_budget(**{W1: cap, W2: 3}), claimable_concepts=tuple((c,) for c in ledger))
    findings = _by_check(_checks(
        prose, vault=vault, budget=budget,
        keyword_ledger=[_row(c) for c in ledger],
    ))
    return findings["cv.role_budget"].text


def test_a_result_bullet_offered_while_a_figure_free_bullet_remains_is_never_a_drop():
    text = _text([RESULT, SC, KVP])
    cands = text.split("Lowest-ranked by the budget ranking")[1]
    assert "Rüstzeit" in cands  # the ranking still names it: the sole carriers rank above it
    assert (f"(it {LABEL} and this role keeps a bullet without one — never drop it: merge a "
            "bullet without a figure into a related bullet, after that bullet's result, or "
            "drop the bullet without a figure that carries the least evidence)") in cands


def test_the_rule_says_which_bullet_goes_first():
    text = _text([RESULT, SC, KVP])
    assert ("drop the bullet with the least evidence — never a pinned fact, and never a bullet "
            "that states a measured result while one without such a result remains") in text
    assert "drop the weakest" not in text


def test_when_every_bullet_carries_a_figure_the_candidate_carries_no_result_label():
    text = _text([RESULT, OEE, SCRAP], ledger=())
    assert LABEL not in text.split("Lowest-ranked by the budget ranking")[1]


def test_a_figure_free_candidate_carries_no_result_label():
    text = _text([RESULT, OEE, LEAD], ledger=())
    cands = text.split("Lowest-ranked by the budget ranking")[1]
    assert "Montage mit zwölf" in cands and LABEL not in cands


def test_a_labelled_result_candidate_is_offered_after_the_plain_ones():
    text = _text([RESULT, SC, LEAD, KVP], cap=2, ledger=("Supply Chain", "KVP"))
    cands = text.split("Lowest-ranked by the budget ranking")[1]
    assert "Montage mit zwölf" in cands and "Rüstzeit" in cands
    assert cands.index("Montage mit zwölf") < cands.index("Rüstzeit")


def test_a_headcount_is_no_result_so_a_crew_bullet_is_a_bullet_without_one():
    # the ranking offers the result (the only carriers rank above it); the crew bullet
    # carries a number but no change, so it is a bullet without a result
    text = _text([RESULT, CREW, SC, KVP], cap=3, ledger=("Supply Chain", "KVP", "Dreischichtbetrieb"))
    cands = text.split("Lowest-ranked by the budget ranking")[1]
    assert "Rüstzeit" in cands and LABEL in cands


def test_a_crew_bullet_offered_is_not_labelled_a_result():
    # the only carrier stays, the crew bullet (a number, no change) is the candidate
    text = _text([OEE, CREW, SC], ledger=("Supply Chain",))
    cands = text.split("Lowest-ranked by the budget ranking")[1]
    assert "38 Mitarbeitenden" in cands and LABEL not in cands


def test_a_result_figure_the_profile_does_not_hold_is_not_protected():
    text = _text([RESULT, SC, KVP], held=(SC, KVP, LEAD, OEE))
    cands = text.split("Lowest-ranked by the budget ranking")[1]
    assert "Rüstzeit" in cands and LABEL not in cands

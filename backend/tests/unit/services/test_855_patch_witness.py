# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 seam — profile/reconcile/witness._extract_figures: a thin-space group is
one figure and the normaliser's reading is among the variants."""
from applire.services.profile.reconcile.witness import _extract_figures


def test_seam_witness_extract_figures_reads_the_value():
    occ = _extract_figures("Wir betreuen 1 350 000 Datensätze und 12,50 % Marge.")
    variants = set().union(*(o.variants for o in occ))
    assert "1350000" in variants
    assert "12.5" in variants

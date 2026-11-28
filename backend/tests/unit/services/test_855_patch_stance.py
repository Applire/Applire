# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 seam — profile/reconcile/stance._corpus_figure_set: the turn's figure in the
other notation grounds a story op's figure."""
from applire.services.profile.reconcile.stance import _corpus_figure_set, _figure_variants


def test_seam_stance_corpus_figure_set_reads_the_value():
    grounded = _corpus_figure_set("wir haben 40 000 kunden und 12,50 % marge")
    assert _figure_variants("40.000") & grounded
    assert _figure_variants("12.5") & grounded
    assert not (_figure_variants("41.000") & grounded)  # control

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 seam — profile/reconcile/attribution._value_sentence_by_number / _clause_anchor
read a scalar's number by VALUE through the one figure normaliser."""
from applire.services.profile.reconcile.attribution import _value_sentence_by_number


def test_seam_attribution_value_sentence_by_number_reads_the_value():
    sentences = ["Bei Weberit führe ich 1.200 Mitarbeitende.", "Bei Rasselstein war ich Schichtleiter."]
    assert _value_sentence_by_number("1200", sentences) == sentences[0]
    assert _value_sentence_by_number("1200", ["Bei Weberit führe ich 1 200 Mitarbeitende.", "x"]) is not None
    assert _value_sentence_by_number("1300", sentences) is None  # control

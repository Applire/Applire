# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 seam — profile/merge_values._norm_number IS canonical_number."""
from applire.services.profile.merge_values import value_in, values_differ


def test_seam_merge_values_values_differ_reads_the_value():
    assert not values_differ("12,50 € pro Stück", "12,5 € per unit")
    assert not values_differ("1 200 Mitarbeitende", "1,200 employees")
    assert values_differ("1.200 Mitarbeitende", "1.300 employees")  # control


def test_seam_merge_values_value_in_reads_the_value():
    assert value_in("40'000", "rund 40 000 Kunden")
    assert not value_in("0,125", "125 Kunden")  # a leading zero is a decimal

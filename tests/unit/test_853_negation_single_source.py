# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""RULING I-3 (founder, 2026-11-27, option A): the reconcile guards read
negation from ONE word set, ``reconcile/negation.NEGATORS``. The two earlier
call sites (``restatement``, ``skill_names``) held identical copies; they and the
#853/#854 guards now import it, and none of them defines a set of its own."""

from pathlib import Path

import pytest

from applire.services.profile.reconcile import (
    conflict_values,
    denial_grounding,
    negation,
    restatement,
    skill_names,
)

_GUARDS = [restatement, skill_names, denial_grounding, conflict_values]


def test_the_two_earlier_call_sites_import_the_one_set():
    assert restatement._NEGATORS is negation.NEGATORS
    assert skill_names._NEGATORS is negation.NEGATORS


@pytest.mark.parametrize("module", _GUARDS, ids=lambda m: m.__name__.rsplit(".", 1)[-1])
def test_no_guard_defines_a_negation_set_of_its_own(module):
    source = Path(module.__file__).read_text(encoding="utf-8")
    # A literal of its own would carry these words; the import carries none.
    for word in ('"niemals"', '"neither"', '"keinem"'):
        assert word not in source, f"{module.__name__} defines its own negation words ({word})"
    assert "negation import" in source, f"{module.__name__} does not import reconcile/negation"


def test_the_set_is_german_and_english():
    assert {"nicht", "kein", "nie", "ohne"} <= negation.NEGATORS
    assert {"not", "no", "never", "without"} <= negation.NEGATORS

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 seam — profile/severity._figures: a renotated figure is no contradiction."""
from applire.schemas.profile import Conflict
from applire.services.profile.severity import _figure_contradiction


def _c(a, b):
    return Conflict(section="work_experience", field="achievements", existing_value=a, incoming_value=b, source="t")


def test_seam_severity_figure_contradiction_reads_the_value():
    assert not _figure_contradiction(_c("Served 40,000 users", "Bediente 40.000 Nutzer"))
    assert not _figure_contradiction(_c("Senkte Kosten um 12,50 %", "Cut costs by 12.5 %"))
    assert _figure_contradiction(_c("Served 40,000 users", "Bediente 41.000 Nutzer"))  # control

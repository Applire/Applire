# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 seam — cv_v2.vault_sentence_restated: a bullet carrying the vault
sentence's figures in another notation restates it."""
from applire.services.cv_v2 import vault_sentence_restated


def test_seam_cv_v2_vault_sentence_restated_reads_the_value():
    vault = "Processed about 200,000 invoices a month at 99.90 % accuracy."
    assert vault_sentence_restated(vault, ["Verarbeitung von rund 200.000 Rechnungen monatlich mit 99,9 % Genauigkeit."])
    assert not vault_sentence_restated(vault, ["Verarbeitung von rund 300.000 Belegen."])  # control

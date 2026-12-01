# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 delivery finding 1: an interview answer "designed and ran the pipeline:
…, about 1.2M events a day over 6 topics, …" was stored as the work plus a
separate bare "Processed about 1.2M events a day." — the figure lost its work and
every document that rejoined them was held as a moved figure. The unit rule of
the reconcile prompt now covers a figure for the work's size, volume or reach,
also after a colon or a comma, not only its result. Measured on the captured
call (Luna 0/5 -> 4/5 kept whole); this pins the shipped wording."""
from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT as S


def _rule() -> str:
    start = S.index("ONE ACHIEVEMENT IS ONE ITEM")
    return " ".join(S[start:S.index("A bullet is a CV line", start)].split())


def test_the_unit_rule_keeps_a_size_or_volume_figure_with_its_work():
    rule = _rule()
    assert "a piece of work AND what it brought is ONE bullet, kept whole" in rule
    assert "or a figure for its size, volume or reach" in rule
    assert "also in a clause after a colon or a comma" in rule
    assert "Never a bullet of the work plus a separate bare result or figure" in rule


def test_the_unit_rule_keeps_a_result_without_a_figure_with_its_work():
    """Delivery nit: "…angebunden; Auftragsdaten und Befunde fließen seitdem ohne
    manuelle Doppelerfassung" was stored as the work plus a bare outcome, and the
    no-figure switch then noted the outcome as a work (LIMS/MES 1/3 -> 3/3 whole)."""
    rule = _rule()
    assert "its result, with or without a figure" in rule
    assert '"Orders now flow without re-keying."' in rule


def test_the_unit_rule_still_keeps_a_result_with_its_work_and_never_joins_two_statements():
    rule = _rule()
    assert "dadurch sank die Fehlerquote von 3 auf 1 %" in rule
    assert "A result or figure in ANOTHER sentence is another statement" in rule
    assert "never join two separate statements into one" in rule

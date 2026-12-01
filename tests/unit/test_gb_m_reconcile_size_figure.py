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
    # Wave-3 rewrite (Sorbet security-and-gate-2): rule 5's paragraph.
    start = S.index("A piece of work and what it brought")
    return " ".join(S[start:S.index("6. WHAT A SKILL IS", start)].split())


def test_the_unit_rule_keeps_a_size_or_volume_figure_with_its_work():
    rule = _rule()
    assert "A piece of work and what it brought are ONE bullet, kept whole" in rule
    assert "or a figure for its size, volume or reach" in rule
    assert "also when the person says it after a colon or a comma" in rule
    assert "Never a bullet of the work plus a bullet of the bare result" in rule
    assert "with only a size or volume it stays a responsibility" in rule


def test_the_unit_rule_keeps_a_result_without_a_figure_with_its_work():
    """Delivery nit: "…angebunden; Auftragsdaten und Befunde fließen seitdem ohne
    manuelle Doppelerfassung" was stored as the work plus a bare outcome, and the
    no-figure switch then noted the outcome as a work (LIMS/MES 1/3 -> 3/3 whole)."""
    rule = _rule()
    assert "its result with or without a figure" in rule


def test_the_unit_rule_still_keeps_a_result_with_its_work_and_never_joins_two_statements():
    """Changed in wave 3 (Sorbet security-and-gate-2, prep contradiction 1,
    resolved with GB-31 as the bar): the old text both joined "a result in a
    clause" and split "a result in ANOTHER sentence", and the pronoun case
    ("It processes about 1.2M a day") sat between them. Now: a result in the
    next sentence about the SAME work joins; a result may share a bullet with
    work of the same role or project; a cause is written only where the person
    said one; results of different works stay separate. Measured on v7 (n = 3):
    the pronoun size sentence whole 3/3; another work's result in the next
    sentence never joined 3/3."""
    rule = _rule()
    assert "or in the next sentence about the same work" in rule
    assert "write a cause (\"dadurch\", \"so that\", \"which cut\") only where the person said one" in rule
    assert "Results of different pieces of work are separate bullets" in rule

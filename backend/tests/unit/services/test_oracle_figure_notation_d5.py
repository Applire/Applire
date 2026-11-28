# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 follow-up (adversarial pass D5) — the notation cases left after the
one figure normaliser.

1. ASCII-space digit grouping ("40 000 Kunden", DIN 5008): read as ONE number
   when the group is followed by a unit, a word or the end of the sentence; a
   phone number or a group followed by another number stays apart.
2. A duration range states its unit once ("von 45 auf 8 Min", "from 45 to 8
   minutes"): the unit is distributed onto the range start, as #412 does for
   percent — and the Vault keeps the bare reading too (one-sided widening).
"""
import pytest

from applire.services.oracle.matchers.figures import extract_figures, normalise_figure_text
from applire.services.oracle.matchers.grounding import match_figures
from applire.services.oracle.matchers.vault import build_vault_index


def _vals(text):
    return sorted((f.kind, f.value) for f in extract_figures(text))


def _index(text):
    return build_vault_index({
        "personal_info": {"name": "Stefan Brandt"},
        "work_experience": [{
            "id": "w1", "company": "Finleap Build GmbH", "role": "Platform Engineer",
            "start_date": "2019-01", "end_date": None, "responsibilities": [text],
        }],
    })


def _backed(doc, vault):
    return not match_figures(extract_figures(doc), _index(vault)).unmatched


# ── 1. ASCII-space grouping ───────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("rund 40 000 Kunden", [("number", "40000")]),
    ("ein Budget von 40 000 €", [("currency", "40000")]),
    ("2 300 Kunden", [("number", "2300")]),
    ("+40 000 Nutzer im Jahr", [("number", "40000")]),  # a gain, not a phone
    ("die Nutzerzahl stieg auf 40 000.", [("number", "40000")]),
    ("auf 40 000, dann auf 60 000", [("number", "40000"), ("number", "60000")]),
    ("40 000", [("number", "40000")]),
    ("40 000 000 Datensätze", [("number", "40000000")]),
    ("1 234,5 Tonnen", [("number", "1234.5")]),
    ("von 8 000 auf 12 000 Nutzer", [("number", "12000"), ("number", "8000")]),
])
def test_an_ascii_space_group_before_a_word_unit_or_sentence_end_is_one_number(text, expected):
    assert _vals(text) == expected


@pytest.mark.parametrize("text", [
    "+49 261 0000000",          # phone: "+" before, digits after
    "Tel. 089 123 456 erreichbar",  # a group never starts with 0
    "Werte 10 200 7 und 9",     # another number follows the group
    "seit 2019 300 Kunden",     # a four-digit run is no group head
    "40 00 Kunden",             # two digits are no group
])
def test_an_ascii_space_that_is_not_a_group_stays_apart(text):
    norm = normalise_figure_text(text)
    assert norm == text


def test_ascii_space_group_is_backed_both_ways_and_no_longer_backed_by_its_head():
    assert _backed("rund 40.000 Kunden", "betreute rund 40 000 Kunden")
    assert _backed("rund 40 000 Kunden", "served about 40,000 customers")
    # the false green the pass found: "40 000" read as 40, backed by a Vault "40"
    assert not _backed("rund 40 000 Kunden", "betreute 40 Kunden")


# ── 2. a duration range with its unit stated once ─────────────────────────

@pytest.mark.parametrize("text", [
    "von 45 auf 8 Min",
    "von 45 auf 8 Min.",
    "von 45 auf 8 Minuten",
    "from 45 to 8 minutes",
    "zwischen 45 und 8 min",
])
def test_a_duration_range_start_carries_the_trailing_unit(text):
    assert _vals(text) == [("duration", "2700000"), ("duration", "480000")]


@pytest.mark.parametrize("doc, vault", [
    ("von 45 auf 8 Min", "cut deploy time from 45 min to 8 min"),
    ("von 45 Minuten auf 8 Minuten", "Deploy time went from 45 to 8 minutes"),
    ("from 45 to 8 minutes", "from 45 to 8 minutes"),
    ("die Deployment-Zeit sank von 45 auf 8 Minuten", "Deploy time went from 45 to 8 minutes"),
    ("45 Deployments", "Deploy time went from 45 to 8 minutes"),  # Vault keeps the bare reading
])
def test_a_duration_range_is_backed_whichever_side_repeats_the_unit(doc, vault):
    assert _backed(doc, vault)


def test_a_duration_range_control_an_invented_start_is_unbacked():
    assert not _backed("von 50 auf 8 Min", "Deploy time went from 45 to 8 minutes")


def test_a_year_never_receives_a_distributed_duration_unit():
    assert ("year", "2020") in _vals("von 2020 auf 8 Std.")

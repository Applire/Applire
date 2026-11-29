# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 — a backed figure is not removed for its notation.

Delivery runs 1 and 2 (Daniel 7, German CV from an English Vault): the CV said
"von 1,8 s auf 240 ms", the Vault "from 1.8s to 240ms". The time unit "s" was
read only when ATTACHED to the number, so "1,8 s" became a bare number 1.8 that
no duration in the Vault could back — "No vault evidence for figure(s): 1,8" —
and the take-out removed the person's strongest true figure from 3 of 3 German
CVs while the letter ("1,8 Sekunden") kept it.

Ruled shape: figures compared in a normalised form — comma = point as decimal
mark, thin / narrow / no-break spaces ignored, units compared after
normalisation. ONE normaliser (``normalise_figure_text`` + ``canonical_number``)
feeds every extractor.
"""
import pytest

from applire.services.oracle.matchers.figures import (
    canonical_number,
    extract_figures,
    normalise_figure_text,
)
from applire.services.oracle.matchers.grounding import match_figures
from applire.services.oracle.matchers.vault import build_vault_index

NBSP, NNBSP, THIN, FIGSP = " ", " ", " ", " "


def _vals(text):
    return [(f.kind, f.value) for f in extract_figures(text)]


def _index(text):
    return build_vault_index({
        "personal_info": {"name": "Daniel Kovač"},
        "work_experience": [{
            "id": "w1", "company": "Cargonaut Logistics GmbH", "role": "Backend Engineer",
            "start_date": "2019-01", "end_date": None, "responsibilities": [text],
        }],
    })


VAULT = "Redesigned the pricing data model and cut p95 latency of quote calculation from 1.8s to 240ms."


# ── acceptance (Bug body) ─────────────────────────────────────────────────

@pytest.mark.parametrize("doc", [
    "senkte die p95-Latenz von 1,8 s auf 240 ms",
    "von 1,8s auf 240ms",
    "from 1.8 s to 240 ms",
    f"von 1,8{NBSP}s auf 240{NBSP}ms",
    f"von 1,8{NNBSP}s auf 240{NNBSP}ms",
    f"von 1,8{THIN}s auf 240{THIN}ms",
    "von 1,8 Sekunden auf 240 Millisekunden",
    "von 1,8 Sek. auf 240 ms",
])
def test_daniel7_latency_figure_is_backed_in_every_notation(doc):
    result = match_figures(extract_figures(doc), _index(VAULT))
    assert not result.unmatched, result.unmatched
    assert {f.value for f, _ in result.matched} == {"1800", "240"}


@pytest.mark.parametrize("a, b", [("1,8 s", "1.8s"), ("1,8 s", "1.8 s"), ("1.8s", "1,8 s")])
def test_decimal_comma_and_point_with_unit_are_one_figure(a, b):
    assert _vals(a) == _vals(b) == [("duration", "1800")]


def test_seconds_never_match_milliseconds_of_the_same_digits():
    result = match_figures(extract_figures("1,8 s"), _index("Latency 1.8 ms at p50."))
    assert [f.raw for f in result.unmatched] == ["1,8 s"]


@pytest.mark.parametrize("space", [" ", NBSP, NNBSP, THIN, FIGSP, ""])
def test_a_space_between_number_and_unit_does_not_change_the_reading(space):
    assert _vals(f"1,8{space}s") == [("duration", "1800")]
    assert _vals(f"87{space}%") == [("percent", "87")]
    assert _vals(f"1,2{space}Mio.{space}€") == [("currency", "1200000")]


def test_an_invented_figure_is_still_unbacked():
    """Control: a figure not in the Vault in any form stays a red flag."""
    result = match_figures(extract_figures("senkte die Latenz von 2,5 s auf 240 ms"), _index(VAULT))
    assert [f.raw for f in result.unmatched] == ["2,5 s"]


def test_raw_is_the_document_text_as_written():
    """The report and the take-out locate the figure by ``raw``: it must be the
    substring of the ORIGINAL text, typographic spaces and all."""
    text = f"rund 40{NNBSP}000 Kunden und 1,8{NBSP}s"
    raws = [f.raw for f in extract_figures(text)]
    assert f"1,8{NBSP}s" in raws and f"40{NNBSP}000" in raws
    for raw in raws:
        assert raw in text


# ── thousands separators in both conventions ──────────────────────────────

@pytest.mark.parametrize("written, value", [
    ("40.000", "40000"), ("40,000", "40000"),
    (f"40{NNBSP}000", "40000"), (f"40{THIN}000", "40000"), (f"40{NBSP}000", "40000"),
    ("40'000", "40000"), ("40’000", "40000"),
    ("1.234.567", "1234567"), ("1,234,567", "1234567"),
    ("1.234,5", "1234.5"), ("1,234.5", "1234.5"), (f"1{NNBSP}234,5", "1234.5"),
    ("12,50", "12.5"), ("12.50", "12.5"), ("99,0", "99"),
    ("0,125", "0.125"),
])
def test_canonical_number_both_conventions(written, value):
    assert canonical_number(normalise_figure_text(written)) == value


def test_the_single_separator_three_digit_form_is_a_thousands_grouping():
    """The "1.800" / "1,800" trap. Rule: one separator followed by exactly three
    digits groups thousands in BOTH conventions (DE "1.800", EN "1,800"); the
    captured corpus (9 dumps, 64 LLM logs) carries 0 three-decimal uses. A
    leading zero ("0,125") is always a decimal."""
    assert _vals("1.800 Nutzer") == _vals("1,800 users") == [("number", "1800")]
    assert _vals("1.800 ms") == _vals("1,800 ms") == [("duration", "1800")]


def test_a_plain_ascii_space_groups_only_before_a_word_unit_or_sentence_end():
    """D5 (2026-11-28) replaced "a plain ASCII space never groups": it groups in
    the narrow DIN 5008 shape (``test_oracle_figure_notation_d5.py``); when
    another number follows, the digits keep their separate readings."""
    assert _vals("12 345 Kunden") == [("number", "12345")]
    assert _vals("12 345 7 und 9") == [("number", "12"), ("number", "345")]


def test_normalise_keeps_length_so_spans_map_back():
    text = f"1{NNBSP}800,5 € und 1,8{THIN}s und 40'000"
    assert len(normalise_figure_text(text)) == len(text)


# ── traps that must stay as they are ──────────────────────────────────────

@pytest.mark.parametrize("text", [
    "the 1990 s", "10 s of thousands", "the 1990s", "10s of thousands",
])
def test_detached_s_traps_are_no_duration(text):
    assert not [k for k, _ in _vals(text) if k == "duration"], _vals(text)


@pytest.mark.parametrize("text, expected", [
    ("Industrie 4.0", [("number", "4")]),  # #471 unchanged: not this code path
    ("ISO 15189", []),
    ("ISO 9001:2015", []),
])
def test_version_labels_and_identifiers_unchanged(text, expected):
    assert _vals(text) == expected


# ── MD-GB1 (F-2 = A): the rule pinned in each direction ───────────────────

def test_md_gb1_three_digits_after_one_mark_group_thousands_even_with_a_magnitude():
    """Direction 1 — the known cost of the rule, pinned so it cannot change
    silently: a German "1,125 Mio. €" (meaning 1.125 Mio.) is read as 1125 Mio.
    The captured corpus holds 0 such figures (collector line, f/collector-lines.md)."""
    assert _vals("1,125 Mio. €") == [("currency", "1125000000")]
    assert _vals("1.125 Mio. €") == [("currency", "1125000000")]


def test_md_gb1_a_leading_zero_or_a_non_three_digit_tail_is_a_decimal():
    """Direction 2 — everything else after a single mark is a decimal."""
    assert _vals("0,125 s") == [("duration", "125")]
    assert _vals("1,25 Mio. €") == [("currency", "1250000")]
    assert _vals("1.2500 Mio. €") == [("currency", "1250000")]


def test_one_implementation_the_oracle_reexports_the_leaf_normaliser():
    """ADR-066: the Oracle and the profile write path read figures through the
    SAME functions; the leaf module exists so the write path need not import
    the Oracle."""
    from applire.services.oracle.matchers import figures
    from applire.utils import figure_notation

    assert figures.canonical_number is figure_notation.canonical_number
    assert figures.normalise_figure_text is figure_notation.normalise_figure_text
    assert figures.NUMBER_TOKEN_PATTERN == figure_notation.NUMBER_TOKEN_PATTERN

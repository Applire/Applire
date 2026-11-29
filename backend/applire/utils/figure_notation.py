# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 — THE figure normaliser (ADR-066: one implementation per capability).

A leaf module (``re`` only) so that every reader of a figure can import it:
the Oracle (``services/oracle/matchers/figures.py`` re-exports it and feeds
every extraction pass through it), the delivery edits, the letter figure
guard, the duplicate-bullet pair check, the cross-document weight — and the
profile write path, which must not import the Oracle (the Oracle reads the
write path's output, never the reverse; ``profile/reconcile/witness.py``).
"""
from __future__ import annotations

import re

__all__ = [
    "GROUPED_NUMBER_PATTERN",
    "NUMBER_TOKEN_PATTERN",
    "canonical_number",
    "normalise_figure_text",
]

#: A grouped number: ONE grouping character per number, optionally a decimal
#: tail of the OTHER mark ("1.234.567", "1,234,567", "1.234,5", "1,234.5").
GROUPED_NUMBER_PATTERN = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?"
#: ONE number token as written ("1.234,5", "40,000", "1,8", "240"), for the
#: comparisons that need every digit run, not a typed figure. Read it on
#: :func:`normalise_figure_text` output, resolve it with :func:`canonical_number`.
NUMBER_TOKEN_PATTERN = r"(?:" + GROUPED_NUMBER_PATTERN + r"|\d+(?:[.,]\d+)?)"
_GROUPED_RE = re.compile(r"^\d{1,3}(?:[.,]\d{3})+$")

# Delivery runs 1+2, Daniel 7: the German CV wrote "von 1,8 s auf 240 ms", the
# Vault "from 1.8s to 240ms". "s" counted as a unit only when ATTACHED, so the
# CV's figure became a bare number 1.8 that no duration in the Vault could back
# ("No vault evidence for figure(s): 1,8") and the take-out removed the
# person's strongest true figure from 3 of 3 German CVs. Ruled shape: figures
# are compared in a normalised form — comma and point are one decimal mark,
# thin / narrow / no-break spaces are ignored, units are compared after
# normalisation (the unit conversion itself is N-1 / RULING E-1, in
# ``services/oracle/matchers/figures.py``).
#
# Two functions, used by every extractor in this module and by every private
# figure comparison outside it (delivery edits, the letter figure guard, the
# duplicate-bullet pair check, the cross-document weight):
#
# * :func:`normalise_figure_text` — the TEXT: typographic spaces become ASCII
#   spaces, and a typographic space or apostrophe that joins digit groups
#   ("40 000", "40'000" — Swiss) becomes a grouping mark. Length-preserving,
#   so a span found on the normalised text slices the original (``raw`` stays
#   what the document says; the take-out locates the figure by it).
# * :func:`canonical_number` — ONE number token: separators resolved, decimal
#   point, trailing zeros dropped ("12,50" == "12.5").
#
# The decimal/thousands rule (the "1.800" vs "1,800" trap; F-2): a number
# carrying BOTH marks has its decimal mark LAST ("1.234,5" == "1,234.5");
# one mark repeated groups thousands ("1.234.567"); a SINGLE mark followed by
# exactly three digits groups thousands in both conventions (DE "1.800" ==
# EN "1,800" == 1800) unless the integer part is 0 ("0,125" is a decimal);
# any other single mark is the decimal mark. Measured 2026-11-27 on the
# captured corpus (9 DB dumps, 2528 stored claims; 64 LLM logs): every
# single-mark three-digit figure followed its language's grouping convention
# ("200.000 Rechnungen", "200,000 invoices"); 0 three-decimal uses.
# A plain ASCII space groups digits only in the narrow DIN 5008 shape (D5,
# adversarial pass 2026-11-28): a head of one to three digits that does not
# start with 0 and does not follow a digit or a mark, then ONE space and
# exactly three digits (repeated), then a word, a unit or the end of the
# sentence ("40 000 Kunden", "40 000 €", "+40 000 Nutzer", "von 8 000 auf
# 12 000 Nutzer", "stieg auf 40 000."). When another number follows, the
# digits stay apart ("Werte 10 200 7"), and a phone number never joins
# ("+49 261 0000000": digits follow; "089 123 456": a group never starts
# with 0). Before, "40 000 Kunden" read as 40 and a Vault "40" backed
# it. Measured on the captured corpus (27,460 Vault strings, 4,488 document
# strings, 2,528 stored claims, 17,524 LLM responses): an unrestricted
# space-group shape hits 15 contexts, all phone numbers; this shape hits 0.
#
# ADR-062 classification: FACT — the characters of one number token and the
# token adjacent to it; no reading of the surrounding prose.
_TYPO_SPACES = "\u00a0\u2007\u2009\u200a\u202f"
_TYPO_SPACE_TABLE = str.maketrans({c: " " for c in _TYPO_SPACES})
_SPACE_GROUP_RE = re.compile(
    r"(?<![\d.,])\d{1,3}(?:[" + _TYPO_SPACES + r"'’]\d{3})+(?![\d])(?P<tail>[.,]\d+)?"
)
_SPACE_GROUP_JOINT_RE = re.compile(r"[" + _TYPO_SPACES + r"'’]")
_ASCII_GROUP_RE = re.compile(
    r"(?<![\d.,])(?<!\d )(?!0)\d{1,3}(?: \d{3})+(?![\d])(?P<tail>[.,]\d+)?"
    r"(?=\s?(?:[^\W\d_]|[€$£%])|[.,;:!?)]?(?:\s+[^\d\s]|\s*$))"
)


def normalise_figure_text(text: str) -> str:
    """``text`` with figure notation normalised, SAME LENGTH as ``text``.

    "40 000" → "40,000", "1 234,5" → "1.234,5", "40'000" → "40,000",
    "40 000 Kunden" (ASCII space, a word after it) → "40,000 Kunden",
    "1,8 s" → "1,8 s"; everything else unchanged. See the block comment.
    """
    if not text:
        return text or ""

    def _group(m: re.Match) -> str:
        tail = m.group("tail") or ""
        mark = "." if tail.startswith(",") else ","
        body = m.group(0)[: len(m.group(0)) - len(tail)]
        return _SPACE_GROUP_JOINT_RE.sub(mark, body) + tail

    def _ascii_group(m: re.Match) -> str:
        tail = m.group("tail") or ""
        mark = "." if tail.startswith(",") else ","
        body = m.group(0)[: len(m.group(0)) - len(tail)]
        return body.replace(" ", mark) + tail

    text = _SPACE_GROUP_RE.sub(_group, text).translate(_TYPO_SPACE_TABLE)
    return _ASCII_GROUP_RE.sub(_ascii_group, text)


def canonical_number(s: str) -> str:
    """One number token in canonical form: '1.000'/'1,000' → '1000';
    '12,5' → '12.5'; '1.234,5' → '1234.5'; '12,50' → '12.5'; '0,125' → '0.125'.

    THE resolution of decimal and thousands marks (#855, rule in the block
    comment above). Expects a token already passed through
    :func:`normalise_figure_text` when it came from typographic text.
    """
    s = s.strip()
    if "." in s and "," in s:
        decimal = "," if s.rfind(",") > s.rfind(".") else "."
        group = "." if decimal == "," else ","
        s = s.replace(group, "").replace(decimal, ".")
    elif _GROUPED_RE.match(s) and not s.startswith("0"):
        return re.sub(r"[.,]", "", s)
    else:
        s = s.replace(",", ".")
    if "." in s:
        s = s.rstrip("0").rstrip(".") or "0"
    return s

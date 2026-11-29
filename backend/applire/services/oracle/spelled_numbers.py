# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spelled-out numbers in German and English, read as their value.

The Oracle's code-first number check (``audit._number_tokens``) runs before a
judge sees a sentence: every number a claim states must be in the units it is
offered. A number word the reader cannot read is no token at all, so the check
must read every form a CV or letter uses: cardinals 0 to 999 999 — team sizes,
sites, beds, users, years — which covers every count in the captured documents
(the largest written out is a few thousand); "Millionen"/"million" stays the
figure extractor's (it carries a unit). English is a run of words ("twenty-five",
"one hundred and twenty"), German one compound word ("fünfundzwanzig",
"zweihundertfünfzig"). A bare "one" / "a" / "ein" / "eins" is never a number (it
is an article far more often than a count). The vague plurals "hundreds" /
"Hunderte", "thousands" / "Tausende", "dozens" / "Dutzende" are read as an
order of magnitude (``~100``, ``~1000``, ``~12``), the same in both languages.
"""

from __future__ import annotations

import re

_EN_UNIT = {
    "zero": 0, "one": 1, "a": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9,
}
_EN_TEEN = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_EN_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}
_EN_SCALE = {"hundred": 100, "thousand": 1000}
_EN_WORD = "|".join(sorted({*_EN_UNIT, *_EN_TEEN, *_EN_TENS, *_EN_SCALE}, key=len, reverse=True))
_EN_RUN = re.compile(
    rf"(?<!\w)(?:{_EN_WORD})(?:(?:[ \t-]+|[ \t]+and[ \t]+)(?:{_EN_WORD}))*(?!\w)", re.IGNORECASE
)
_EN_SPLIT = re.compile(r"[ \t-]+")

_DE_UNIT = {
    "ein": 1, "eins": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7,
    "acht": 8, "neun": 9,
}
_DE_TEEN = {
    "zehn": 10, "elf": 11, "zwölf": 12, "dreizehn": 13, "vierzehn": 14, "fünfzehn": 15,
    "sechzehn": 16, "siebzehn": 17, "achtzehn": 18, "neunzehn": 19,
}
_DE_TENS = {
    "zwanzig": 20, "dreißig": 30, "dreissig": 30, "vierzig": 40, "fünfzig": 50, "sechzig": 60,
    "siebzig": 70, "achtzig": 80, "neunzig": 90,
}
_DE_WORD = re.compile(r"(?<!\w)[a-zäöüß]+(?!\w)", re.IGNORECASE)
_NOT_A_COUNT = frozenset({"a", "one", "ein", "eins"})

_VAGUE = {
    "hundreds": "~100", "hunderte": "~100", "hunderten": "~100",
    "thousands": "~1000", "tausende": "~1000", "tausenden": "~1000",
    "dozens": "~12", "dutzende": "~12", "dutzenden": "~12",
}
_VAGUE_RE = re.compile(r"(?<![\w-])(" + "|".join(_VAGUE) + r")(?![\w-])", re.IGNORECASE)


def _en_values(words: list[str]) -> list[int]:
    """The numbers one run of English number words states ("five six" is two)."""
    out: list[int] = []
    total = cur = 0
    last = None  # "u" unit, "t" teen, "T" tens, "h" hundred, "k" thousand
    allowed = {None: "utThk", "u": "hk", "t": "hk", "T": "uhk", "h": "utTk", "k": "utTh"}
    started: list[str] = []
    for w in words:
        if w == "and":
            continue
        kind, v = (
            ("u", _EN_UNIT[w]) if w in _EN_UNIT else ("t", _EN_TEEN[w]) if w in _EN_TEEN
            else ("T", _EN_TENS[w]) if w in _EN_TENS else ("h" if w == "hundred" else "k", _EN_SCALE[w])
        )
        if kind not in allowed[last] or (last == "T" and kind == "u" and w == "a"):
            if started and started != ["_article"]:
                out.append(total + cur)
            total = cur = 0
            started = []
            last = None
        if kind in "utT":
            cur += v
        elif kind == "h":
            cur = (cur or 1) * 100
        else:
            total += (cur or 1) * 1000
            cur = 0
        started.append(w)
        last = kind
        if len(started) == 1 and w in _NOT_A_COUNT:
            started = ["_article"]
    if started and started != ["_article"]:
        out.append(total + cur)
    return out


def _de_below100(s: str) -> int | None:
    if s in _DE_UNIT:
        return _DE_UNIT[s]
    if s in _DE_TEEN:
        return _DE_TEEN[s]
    if s in _DE_TENS:
        return _DE_TENS[s]
    if "und" in s:
        unit, _, tens = s.partition("und")
        if unit in _DE_UNIT and unit != "eins" and tens in _DE_TENS:
            return _DE_UNIT[unit] + _DE_TENS[tens]
    return None


def _de_below1000(s: str) -> int | None:
    if "hundert" not in s:
        return _de_below100(s)
    head, _, rest = s.partition("hundert")
    if head and (head not in _DE_UNIT or head == "eins"):
        return None
    rest = rest[3:] if rest.startswith("und") else rest
    low = _de_below100(rest) if rest else 0
    return None if low is None else (_DE_UNIT[head] if head else 1) * 100 + low


def _de_value(word: str) -> int | None:
    s = word.casefold()
    if s in _NOT_A_COUNT:
        return None
    if "tausend" not in s:
        return _de_below1000(s)
    head, _, rest = s.partition("tausend")
    mult = _de_below1000(head) if head else 1
    low = _de_below1000(rest) if rest else 0
    return None if mult is None or low is None else mult * 1000 + low


def fold_spelled_numbers(text: str) -> str:
    """``text`` with every spelled-out cardinal replaced by its digits (vague
    plurals are left as words; ``vague_number_tokens`` reads them)."""
    text = text or ""
    spans: list[tuple[int, int, str]] = []
    for m in _EN_RUN.finditer(text):
        values = _en_values([w.casefold() for w in _EN_SPLIT.split(m.group(0)) if w])
        if values:
            spans.append((m.start(), m.end(), " ".join(str(v) for v in values)))
    taken = [(a, b) for a, b, _ in spans]
    for m in _DE_WORD.finditer(text):
        if any(a <= m.start() < b for a, b in taken):
            continue
        v = _de_value(m.group(0))
        if v is not None:
            spans.append((m.start(), m.end(), str(v)))
    for a, b, rep in sorted(spans, reverse=True):
        text = text[:a] + rep + text[b:]
    return text


def vague_number_tokens(text: str) -> set[str]:
    """``~100`` / ``~1000`` / ``~12`` for each vague plural the text states."""
    return {_VAGUE[m.group(1).casefold()] for m in _VAGUE_RE.finditer(text or "")}

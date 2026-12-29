# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Columns on a PDF page, read one after the other.

Many CV templates are set row by row. Read in that order, two neighbours run together: a
certificate in the left column gets the issuer and the year of the one in the right column, and
nobody downstream can tell. A page is only touched where that happens. Dates next to jobs are
rows of a table and stay rows.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

import pypdfium2 as pdfium

GAP = 14.0  # points of white between two cells; a tab after a date is narrower
_DATE = re.compile(
    r"(?:\W|\d|seit|bis|ab|heute|now|today|present|since|to|"
    r"(?:jan|feb|m[aä]r|apr|ma[iy]|jun|jul|aug|sep|o[ck]t|nov|de[cz])[a-zä]*)+",
    re.IGNORECASE,
)


@dataclass
class Cell:
    left: float
    bottom: float
    right: float
    top: float
    text: str


Row = list[Cell]


def page_text(page: pdfium.PdfPage) -> str:
    """The text of a page as it is meant to be read."""
    textpage = page.get_textpage()
    plain = textpage.get_text_bounded()
    lines, moved = _read(_rows(_cells(textpage)))
    text = "\n".join(lines)
    # If anything got lost on the way, the plain order is the safer one.
    return text if moved and _letters(text) == _letters(plain) else plain


def _cells(textpage: pdfium.PdfTextPage) -> list[Cell]:
    """Letters that follow each other on one line without much white in between."""
    cells: list[Cell] = []
    space = ""
    for index in range(textpage.count_chars()):
        letter = textpage.get_text_range(index, 1)
        if not letter.strip():
            space = " "
            continue
        new = Cell(*textpage.get_charbox(index, loose=True), letter)
        last = cells[-1] if cells else None
        if last and _level(last, new) and -GAP < new.left - last.right < GAP:
            last.right, last.text = max(last.right, new.right), last.text + space + letter
        else:
            cells.append(new)
        space = ""
    return cells


def _letters(text: str) -> Counter[str]:
    return Counter(c for c in text if c.isalnum())


def _rows(cells: list[Cell]) -> list[Row]:
    """Cells that follow each other in the file and stand on one line."""
    rows: list[Row] = []
    for cell in cells:
        if rows and _level(rows[-1][-1], cell):
            rows[-1].append(cell)
        else:
            rows.append([cell])
    return [sorted(row, key=lambda c: c.left) for row in rows]


def _level(a: Cell, b: Cell) -> bool:
    shared = min(a.top, b.top) - max(a.bottom, b.bottom)
    return shared > 0.5 * min(a.top - a.bottom, b.top - b.bottom)


def _read(rows: list[Row]) -> tuple[list[str], bool]:
    lines: list[str] = []
    moved = False
    at = 0
    while at < len(rows):
        end, gutter = _block(rows, at)
        block = rows[at:end]
        if len(block) > 1 and _are_columns(block, gutter):
            for side in _sides(block, gutter):
                lines += ["", *_read(side)[0]]
            lines.append("")
            moved = True
            at = end
        else:
            pause = at and _pitch(rows[at - 1], rows[at]) > 1.35 * _usual(rows)
            lines += [""] * bool(pause) + [" ".join(c.text for c in rows[at])]
            at += 1
    return lines, moved


def _block(rows: list[Row], start: int) -> tuple[int, float]:
    """How far down the same strip of white runs, and where it is."""
    strips = [(a.right, b.left) for a, b in pairwise(rows[start])]
    end = start
    for row in rows[start:]:
        left = [s for strip in strips for s in _white(strip, row)]
        if not left:
            break
        strips, end = left, end + 1
    if not strips:
        return start + 1, 0
    widest = max(strips, key=lambda s: s[1] - s[0])
    gutter = sum(widest) / 2
    # A single line at the end belongs to a column only if it follows closely, or it is the
    # heading of what comes next.
    usual = _usual(rows[start:end])
    last = max(i for i in range(start, end) if _two_sided(rows[i], gutter))
    keep = last
    while keep + 1 < end and _pitch(rows[keep], rows[keep + 1]) <= 1.5 * usual:
        keep += 1
    return keep + 1, gutter


def _white(strip: tuple[float, float], row: Row) -> Iterator[tuple[float, float]]:
    """What is left of a strip of white when this row is laid over it."""
    edges = [(0.0, 0.0), *((c.left, c.right) for c in row), (1e6, 1e6)]
    for (_, right), (left, _) in pairwise(edges):
        low, high = max(strip[0], right), min(strip[1], left)
        if high - low >= GAP:
            yield low, high


def _two_sided(row: Row, gutter: float) -> bool:
    return row[0].left < gutter < row[-1].left


def _sides(block: list[Row], gutter: float) -> tuple[list[Row], list[Row]]:
    left = [[c for c in row if c.left < gutter] for row in block]
    right = [[c for c in row if c.left >= gutter] for row in block]
    return [r for r in left if r], [r for r in right if r]


def _pitch(above: Row, below: Row) -> float:
    return above[0].top - below[0].top


def _usual(rows: list[Row]) -> float:
    steps = [p for a, b in pairwise(rows) if (p := _pitch(a, b)) > 0]
    return median(steps) if steps else 0.0


def _are_columns(block: list[Row], gutter: float) -> bool:
    """Two texts side by side, or a table whose rows belong together?"""
    both = [row for row in block if _two_sided(row, gutter)]
    if len(both) < 2:
        return False
    sides = _sides(both, gutter)
    dated = [
        sum(any(_DATE.fullmatch(c.text) for c in row) for row in side) >= len(side) / 3
        for side in sides
    ]
    if dated[0] != dated[1]:
        return False
    alone = {row[0].left < gutter for row in block if row not in both}
    if len(alone) == 2:  # lines without a neighbour on either side: nobody sets a table like that
        return True
    return all(median(len(" ".join(c.text for c in row)) for row in side) >= 12 for side in sides)

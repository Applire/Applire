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

"""The document facts the rules read (ADR-104 cl. 3), built ONCE per generation.

Only document-level values live here. Per-round measurements (body words, render
pages, figure ownership of the current draft) stay in the loop's per-round wrappers
(cl. 3): a fact compiled once and read in a later round would hand that round the
previous round's measure.

``market`` (amendment 2026-12-05, cl. 1) is the hiring market the document is written
for: a key of ADR-051's ``REGION_NORMS``. It is separate from ``language`` (an English
letter for a job in Lyon has language ``en`` and a French market). Where it comes from
is not decided; until the market selector exists every document has
``norms.DEFAULT_REGION``. Every number comes from THAT market's norm, never from a
fallback to DACH: an unknown market raises.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any

from applire.rules.model import DOCUMENTS, PIPELINES, RegistryError

#: The fact keys a rule may name in ``needs`` (and in a ``{{fact:…}}`` placeholder).
FACT_KEYS: tuple[str, ...] = (
    "kind",
    "pipeline",
    "language",
    "language_name",
    "market",
    "word_budget",
    "word_floor",
    "letter_pages",
    "letter_pages_word",
)


def _configured_letter_words() -> tuple[int | None, int | None]:
    """The operator's letter word bounds in force in this context (ADR-093: the admin
    override, else the environment); ``None`` = unset."""
    from applire.config import settings

    return settings.letter_body_min_words, settings.letter_body_max_words


def letter_word_range(
    lower: int | None,
    upper: int | None,
    *,
    market: str | None = None,
    norms: dict[str, Any] | None = None,
) -> tuple[int, int]:
    """``(lower, upper)`` bound of the letter body in words (ADR-104 cl. 7 item 1, SG-25):
    the operator's setting where one is set, else the market's region norm (ADR-051).
    The one place a letter word number is read; every call of a letter reads it through
    :class:`DocumentFacts`. Raises when the range is inverted."""
    from applire.norms import DEFAULT_REGION, REGION_NORMS

    table = REGION_NORMS if norms is None else norms
    m = DEFAULT_REGION if market is None else market
    if m not in table:
        raise RegistryError(f"no region norm for market {m!r} (no fallback to {DEFAULT_REGION})")
    norm = table[m]
    lo = lower if lower else norm.letter_body_word_floor
    hi = upper if upper else norm.letter_body_word_budget
    if lo >= hi:
        raise RegistryError(f"letter word range {lo}-{hi}: the lower bound must be below the upper one")
    return lo, hi


@dataclass(frozen=True)
class DocumentFacts:
    kind: str
    pipeline: str
    language: str
    market: str
    word_budget: int
    word_floor: int
    letter_pages: int

    def __post_init__(self) -> None:
        if self.kind not in DOCUMENTS:
            raise RegistryError(f"unknown document kind {self.kind!r}")
        if self.pipeline not in PIPELINES:
            raise RegistryError(f"unknown pipeline {self.pipeline!r}")

    @property
    def language_name(self) -> str:
        """The document language as the letter prompts name it (``letter_v2.language_name``)."""
        from applire.services.letter_v2 import language_name

        return language_name(self.language)

    @property
    def letter_pages_word(self) -> str:
        return "page" if self.letter_pages == 1 else "pages"

    def value(self, key: str) -> Any:
        if key not in FACT_KEYS:
            raise RegistryError(f"unknown document fact {key!r}")
        return getattr(self, key)

    @classmethod
    def for_document(
        cls,
        kind: str,
        *,
        language: str | None,
        pipeline: str,
        market: str | None = None,
        norms: dict[str, Any] | None = None,
    ) -> "DocumentFacts":
        """The facts of one generation. ``market`` defaults to ``DEFAULT_REGION`` (the only
        market today); ``norms`` is the region-norm table (``REGION_NORMS`` unless a test
        passes its own) and must hold the market — there is no fallback to another one."""
        from applire.norms import DEFAULT_REGION, REGION_NORMS

        table = REGION_NORMS if norms is None else norms
        m = DEFAULT_REGION if market is None else market
        if m not in table:
            raise RegistryError(f"no region norm for market {m!r} (no fallback to {DEFAULT_REGION})")
        norm = table[m]
        floor, budget = letter_word_range(*_configured_letter_words(), market=m, norms=table)
        return cls(
            kind=kind,
            pipeline=pipeline,
            language=(language or "").strip().lower(),
            market=m,
            word_budget=budget,
            word_floor=floor,
            letter_pages=norm.letter_pages,
        )

    def as_dict(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

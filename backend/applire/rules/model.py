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

"""The shape of one document rule (ADR-104 cl. 2, amended 2026-12-05: markets).

An entry is DATA: who decided it (``owner``), which document facts it reads
(``needs``), its wording per audience, its class (``blocks``) and where it applies
(``markets``, with optional per-market overrides of wording and class). Nothing here
decides a verdict (ADR-104 cl. 10).

Step 0a (ADR-104 cl. 7): every entry holds TODAY's sentences verbatim, keyed by the
LOCATION they stand at where today's wordings differ, and is marked ``legacy``. A
location is a site (``preamble.SITES`` key: that call's system prompt), ``site#slot``
(another place in that call, e.g. its user prompt) or ``block:<name>`` (a code-written
block, rendered once and read by several calls).

The two refusals the record fixes are made when an entry is constructed, so a
registry that holds a bad entry does not import:
- an entry without an ``owner`` (cl. 2: "a rule with no recorded owner needs a ruling
  before it enters");
- an entry with an author wording and no reviewer wording (SG-24: "If it's a rule for
  the author, the reviewer should state it"), in the default configuration and in
  every market override.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final, Mapping

#: The audiences a rule is worded for (cl. 2).
#: ``classifier`` (family P, MD-SG28): the class call of ADR-040 §4 / ADR-102, which sorts a
#: final review's open findings into truth | coverage | form. It is not the judge (cl. 8: the
#: judge is the statement check, whose constants are pinned) and it writes nothing.
AUDIENCES: Final[tuple[str, ...]] = ("author", "reviewer", "rewriter", "judge", "classifier")
#: The classes a rule's finding can have (cl. 2, ``blocks``).
BLOCKS: Final[tuple[str, ...]] = ("blocking", "advice", "never")
#: A rule that binds in every market in the default configuration (amendment cl. 2).
ALL: Final[str] = "ALL"
DOCUMENTS: Final[frozenset[str]] = frozenset({"letter", "cv"})
PIPELINES: Final[frozenset[str]] = frozenset({"v1", "v2"})

#: A per-document value inside a wording: ``{{fact:word_budget}}``. Resolved from
#: :class:`~applire.rules.facts.DocumentFacts` by the render; every name used must be in
#: the entry's ``needs``.
FACT_PATTERN: Final = re.compile(r"\{\{fact:([a-z_]+)\}\}")
#: A per-ROUND value inside a code-written block's wording: ``{{round:word_count}}``.
#: Never a document fact (cl. 3: per-round measures stay in the loop's wrappers); the
#: block's renderer passes it to :func:`~applire.rules.render.block_text`.
ROUND_PATTERN: Final = re.compile(r"\{\{round:([a-z_]+)\}\}")


def parse_location(location: str) -> tuple[tuple[str, ...], str | None]:
    """``"a:x|b:y#s.slot"`` -> ``(("a:x", "b:y"), "s.slot")``.

    The sites before ``#`` share the text (the loop and the terminal reviewer read one
    ``_CHECKS``); the slot names a second place in the same call. A slot starting
    ``s.`` is another span of the site's SYSTEM prompt; any other slot (``user``,
    ``facts``) is in the call's user prompt. ``block:<name>`` is a code-written block."""
    head, _, slot = location.partition("#")
    sites = tuple(p for p in head.split("|") if p)
    return sites, (slot or None)


def is_system_slot(slot: str | None) -> bool:
    return slot is None or slot.startswith("s.")


class RegistryError(ValueError):
    """An entry or a registry the record does not allow."""


@dataclass(frozen=True, eq=False)
class Wording:
    """One audience's wording of a rule.

    ``by_location`` maps a location (see the module docstring) to the text that stands
    there. Step 0a keys every legacy wording by its location, because today's wordings
    differ by call; the families of step 0b collapse them to one wording per audience.
    """

    by_location: Mapping[str, str]

    def __post_init__(self) -> None:
        if not self.by_location:
            raise RegistryError("a wording names no location")
        for loc, text in self.by_location.items():
            if not isinstance(loc, str) or not loc.strip():
                raise RegistryError("a wording location is empty")
            if not isinstance(text, str) or not text:
                raise RegistryError(f"the wording at {loc!r} is empty")
            sites, _slot = parse_location(loc)
            if not sites:
                raise RegistryError(f"the wording location {loc!r} names no site")

    def at(self, location: str) -> str | None:
        return self.by_location.get(location)

    @property
    def locations(self) -> tuple[str, ...]:
        return tuple(self.by_location)

    def facts_named(self) -> set[str]:
        return {m for text in self.by_location.values() for m in FACT_PATTERN.findall(text)}


#: An override that leaves an audience's wording as the default has.
KEEP: Final = object()


@dataclass(frozen=True, eq=False)
class MarketOverride:
    """What differs in one market (amendment cl. 3): an audience's wording (a new
    :class:`Wording`, ``None`` for no wording there, or :data:`KEEP`) and the class."""

    author: object = KEEP
    reviewer: object = KEEP
    rewriter: object = KEEP
    judge: object = KEEP
    classifier: object = KEEP
    blocks: str | None = None

    def wording(self, audience: str, default: Wording | None) -> Wording | None:
        value = getattr(self, audience)
        return default if value is KEEP else value  # type: ignore[return-value]


@dataclass(frozen=True, eq=False)
class Rule:
    """One document rule (cl. 2)."""

    id: str
    documents: frozenset[str]
    #: The ruling or ADR that decides it. Shown in tests and the inventory, never rendered.
    owner: str
    #: The ``DocumentFacts`` keys it reads (``market`` is read by every entry).
    needs: tuple[str, ...]
    author: Wording | None
    reviewer: Wording | None
    rewriter: Wording | None
    judge: Wording | None
    blocks: str
    #: The rule's own vocabulary, for the drift lint (cl. 5(b)).
    key_terms: tuple[str, ...]
    pipelines: frozenset[str] = frozenset({"v2"})
    #: ``ALL`` or the market keys where the rule applies in the default configuration.
    markets: str | frozenset[str] = ALL
    overrides: Mapping[str, MarketOverride] = field(default_factory=dict)
    #: Step 0a: the wordings are today's sentences, unchanged.
    legacy: bool = True
    #: What the inventory should know (a site that states it differently, a refusal).
    note: str = ""
    #: Family P: the class call's wording (``None`` for every other entry).
    classifier: Wording | None = None

    def __post_init__(self) -> None:
        validate_rule(self)

    def wording(self, audience: str) -> Wording | None:
        if audience not in AUDIENCES:
            raise RegistryError(f"unknown audience {audience!r}")
        return getattr(self, audience)

    def applies_in(self, market: str) -> bool:
        return self.markets == ALL or market in self.markets  # type: ignore[operator]


def _check_sg24(rule_id: str, author: Wording | None, reviewer: Wording | None, where: str) -> None:
    if author is not None and reviewer is None:
        raise RegistryError(
            f"{rule_id}: an author wording without a reviewer wording ({where}) — "
            "SG-24: a rule the author gets, the reviewer states too"
        )


def validate_rule(rule: Rule) -> None:
    """The refusals of cl. 2 and the amendment, raised as :class:`RegistryError`."""
    if not isinstance(rule.id, str) or not rule.id.strip():
        raise RegistryError("an entry without an id")
    if not isinstance(rule.owner, str) or not rule.owner.strip():
        raise RegistryError(f"{rule.id}: an entry without an owner — a ruling must record one first")
    if not rule.documents or not set(rule.documents) <= DOCUMENTS:
        raise RegistryError(f"{rule.id}: documents must be a non-empty subset of {sorted(DOCUMENTS)}")
    if not rule.pipelines or not set(rule.pipelines) <= PIPELINES:
        raise RegistryError(f"{rule.id}: pipelines must be a non-empty subset of {sorted(PIPELINES)}")
    if rule.blocks not in BLOCKS:
        raise RegistryError(f"{rule.id}: blocks must be one of {BLOCKS}, not {rule.blocks!r}")
    if rule.markets != ALL and (
        not isinstance(rule.markets, frozenset) or not rule.markets
        or not all(isinstance(m, str) and m for m in rule.markets)
    ):
        raise RegistryError(f"{rule.id}: markets must be ALL or a non-empty frozenset of market keys")
    wordings = {a: getattr(rule, a) for a in AUDIENCES}
    if not any(wordings.values()):
        raise RegistryError(f"{rule.id}: no audience has a wording")
    _check_sg24(rule.id, wordings["author"], wordings["reviewer"], "default configuration")
    seen: dict[str, str] = {}
    for audience, w in wordings.items():
        if w is None:
            continue
        if not isinstance(w, Wording):
            raise RegistryError(f"{rule.id}: the {audience} wording is not a Wording")
        for loc in w.locations:
            sites, slot = parse_location(loc)
            for site in sites:
                key = f"{site}#{slot}" if slot else site
                if key in seen:
                    raise RegistryError(
                        f"{rule.id}: location {key!r} carries both a {seen[key]} and a {audience} wording"
                    )
                seen[key] = audience
        missing = w.facts_named() - set(rule.needs)
        if missing:
            raise RegistryError(f"{rule.id}: the {audience} wording reads {sorted(missing)} not in needs")
    for market, ov in rule.overrides.items():
        if not isinstance(ov, MarketOverride):
            raise RegistryError(f"{rule.id}: the override for {market!r} is not a MarketOverride")
        if ov.blocks is not None and ov.blocks not in BLOCKS:
            raise RegistryError(f"{rule.id}: the {market} override's blocks {ov.blocks!r} is not a class")
        effective = {a: ov.wording(a, wordings[a]) for a in AUDIENCES}
        for a, w in effective.items():
            if w is not None and not isinstance(w, Wording):
                raise RegistryError(f"{rule.id}: the {market} override's {a} wording is not a Wording")
            if w is not None:
                missing = w.facts_named() - set(rule.needs)
                if missing:
                    raise RegistryError(
                        f"{rule.id}: the {market} override's {a} wording reads {sorted(missing)} not in needs"
                    )
        _check_sg24(rule.id, effective["author"], effective["reviewer"], f"market {market}")


def validate_registry(entries: tuple[Rule, ...], *, known_markets: frozenset[str]) -> None:
    """Registry-wide refusals: unique ids, and markets that exist (ADR-051's keys)."""
    ids: set[str] = set()
    for rule in entries:
        if rule.id in ids:
            raise RegistryError(f"duplicate rule id {rule.id!r}")
        ids.add(rule.id)
        named = set() if rule.markets == ALL else set(rule.markets)  # type: ignore[arg-type]
        named |= set(rule.overrides)
        unknown = named - set(known_markets)
        if unknown:
            raise RegistryError(f"{rule.id}: unknown market(s) {sorted(unknown)}")

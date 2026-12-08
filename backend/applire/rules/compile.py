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

"""``compile_rules(kind, facts) -> RuleSet`` (ADR-104 cl. 3, amendment cl. 2–4).

Selects the entries for the document kind and pipeline that apply in the document's
market, resolves each entry's per-market override (wording and class) and each
``needs`` key from ONE :class:`DocumentFacts`, and records a digest over the rule ids,
the facts they read, and the effective markets and classes. Every contributing call of
one document reads the same ``RuleSet`` (cl. 5(a)).

The effective set is the default configuration (the registry). An operator layer over
``markets`` and ``blocks`` is NOT built (amendment cl. 4): it would be added as data
between the registry and this resolution, and the digest already records what it
would change.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Mapping

from applire.rules.facts import DocumentFacts
from applire.rules.model import ALL, AUDIENCES, RegistryError, Rule, Wording


@dataclass(frozen=True, eq=False)
class ResolvedRule:
    """One entry as it applies to one document: the effective wordings and class."""

    id: str
    owner: str
    blocks: str
    markets: str | tuple[str, ...]
    wordings: Mapping[str, Wording | None]
    facts_read: tuple[tuple[str, Any], ...]
    legacy: bool

    def wording(self, audience: str) -> Wording | None:
        return self.wordings.get(audience)


@dataclass(frozen=True, eq=False)
class RuleSet:
    kind: str
    facts: DocumentFacts
    rules: tuple[ResolvedRule, ...]
    digest: str
    #: Which registry the set was compiled from (production, or a test registry).
    registry_token: str = field(default="registry")

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(r.id for r in self.rules)

    def advice_tags(self) -> tuple[str, ...]:
        """``[<id>]`` of every entry whose effective class here is ``advice`` (ADR-104
        cl. 5(e), family 1): an issue a reviewer starts with one of these is read as a
        non-blocking point whatever severity it carries (``reviewer.review_and_refine``)."""
        return tuple(f"[{r.id}]" for r in self.rules if r.blocks == "advice")

    def get(self, rule_id: str) -> ResolvedRule | None:
        for r in self.rules:
            if r.id == rule_id:
                return r
        return None


def _effective(rule: Rule, market: str) -> tuple[dict[str, Wording | None], str]:
    wordings = {a: rule.wording(a) for a in AUDIENCES}
    blocks = rule.blocks
    ov = rule.overrides.get(market)
    if ov is not None:
        wordings = {a: ov.wording(a, wordings[a]) for a in AUDIENCES}
        blocks = ov.blocks or blocks
    return wordings, blocks


def rule_set_digest(kind: str, facts: DocumentFacts, rules: tuple[ResolvedRule, ...]) -> str:
    """sha256 over the rule ids, the facts each reads (the market included — every
    entry's applicability reads it), and each entry's effective markets and class."""
    payload = {
        "kind": kind,
        "pipeline": facts.pipeline,
        "market": facts.market,
        "rules": [
            {
                "id": r.id,
                "blocks": r.blocks,
                "markets": r.markets if r.markets == ALL else list(r.markets),
                "facts": {k: v for k, v in r.facts_read},
            }
            for r in rules
        ],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def compile_rules(
    kind: str,
    facts: DocumentFacts,
    *,
    registry: tuple[Rule, ...] | None = None,
    registry_token: str | None = None,
) -> RuleSet:
    """The rule set of one document generation (cl. 3). ``registry`` defaults to the
    production registry; a test passes its own (the markets tests of the amendment)."""
    if kind != facts.kind:
        raise RegistryError(f"compile_rules({kind!r}) with facts of a {facts.kind!r}")
    if registry is None:
        from applire.rules.registry import REGISTRY

        registry = REGISTRY
        token = "registry"
    else:
        token = registry_token or f"test:{id(registry)}"
    out: list[ResolvedRule] = []
    for rule in registry:
        if kind not in rule.documents or facts.pipeline not in rule.pipelines:
            continue
        if not rule.applies_in(facts.market):
            continue  # amendment cl. 2: a rule that does not apply here reaches no audience
        wordings, blocks = _effective(rule, facts.market)
        if not any(wordings.values()):
            continue
        out.append(
            ResolvedRule(
                id=rule.id,
                owner=rule.owner,
                blocks=blocks,
                markets=rule.markets if rule.markets == ALL else tuple(sorted(rule.markets)),  # type: ignore[arg-type]
                wordings=wordings,
                facts_read=tuple((k, facts.value(k)) for k in rule.needs),
                legacy=rule.legacy,
            )
        )
    rules = tuple(out)
    return RuleSet(kind=kind, facts=facts, rules=rules, digest=rule_set_digest(kind, facts, rules),
                   registry_token=token)


_DEFAULTS: dict[DocumentFacts, RuleSet] = {}


def default_rule_set(kind: str, *, language: str | None = "en", pipeline: str = "v2") -> RuleSet:
    """The default configuration's rule set for a document of ``kind`` in the default
    market — what a module constant and a code-written block read when no generation's
    ``RuleSet`` is at hand (step 0a: every entry applies in every market)."""
    # Keyed by the facts, not by the arguments: the operator's word range (SG-25) is
    # read here on every call, so a changed setting compiles a new set.
    facts = DocumentFacts.for_document(kind, language=language, pipeline=pipeline)
    rs = _DEFAULTS.get(facts)
    if rs is None:
        rs = compile_rules(kind, facts)
        _DEFAULTS[facts] = rs
    return rs

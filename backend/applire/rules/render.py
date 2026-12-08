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

"""``render_rules(rule_set, audience, site) -> Rendered`` (ADR-104 cl. 3, cl. 4).

The audience comes from the SITE (``preamble.SITES[site].audience``, or
:data:`applire.rules.sites.EXTRA_SITES` for a call the shared context never frames):
:func:`render_for_site` is what call sites use, and :func:`render_rules` refuses an
audience that is not the site's (cl. 9(a): one wrong audience at a call site would
send every rule in the wrong voice).

``Rendered`` carries:
- ``parts``: each rule's text at this site, keyed ``<rule id>`` for the site's system
  prompt and ``<rule id>#<slot>`` for another place in the same call;
- ``system_block``: the site's system-prompt parts in registry order;
- ``facts_block``: the ``#facts`` parts — the per-document values the rules name,
  where such a value already stands today (the letter writer's WORD BUDGET line).

STEP 0a (cl. 7): today's prompts interleave rule sentences with the role's own text,
so a legacy prompt is assembled by :func:`splice` — each part replaces its own anchor
in the role text, in place — and every assembled prompt stays byte-identical to the
pre-step prompt (``tests/unit/test_rules_golden_prompts.py``). The families of step 0b
move the parts into the one ``system_block`` between the role's task text and its
output schema.

Renders are cached per (registry, digest, audience, site, language, pipeline, market).
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Iterator, Mapping, Sequence

from applire.rules.compile import RuleSet, default_rule_set
from applire.rules.model import AUDIENCES, FACT_PATTERN, ROUND_PATTERN, RegistryError, is_system_slot, parse_location
from applire.rules.sites import site_audience


@dataclass(frozen=True, eq=False)
class Rendered:
    site: str
    audience: str
    digest: str
    language: str
    pipeline: str
    market: str
    parts: Mapping[str, str]
    system_block: str
    facts_block: str
    rule_ids: tuple[str, ...]


@dataclass(frozen=True, eq=False)
class RenderEvent:
    """One render, recorded when :func:`recording` is active (the provenance of cl. 5(a))."""

    site: str
    audience: str
    digest: str
    rule_ids: tuple[str, ...]
    parts: Mapping[str, str] = field(default_factory=dict)
    kind: str = "site"  # "site" | "block"


_RECORDER: ContextVar[list[RenderEvent] | None] = ContextVar("rules_render_recorder", default=None)


@contextmanager
def recording() -> Iterator[list[RenderEvent]]:
    """Record every render made inside the block (tests: the provenance check)."""
    events: list[RenderEvent] = []
    token = _RECORDER.set(events)
    try:
        yield events
    finally:
        _RECORDER.reset(token)


def _record(event: RenderEvent) -> None:
    events = _RECORDER.get()
    if events is not None:
        events.append(event)


def fill(text: str, rule_set: RuleSet) -> str:
    """``text`` with its ``{{fact:…}}`` placeholders resolved from the set's facts."""
    return FACT_PATTERN.sub(lambda m: str(rule_set.facts.value(m.group(1))), text)


_CACHE: dict[tuple, Rendered] = {}


def render_rules(rule_set: RuleSet, audience: str, site: str) -> Rendered:
    """The rule wording for ``audience`` at ``site``. The audience must be the site's."""
    if audience not in AUDIENCES:
        raise RegistryError(f"unknown audience {audience!r}")
    own = site_audience(site)
    if own is None:
        raise RegistryError(f"site {site!r} has no audience in the site table")
    if own != audience:
        raise RegistryError(
            f"site {site!r} is a {own} site; the rendered block is chosen from the site, "
            f"not from a call-site argument ({audience!r})"
        )
    f = rule_set.facts
    key = (rule_set.registry_token, rule_set.digest, audience, site, f.language, f.pipeline, f.market)
    hit = _CACHE.get(key)
    if hit is None:
        parts: dict[str, str] = {}
        for r in rule_set.rules:
            w = r.wording(audience)
            if w is None:
                continue
            for loc, text in w.by_location.items():
                sites, slot = parse_location(loc)
                if site in sites:
                    parts[f"{r.id}#{slot}" if slot else r.id] = fill(text, rule_set)
        ids = tuple(dict.fromkeys(k.split("#", 1)[0] for k in parts))
        hit = Rendered(
            site=site, audience=audience, digest=rule_set.digest, language=f.language,
            pipeline=f.pipeline, market=f.market, parts=parts,
            system_block="\n\n".join(
                v for k, v in parts.items() if is_system_slot(k.split("#", 1)[1] if "#" in k else None)
            ),
            facts_block="\n".join(v for k, v in parts.items() if k.endswith("#facts")),
            rule_ids=ids,
        )
        _CACHE[key] = hit
    _record(RenderEvent(site=site, audience=audience, digest=hit.digest, rule_ids=hit.rule_ids,
                        parts=hit.parts))
    return hit


def render_for_site(rule_set: RuleSet, site: str) -> Rendered:
    """What a call site uses: the audience is read from the site table."""
    audience = site_audience(site)
    if audience is None:
        raise RegistryError(f"site {site!r} has no audience in the site table")
    return render_rules(rule_set, audience, site)


def default_render(kind: str, site: str, *, language: str | None = "en", pipeline: str = "v2") -> Rendered:
    """The default configuration's render of ``site`` (module constants, pins)."""
    return render_for_site(default_rule_set(kind, language=language, pipeline=pipeline), site)


def block_text(
    rule_id: str,
    location: str,
    *,
    rule_set: RuleSet | None = None,
    kind: str | None = None,
    values: Mapping[str, object] | None = None,
) -> str:
    """The text of ``rule_id`` at a code-written block location (``block:<name>``).

    A code-written block carries rule sentences around its data rows (cl. 4); the rows
    stay in their renderers and the sentences come from here. Without a generation's
    ``rule_set`` the default configuration of ``kind`` is read. ``values`` fills the
    wording's per-round ``{{round:…}}`` placeholders. ``""`` when the rule does not apply
    to the set (amendment cl. 2: it then reaches no audience)."""
    if rule_set is None:
        if kind is None:
            raise RegistryError("block_text needs a rule_set or a document kind")
        rule_set = default_rule_set(kind)
    r = rule_set.get(rule_id)
    if r is None:
        return ""
    for audience in AUDIENCES:
        w = r.wording(audience)
        text = w.at(location) if w is not None else None
        if text is not None:
            out = fill(text, rule_set)
            vals = dict(values or {})

            def _round(m):
                if m.group(1) not in vals:
                    raise RegistryError(f"{rule_id} at {location!r} needs the round value {m.group(1)!r}")
                return str(vals[m.group(1)])

            out = ROUND_PATTERN.sub(_round, out)
            _record(RenderEvent(site=location, audience=audience, digest=rule_set.digest,
                                rule_ids=(rule_id,), parts={rule_id: out}, kind="block"))
            return out
    raise RegistryError(f"{rule_id} has no wording at {location!r}")


@dataclass(frozen=True)
class Splice:
    """One place in a legacy prompt where a rule's part stands (step 0a).

    The anchor is the base text's own copy of the sentence (a v1 constant keeps its
    copy, ADR-104 cl. 2 ``pipelines``), found by its first and last words: from the one
    occurrence of ``start`` to the first ``end`` after it. ``mode`` ``replace`` puts the
    part in the anchor's place; ``after`` / ``before`` inserts it next to an anchor that
    stays."""

    key: str
    start: str
    end: str
    mode: str = "replace"

    def locate(self, text: str, site: str) -> tuple[int, int]:
        n = text.count(self.start)
        if n != 1:
            raise RegistryError(f"splice anchor for {self.key} occurs {n} times at {site}: {self.start[:70]!r}")
        i = text.index(self.start)
        j = text.find(self.end, i)
        if j < 0:
            raise RegistryError(f"splice anchor end for {self.key} not found at {site}: {self.end[:70]!r}")
        return i, max(j + len(self.end), i + len(self.start))


def splice(base: str, rendered: Rendered, ops: Sequence[Splice]) -> str:
    """``base`` with each op's part spliced in, in order. Every anchor must occur exactly
    once at the moment it is applied (a drifted anchor fails at import, never
    silently). A part the render does not hold (the rule does not apply here) leaves
    nothing behind."""
    text = base
    for op in ops:
        i, j = op.locate(text, rendered.site)
        part = rendered.parts.get(op.key, "")
        if op.mode == "replace":
            text = text[:i] + part + text[j:]
        elif op.mode == "after":
            text = text[:j] + part + text[j:]
        elif op.mode == "before":
            text = text[:i] + part + text[i:]
        else:
            raise RegistryError(f"unknown splice mode {op.mode!r}")
    return text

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


"""The document rule registry (ADR-104): one source of the rules every contributing
call of a CV or cover letter reads, rendered for its audience.

- :mod:`applire.rules.model` — an entry (``Rule``) and the refusals of cl. 2;
- :mod:`applire.rules.facts` — ``DocumentFacts``, built once per generation;
- :mod:`applire.rules.compile` — ``compile_rules(kind, facts) -> RuleSet`` and its digest;
- :mod:`applire.rules.render` — ``render_rules(rule_set, audience, site) -> Rendered``;
- :mod:`applire.rules.sites` — the audience of a site outside ``preamble.SITES``;
- :mod:`applire.rules.registry` — the entries (step 0a: today's sentences, ``legacy``).
"""

from applire.rules.compile import ResolvedRule, RuleSet, compile_rules, default_rule_set
from applire.rules.facts import DocumentFacts
from applire.rules.model import ALL, AUDIENCES, BLOCKS, KEEP, MarketOverride, RegistryError, Rule, Wording
from applire.rules.render import (
    Rendered,
    Splice,
    block_text,
    default_render,
    recording,
    render_for_site,
    render_rules,
    splice,
)

__all__ = [
    "ALL", "AUDIENCES", "BLOCKS", "KEEP", "DocumentFacts", "MarketOverride", "RegistryError",
    "Rendered", "ResolvedRule", "Rule", "RuleSet", "Splice", "Wording", "block_text",
    "compile_rules", "default_render", "default_rule_set", "recording", "render_for_site",
    "render_rules", "splice",
]

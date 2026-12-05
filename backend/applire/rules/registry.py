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


"""The registry of document rules (ADR-104 cl. 1, cl. 2, cl. 7 step 0a).

Every entry holds TODAY's sentences verbatim, keyed by the location where they stand,
and is marked ``legacy``; every entry applies in ``ALL`` markets (amendment cl. 5).
"""

from __future__ import annotations

from applire.rules.model import ALL, Rule, Wording, validate_registry

REGISTRY: tuple[Rule, ...] = ()


def _known_markets() -> frozenset[str]:
    from applire.norms import REGION_NORMS

    return frozenset(REGION_NORMS)


validate_registry(REGISTRY, known_markets=_known_markets())

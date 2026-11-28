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

"""#854 (Sorbet gate-blockers WP-I, 2026-11-27) — the author round of the
"spoken incoming" check: a bullet conflict whose INCOMING is the person's
sentence as spoken ("Kleine Korrektur: Es sind zwei Werkstudierende und eine
Junior-Controllerin, nicht drei Werkstudierende.", "Bei Weberit sind es
inzwischen 45 Leute …") is handed back with the finding, once, to be written as
the bullet "Neu" would store. The code then re-checks the rewrite
(``reconcile.conflict_values.rewrite_spoken_conflicts``): not a span of the
answer, and the new value still in it — else the conflict is refused, never
parked as spoken.
"""
from __future__ import annotations

import json

CONFLICT_BULLET_SYSTEM = """\
You write ONE CV bullet. A person answered an interview question; their answer
changes a bullet held in their profile. You get the HELD bullet, the person's
SENTENCE, and the VALUE the sentence states. The sentence was going to be shown
as the new bullet, but it is the person's words as spoken, not a bullet.

Write the new bullet the profile would hold instead:
- in the held bullet's language and style (no "ich"/"I", no "Korrektur"/
  "correction", no "inzwischen"/"by now", no address to the interviewer);
- stating VALUE word for word;
- with only facts the SENTENCE or the HELD bullet states; add nothing.
- a piece of work and its result stated together stay together in the one
  bullet (#856): never keep the result without the work that produced it.

Respond ONLY with JSON: {"bullet": "<the new bullet>"}
"""


def build_conflict_bullet_prompt(held: str, sentence: str, value: str | None) -> str:
    return (
        f"HELD bullet: {json.dumps(held, ensure_ascii=False)}\n"
        f"SENTENCE: {json.dumps(sentence, ensure_ascii=False)}\n"
        f"VALUE: {json.dumps(value or '', ensure_ascii=False)}\n"
    )

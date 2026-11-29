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

"""The negation words of the reconcile guards — ONE set (ADR-066).

``restatement`` (a replace is blocked by an added negation, MD-Q17) and
``skill_names`` (a sentence holding one claims no skill, MD-Q17 F7) carried
two identical copies of this set; ``denial_grounding`` (#853 shape 1) is the
third reader. Lexical on purpose, and every reader uses it in the direction
where a miss is safe for the person's vault: a word list can BLOCK a replace,
BLOCK a skill name, or KEEP a denial the reconciler emitted, never write one.

German and English; ``\\w+`` tokens, so an English contraction arrives as its
stem ("didn't" -> "didn", "t"): the stems are in the set, and
:data:`CONTRACTION` catches the rest ("can't", "won't", "ain't").
"""
from __future__ import annotations

import re

#: Negation words (German, English) as ``\w+`` tokens, casefolded.
NEGATORS = frozenset({
    "nie", "niemals", "nicht", "nichts", "kein", "keine", "keinen", "keinem", "keiner",
    "keines", "ohne", "weder", "niemand", "nirgends",
    "no", "not", "never", "none", "nor", "neither", "without", "nothing", "nobody",
    "cannot", "didn", "doesn", "don", "isn", "wasn", "aren", "weren", "hasn", "haven",
    "hadn", "couldn", "wouldn", "shouldn",
})

#: The answer particles a bare reply says "no" with. Only the answer-side reader
#: (``denial_grounding``) uses them: inside a bullet or a claim they never occur.
ANSWER_NO_PARTICLES = frozenset({"nein", "nö", "nee", "nope"})

#: The particles a reply OPENS with to say "yes" (delivery run 2026-11-28, F7).
#: Only the ``answer_about`` reader (``skill_names``) uses them: a reply about ONE
#: item that opens with one answers Applire's question about it with yes, whatever
#: a later "ohne Beispiel" / "can't recall the details" negates (RULING I-1).
ANSWER_YES_PARTICLES = frozenset({"ja", "jawohl", "jep", "jo", "doch", "yes", "yeah", "yep", "yup", "sure"})

#: Negations that do NOT deny: the negation word belongs to a fixed phrase
#: ("nicht nur … sondern auch", "not only … but also", "kein Wunder", "I can't
#: say enough about"). A closed set, casefolded, matched on word boundaries.
#: Only the answer-side clause reader (``denial_grounding.clause_states_lack``,
#: delivery run 3, 2026-11-29) uses it: there a miss keeps a denial the
#: reconciler emitted, so each phrase here is one the person says about a thing
#: they DID ("Django haben wir nicht nur im Backend eingesetzt").
NON_DENYING = frozenset({
    "nicht nur", "nicht bloß", "not only", "not just", "kein wunder", "no wonder",
    "can't say enough", "cannot say enough",
})

#: An English ``n't`` contraction, any stem ("can't", "won't", "isn’t").
CONTRACTION = re.compile(r"\wn['\u2019]t\b", re.IGNORECASE)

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

"""#853 shape 2 (ruled) — "I cannot name an example" gets ONE follow-up.

"Zu Make-or-buy-Entscheidungen kann ich kein konkretes Beispiel nennen" says
the person has no example to give, not that they never did it. The reconciler
lists such an item under ``no_example`` (never as a denial,
``reconcile.denial_grounding.split_no_example``); the interview then asks the
ruled line once, and the reply is reconciled ABOUT that item
(``answer_about``, rule 9): "nein, nie" denies exactly it, "ja, aber ohne
Beispiel" is experience with it, whatever the reply's own words name.

Copy: German as ruled 2026-11-26, English RULING I-1 (2026-11-27), the item in
front RULING I-6 (2026-11-28; ``FOLLOW_UP_ABOUT``, the plain line the fallback
for an empty or over-long item). The line is
the same on every surface: the web interview and the gap view show it as the
next question, ``send_message`` / ``resolve_gap`` return it as the question /
``follow_up_question``, and the testimony and claims doors hand it to the agent
as ``follow_up_questions`` (the agent is the interviewer there).

Asked once: an item asked about in a session (``ASKED_KEY``) is never asked
again in it, and the reply turn itself never raises a second follow-up.

A question of its own (delivery re-probe 2026-11-29, B4: asked for 1 of 4
no-example answers): the gap's budget neither gates nor pays for it (the reply
turn is not charged), a turn a confirmation takes parks it (``OWED_KEY``) and
it is asked right after the confirmation is resolved, and the reply turn
settles the item by the normal rules and moves on (no retry, no second line).
"""
from __future__ import annotations

import unicodedata
from typing import Any

#: The one follow-up line (DE ruled; EN RULING I-1).
FOLLOW_UP = {
    "de": "Hast du damit gearbeitet, auch ohne konkretes Beispiel?",
    "en": "Have you worked with it, even without a specific example?",
}

#: Session state: the follow-up waiting for its reply, ``{"gap", "item"}``.
PENDING_KEY = "no_example_follow_up"
#: Session state: the items already asked about (folded), never asked twice.
ASKED_KEY = "no_example_asked"


#: RULING I-6 (founder 2026-11-28, option A): the topic in front, the ruled
#: sentence unchanged — the card names what "damit" / "it" is about on every
#: door (at 390 px after a reload it stood alone: delivery finding 12).
FOLLOW_UP_ABOUT = {
    "de": "Zu {item}: Hast du damit gearbeitet, auch ohne konkretes Beispiel?",
    "en": "About {item}: have you worked with it, even without a specific example?",
}
#: The longest item put in front. The items are the person's own phrase as the
#: reconciler named it — 25 to 42 characters on the captured turns
#: ("Make-or-buy-Entscheidungen", "adult resuscitation event", "direkte
#: Produktion für Lebensmittelkunden"). Past 60 characters the lead-in is a
#: clause rather than a topic name and pushes the question below the first
#: lines of a 390 px card; the unchanged sentence is asked instead.
MAX_ITEM_CHARS = 60


def follow_up_line(lang: str, item: str | None = None) -> str:
    """The ruled line, with ``item`` in front when it is a usable topic name."""
    name = " ".join(str(item or "").split())
    if name and len(name) <= MAX_ITEM_CHARS:
        return FOLLOW_UP_ABOUT.get(lang, FOLLOW_UP_ABOUT["en"]).format(item=name)
    return FOLLOW_UP.get(lang, FOLLOW_UP["en"])


def _fold(text: Any) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).casefold().split())


def next_item(state: dict, items: list[str]) -> str | None:
    """The first ``no_example`` item not yet asked about in this session."""
    asked = set(state.get(ASKED_KEY) or [])
    for item in items:
        if isinstance(item, str) and item.strip() and _fold(item) not in asked:
            return item.strip()
    return None


def mark_asked(state: dict, gap: str, item: str) -> None:
    """Record the follow-up as asked (before it is shown) and waiting."""
    state[ASKED_KEY] = list(dict.fromkeys([*(state.get(ASKED_KEY) or []), _fold(item)]))
    state[PENDING_KEY] = {"gap": gap, "item": item}


#: Session state: a follow-up owed but not yet asked, ``{"gap", "item"}`` — the
#: turn that raised it was taken by a confirmation (delivery re-probe
#: 2026-11-29, B4); it is asked right after the confirmation is resolved.
OWED_KEY = "no_example_owed"


def owe(state: dict, gap: str, item: str) -> None:
    """Park the follow-up a confirmation turn could not ask."""
    state[OWED_KEY] = {"gap": gap, "item": item}


def take_owed(state: dict, gap: str) -> str | None:
    """The parked item for ``gap``, popped (one-shot); None when nothing is
    owed, it is owed for another gap, or it was asked meanwhile."""
    owed = state.pop(OWED_KEY, None)
    if not isinstance(owed, dict) or owed.get("gap") != gap:
        return None
    item = owed.get("item")
    if not isinstance(item, str) or not item.strip():
        return None
    return next_item(state, [item])


def take_pending(state: dict, gap: str) -> str | None:
    """The item this turn's reply answers, popped (one-shot), or None."""
    pending = state.get(PENDING_KEY)
    if not isinstance(pending, dict) or pending.get("gap") != gap:
        return None
    state.pop(PENDING_KEY, None)
    item = pending.get("item")
    return item if isinstance(item, str) and item.strip() else None


def agent_follow_ups(items: list[str], lang: str) -> list[dict[str, str]]:
    """The testimony / claims doors' envelope entries: one per item, the ruled
    line beside the item it is about (the agent asks the person)."""
    return [{"item": i, "question": follow_up_line(lang, i)}
            for i in dict.fromkeys(items) if isinstance(i, str) and i.strip()]

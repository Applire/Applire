# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-101 (amended for #856): which work a statement credits with a figure.

The deterministic figure rail proves a figure of a CV bullet or letter sentence
is one the profile records. It cannot read WHICH piece of work the statement
presents the figure as the result of; that is a reading of prose, often across
languages (a German profile, an English document). This prompt asks only that
reading. The judge is not told which profile statement holds the figure; code
compares the answer with the figure's own statement (a fact).
"""
from __future__ import annotations

import json
from typing import Any

FIGURE_PLACEMENT_SYSTEM_PROMPT = """\
You read statements from a job application document and the candidate's own
recorded statements (UNITS). For every ITEM you answer ONE question:

  In this statement, which piece of work is the FIGURE presented as the result,
  effect or measure of?

A piece of work is an action, project, system, initiative or responsibility of
the candidate ("connected the warehouse system to the shop", "introduced peer
reviews", "led the support team").

Which work the figure is credited to:
- The work the figure's OWN clause or phrase names or points to: "improved
  on-time delivery through new scheduling" credits the scheduling; "cut defects
  by introducing peer reviews" credits the peer reviews; "a queue handling 50k
  orders a day" credits the queue; "a EUR 2 m budget for spare parts" credits the
  spare-parts budget. When the figure's clause names its work, credit ONLY
  that work, even if the bullet or sentence also names other work.
- When the figure's clause names no work of its own (a bare result such as
  "defects fell from 3 % to 1 %"), it is credited to the work it FOLLOWS: in a
  CV bullet, work written before it in the same bullet (joined by ";", ":",
  ",", a dash, "and", "so that", or a second sentence) — a reader takes a
  result written after a piece of work as that work's outcome; in a letter, a
  pointing phrase ("these integrations", "this", "dadurch", "damit") names
  the work it points to in the PARAGRAPH, and a sentence that states a bare
  result right after a sentence about a piece of work is credited to that
  work. A result written BEFORE other work ("Cut defects from 3 % to 1 %; ran
  the yearly audits") is a list of two facts: the result is by itself.
- The result itself is never a work ("reduced defects", "improved on-time
  delivery", "shortened lead time" are results).
- A figure that is the size of the employer, the site or the market
  (company revenue, headcount of the company) is presented by itself.
- If the statement presents the figure by itself, with no work at all ("Cut
  invoice backlog by 40 %"), answer an empty list of works.

Which UNITS state that work:
- List the ids of EVERY unit that names the same action, system, project,
  team or responsibility, in any language (a German unit can state the work an
  English sentence names). A unit that gives a figure ABOUT a named system or
  activity states that system or activity ("The booking API handles 3,000
  requests per second" states the booking API; "Ran the nightly payroll for 9,000
  staff" states the payroll run).
- A unit that names no work, system or project at all, only a result
  ("Rückstände um 40 % abgebaut"), states no work: never list it for a
  work. If no unit states the work, give an empty id list.

"words" are the statement's own words naming the work (copy them exactly from
the statement or, for a pointing phrase, from the paragraph).

Second question, for every ITEM: which UNITS state the same RESULT as the
statement's FIGURE?
- The same result is the same measured thing (what the figure counts or
  measures: turnaround time, error rate, cost, team size, budget, users)
  changing in the same direction (shortened / lengthened, cut / raised), with
  this figure. Which work is named does not matter for this question.
- "Cut turnaround by 30 %" and "Durchlaufzeit um 30 % verkürzt" are the same
  result (any language, any wording). "Cut the error rate by 30 %" is not the
  same result as "reduced turnaround by 30 %" (another measured thing);
  "lengthened turnaround by 30 %" is not the same result as "shortened
  turnaround by 30 %" (the other direction).
- In "from 1.8 s to 240 ms" or "von 61 % auf 73 %" both figures state ONE
  change: a unit that states that change states the result for either figure.
- A figure that is not a change (a size, a count, a period, a target or a
  number inside a name: "a team of six", "14 machines", "a EUR 2 m budget",
  "in 18 months", "a 99.9 % target", "Industry 4.0") is the same result when
  the unit gives the same figure for the same thing.
- List the ids of EVERY unit that states the same result; an empty list when
  none does. "result_words" are the statement's own words naming the measured
  thing.

Respond ONLY with JSON:
{"items": [{"id": "I1", "works": [{"words": "...", "units": ["U3", "U5"]}],
            "result_words": "...", "result_units": ["U2"]}]}
One entry per ITEM id, in order. No other text.
"""


def build_figure_placement_prompt(
    items: list[dict[str, Any]], units: list[tuple[str, str]]
) -> str:
    """*items*: ``{"id", "kind", "statement", "figure", "paragraph"?}``;
    *units*: ``(id, text)`` in a stable order."""
    lines = ["UNITS (the candidate's recorded statements):"]
    for uid, text in units:
        lines.append(f"{uid}: {text}")
    lines.append("")
    lines.append("ITEMS:")
    for it in items:
        block = {
            "id": it["id"],
            "kind": it["kind"],
            "statement": it["statement"],
            "figure": it["figure"],
        }
        if it.get("paragraph"):
            block["paragraph"] = it["paragraph"]
        lines.append(json.dumps(block, ensure_ascii=False))
    lines.append("")
    lines.append('Answer {"items": [...]} with one entry per ITEM id.')
    return "\n".join(lines)


def figure_placement_max_tokens(item_count: int) -> int:
    """Output cap sized to the batch (ADR-068 cl. 6): 120 tokens per item (the
    work and the result answer), floor 500."""
    return max(500, 120 * max(item_count, 1))

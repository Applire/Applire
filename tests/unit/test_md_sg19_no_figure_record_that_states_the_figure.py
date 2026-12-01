# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MD-SG19 (gate run 1, item (d)): a "no figure" record whose own stored answer states
the very figure being placed is no evidence that the figure's work has none.

The judge may map a statement's work onto a no-figure unit because that unit carries
the person's whole answer. When the answer itself states the placed figure (same kind,
same value), the unit does not make that figure ``unquantified``; the remaining fact
decides (placed, or the figure on other work, which the statement check then reads).
A record that does not state the figure holds exactly as before."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_gb_m_figure_placement import BULLET, SPLIT, WID, Stub, _results, _vault  # noqa: E402

from applire.services.figure_placement import collect_items, decide, resolve_figure_placements
from applire.services.oracle.audit import _claimable_index


def _with_record(statement, works=None):
    return _vault(SPLIT["work_experience"][0]["achievements"], SPLIT["work_experience"][0]["responsibilities"],
                  unquantified=[{"entry_id": WID, "statement": statement, "works": works or [],
                                 "question": "Ergebnis?", "source": "interview", "date": "2026-11-25"}])


NO_FIGURE = "Fertigungsleitsystem gekoppelt. Eine Kennzahl dazu habe ich nicht."
STATES_IT = "Fertigungsleitsystem gekoppelt; danach war die Durchlaufzeit um 30 % kürzer."


@pytest.mark.asyncio
async def test_a_record_without_the_figure_still_holds_the_figure_as_unquantified():
    v = _with_record(NO_FIGURE)
    out, unavailable = await resolve_figure_placements(_results(BULLET), _claimable_index(v), v, Stub("Fertigungsleitsystem"))
    assert unavailable == 0
    assert out[0].verdict.detail_key == "figureOnUnquantifiedWork"


@pytest.mark.asyncio
@pytest.mark.parametrize("said", [STATES_IT, "Fertigungsleitsystem gekoppelt; die Durchlaufzeit sank um 30 Prozent."])
async def test_a_record_whose_own_answer_states_the_placed_figure_is_not_a_no_figure_fact(said):
    v = _with_record(said)
    out, unavailable = await resolve_figure_placements(_results(BULLET), _claimable_index(v), v, Stub("Fertigungsleitsystem"))
    assert unavailable == 0
    # The work is still another statement's: the fact that remains is "other work".
    assert out[0].verdict.detail_key == "figureOnOtherWork"


@pytest.mark.asyncio
@pytest.mark.parametrize("said", [
    "Fertigungsleitsystem gekoppelt, an 14 Anlagen. Eine Kennzahl zum Ergebnis habe ich nicht.",
    "Fertigungsleitsystem an 30 Anlagen gekoppelt. Eine Kennzahl zum Ergebnis habe ich nicht.",  # 30, not 30 %
])
async def test_another_figure_in_the_answer_does_not_lift_the_no_figure_fact(said):
    v = _with_record(said)
    out, _ = await resolve_figure_placements(_results(BULLET), _claimable_index(v), v, Stub("Fertigungsleitsystem"))
    assert out[0].verdict.detail_key == "figureOnUnquantifiedWork"


@pytest.mark.parametrize("said, expected", [(NO_FIGURE, "unquantified"), (STATES_IT, "other_work")])
def test_decide_reads_the_record_against_the_items_own_figure(said, expected):
    v = _with_record(said)
    idx = _claimable_index(v)
    [item] = collect_items(_results(BULLET), idx, v)
    assert item.no_figure, "the record was not offered"
    nf_path = item.no_figure[0][0]
    # the result answer names the figure's home; the work answer decides
    home = item.home[0].path
    ids = {"U1": nf_path, "U2": home}
    assert decide(item, [{"words": "the work", "units": ["U1"]}], ids, ["U2"]) == expected

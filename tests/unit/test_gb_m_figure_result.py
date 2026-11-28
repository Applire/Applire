# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 task 2: the placement check also reads WHAT the figure measures.

Case A: two profile statements hold the same figure value; a document credits
one statement's work with the other statement's result. The work's statement
holds the figure, so a check on the work alone passes it. Rule: a figure is
placed only when ONE of its homes (with that home's own story link) states the
same result, the same measured thing in the same direction, AND, when the
statement names a work, that work. The judge's second answer per item lists
the units that state the same result; code intersects it with the homes (a
fact). The judgement is stubbed here; synthetic persona only."""
from __future__ import annotations

import json
import re

import pytest

from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict
from applire.services.figure_placement import resolve_figure_placements
from applire.services.oracle.audit import _claimable_index

WID = "11111111-1111-1111-1111-111111111111"
TURNAROUND = "Reduced turnaround time from sample to result by 30 %."
APPROVAL = "Introduced an approval process for new interfaces; interface incidents fell by 30 %."


def _vault(achievements, responsibilities=(), stories=None):
    return {
        "personal_info": {"name": "Test Person"},
        "work_experience": [{"id": WID, "role": "Head of IT", "company": "Example Labs Ltd", "start_date": "2019-04",
                             "is_current": True, "achievements": list(achievements),
                             "responsibilities": list(responsibilities)}],
        "signature_stories": stories or [],
    }


TWO_HOMES = _vault([APPROVAL, TURNAROUND], ["Led a team of six employees."])


def _results(text):
    return [ClaimResult(
        claim=Claim(text=text, location="work_history[0].bullets[0]", kind="bullet", source_experience_id=WID),
        verdict=ClaimVerdict(verdict="grounded", checker="numbers", detail="All figures trace to vault evidence.",
                             detail_key="figuresTrace"),
    )]


class Judge:
    """Answers every item: the work = units containing *work*; the result =
    units containing *result* (``None`` leaves the second answer out)."""

    def __init__(self, work=None, result=None, raw_result=None):
        self.work, self.result, self.raw_result = work, result, raw_result
        self.calls, self.prompts, self.kw = 0, [], []

    async def aparse_json(self, prompt, **kw):
        self.calls += 1
        self.prompts.append(prompt)
        self.kw.append(kw)
        units = dict(re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE))
        ids = re.findall(r'^\{"id": "(I\d+)"', prompt, re.MULTILINE)
        works = [{"words": "the work", "units": [u for u, t in units.items() if self.work in t]}] if self.work else []
        items = []
        for i in ids:
            a = {"id": i, "works": works}
            if self.raw_result is not None:
                a["result_units"] = self.raw_result
            elif self.result is not None:
                a["result_words"] = "the result"
                a["result_units"] = [u for u, t in units.items() if self.result in t]
            items.append(a)
        return {"items": items}


async def _run(text, judge, vault=TWO_HOMES):
    out, unavailable = await resolve_figure_placements(_results(text), _claimable_index(vault), vault, judge)
    return out[0].verdict, unavailable


# ── case A ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_case_a_another_statements_result_on_this_work_is_held():
    v, unavailable = await _run("Introduced an approval process for new interfaces, which reduced turnaround by 30 %.",
                                Judge(work="approval process", result="turnaround"))
    assert unavailable == 0
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"
    assert v.detail_params["recorded"] == TURNAROUND, "the card names the statement that holds this result"


@pytest.mark.asyncio
async def test_case_a_the_works_own_result_is_placed():
    v, unavailable = await _run("Introduced an approval process for new interfaces, cutting interface incidents by 30 %.",
                                Judge(work="approval process", result="approval process"))
    assert unavailable == 0 and v.verdict == "grounded"


@pytest.mark.asyncio
async def test_case_a_a_bare_result_one_home_states_is_placed():
    v, _ = await _run("Cut sample-to-result turnaround by 30 %.", Judge(work=None, result="turnaround"))
    assert v.verdict == "grounded"


@pytest.mark.asyncio
async def test_case_a_a_bare_result_no_home_states_is_held():
    v, _ = await _run("Raised laboratory throughput by 30 %.", Judge(work=None, result="no unit says this"))
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"


@pytest.mark.asyncio
@pytest.mark.parametrize("judge", [Judge(work="approval process"), Judge(work="approval process", raw_result=["U99"]),
                                   Judge(work="approval process", raw_result="U1")],
                         ids=["missing", "unknown-id", "not-a-list"])
async def test_case_a_an_unanswered_result_is_incomplete_never_clean(judge):
    v, unavailable = await _run("Introduced an approval process for new interfaces, which reduced turnaround by 30 %.",
                                judge)
    assert unavailable == 1 and v.verdict == "grounded"


@pytest.mark.asyncio
async def test_case_a_a_result_unit_that_is_no_home_does_not_place():
    """The result may be stated only by a home: a unit without the figure that
    names the same measured thing places nothing."""
    vault = _vault([TURNAROUND, APPROVAL], ["Ran the approval process for new interfaces and monitored turnaround weekly."])
    v, _ = await _run("Introduced an approval process for new interfaces, which reduced turnaround by 30 %.",
                      Judge(work="approval process", result="monitored turnaround"), vault=vault)
    assert v.verdict == "misattributed"


@pytest.mark.asyncio
async def test_case_a_a_story_links_its_own_home_only():
    """A story home's work counts for that home's result, never for another home."""
    story = {"title": "Turnaround", "challenge": "Results came late.",
             "mechanism": "Connected the production MES to the laboratory systems.",
             "outcome": "Turnaround time from sample to result fell by 30 %.", "experience_refs": [WID]}
    vault = _vault([APPROVAL], stories=[story])
    text = "Connected the production MES to the laboratory systems, which reduced turnaround by 30 %."
    placed, _ = await _run(text, Judge(work="Connected the production MES", result="Turnaround time"), vault=vault)
    assert placed.verdict == "grounded"
    held, _ = await _run(text, Judge(work="Connected the production MES", result="interface incidents"), vault=vault)
    assert held.verdict == "misattributed"


@pytest.mark.asyncio
async def test_the_second_question_rides_in_the_same_call():
    judge = Judge(work="approval process", result="approval process")
    await _run("Introduced an approval process for new interfaces, cutting interface incidents by 30 %.", judge)
    assert judge.calls == 1
    assert "result_units" in judge.kw[0]["system"]
    assert json.loads([ln for ln in judge.prompts[0].splitlines() if ln.startswith('{"id"')][0])["figure"] == "30 %"

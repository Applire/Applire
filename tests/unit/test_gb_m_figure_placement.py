# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 (ADR-101 amended 2026-11-27): a figure stays on its own achievement.

The figure placement seam reads which work a statement credits with a traced
figure (a judgement, stubbed here) and decides as a fact whether that work is
stated by the figure's own profile statement."""
from __future__ import annotations

import json
import re

import pytest

from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict
from applire.services.figure_placement import collect_items, link_group, resolve_figure_placements
from applire.services.oracle.audit import _claimable_index

WID = "11111111-1111-1111-1111-111111111111"


def _vault(achievements, responsibilities, stories=None, unquantified=None):
    v = {
        "personal_info": {"name": "Test Person"},
        "work_experience": [{
            "id": WID, "role": "Leiterin Labor-IT", "company": "Beispiel Diagnostik GmbH",
            "start_date": "2019-04", "is_current": True,
            "responsibilities": responsibilities, "achievements": achievements,
        }],
        "signature_stories": stories or [],
    }
    if unquantified:
        v["metadata"] = {"unquantified_works": unquantified}
    return v


SPLIT = _vault(
    ["Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt."],
    ["Fertigungsleitsystem an die Laborsysteme gekoppelt, sodass Chargendaten automatisch übernommen werden.",
     "Leitung der Labor-IT mit einem Team von sechs Mitarbeitenden."],
)
JOINED = _vault(
    ["Fertigungsleitsystem an die Laborsysteme gekoppelt; Durchlaufzeit um 30 % verkürzt."],
    ["Leitung der Labor-IT mit einem Team von sechs Mitarbeitenden."],
)
BULLET = ("Connected the production MES with laboratory systems so that batch data is transferred "
          "automatically; sample-to-result turnaround was reduced by 30%.")


def _results(text, location="work_history[0].bullets[0]", kind="bullet", verdict="grounded"):
    return [ClaimResult(
        claim=Claim(text=text, location=location, kind=kind, source_experience_id=WID),
        verdict=ClaimVerdict(verdict=verdict, checker="numbers", detail="All figures trace to vault evidence.",
                             detail_key="figuresTrace"),
    )]


class Stub:
    """Answers every item with the work whose unit text contains *needle*."""

    def __init__(self, needle=None, raw=None, fail=False):
        self.needle, self.raw, self.fail, self.calls = needle, raw, fail, 0

    async def aparse_json(self, prompt, **kw):
        self.calls += 1
        assert kw.get("system") and kw.get("temperature") == 0.0
        if self.fail:
            raise RuntimeError("provider down")
        if self.raw is not None:
            return self.raw
        units = dict(re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE))
        ids = re.findall(r'^\{"id": "(I\d+)"', prompt, re.MULTILINE)
        hit = [u for u, t in units.items() if self.needle and self.needle in t]
        works = [{"words": "the work", "units": hit}] if self.needle else []
        # the result answer (task 2): every listed unit states the same result,
        # so only the work answer decides here (test_gb_m_figure_result reads it)
        return {"items": [{"id": i, "works": works, "result_units": list(units)} for i in ids]}


@pytest.mark.asyncio
async def test_a_figure_written_as_the_result_of_other_work_is_held():
    idx = _claimable_index(SPLIT)
    out, unavailable = await resolve_figure_placements(_results(BULLET), idx, SPLIT, Stub("Fertigungsleitsystem"))
    v = out[0].verdict
    assert unavailable == 0
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"
    assert v.checker == "figure_placement_judgement"
    assert v.detail_params["recorded"].startswith("Durchlaufzeit")


@pytest.mark.asyncio
async def test_the_same_bullet_passes_when_one_statement_holds_work_and_figure():
    idx = _claimable_index(JOINED)
    out, unavailable = await resolve_figure_placements(_results(BULLET), idx, JOINED, Stub("Fertigungsleitsystem"))
    assert unavailable == 0 and out[0].verdict.verdict == "grounded"


@pytest.mark.asyncio
async def test_a_bare_result_bullet_keeps_its_own_figure():
    idx = _claimable_index(SPLIT)
    out, _ = await resolve_figure_placements(
        _results("Reduced sample-to-result turnaround by 30%."), idx, SPLIT, Stub(None))
    assert out[0].verdict.verdict == "grounded"


@pytest.mark.asyncio
async def test_a_story_is_one_link():
    v = _vault([], ["Leitung der Labor-IT."], stories=[{
        "title": "MES-Kopplung", "challenge": "Chargendaten wurden doppelt erfasst.",
        "mechanism": "Fertigungsleitsystem an die Laborsysteme gekoppelt.",
        "outcome": "Durchlaufzeit um 30 % verkürzt.", "experience_refs": [WID]}])
    idx = _claimable_index(v)
    home = [u for u in idx.units if u.path.endswith(".outcome")]
    assert "signature_stories[0].mechanism" in link_group(home, idx)
    out, _ = await resolve_figure_placements(_results(BULLET), idx, v, Stub("Fertigungsleitsystem"))
    assert out[0].verdict.verdict == "grounded"


@pytest.mark.asyncio
async def test_a_stored_no_figure_answer_names_the_hold():
    v = _vault(SPLIT["work_experience"][0]["achievements"], SPLIT["work_experience"][0]["responsibilities"],
               unquantified=[{"entry_id": WID, "statement": "Fertigungsleitsystem gekoppelt. Eine Kennzahl dazu habe ich nicht.",
                              "question": "Ergebnis?", "source": "interview", "date": "2026-11-25"}])
    idx = _claimable_index(v)
    out, _ = await resolve_figure_placements(_results(BULLET), idx, v, Stub("Fertigungsleitsystem"))
    assert out[0].verdict.detail_key == "figureOnUnquantifiedWork"


@pytest.mark.asyncio
@pytest.mark.parametrize("stub", [
    Stub(fail=True),
    Stub(raw={"items": [{"id": "I1", "works": [{"words": "x", "units": ["U99"]}]}]}),  # unknown id
    Stub(raw={"nope": 1}),
    Stub(raw={"items": [{"id": "I1", "works": "none"}]}),
])
async def test_an_unanswered_item_keeps_its_verdict_and_is_counted(stub):
    idx = _claimable_index(SPLIT)
    out, unavailable = await resolve_figure_placements(_results(BULLET), idx, SPLIT, stub)
    assert unavailable == 1
    assert out[0].verdict.verdict == "grounded"


@pytest.mark.asyncio
async def test_no_provider_is_counted_never_clean():
    idx = _claimable_index(SPLIT)
    out, unavailable = await resolve_figure_placements(_results(BULLET), idx, SPLIT, None)
    assert unavailable == 1 and out[0].verdict.verdict == "grounded"


@pytest.mark.asyncio
async def test_only_grounded_statements_are_asked_and_years_are_not_figures():
    idx = _claimable_index(SPLIT)
    stub = Stub("Fertigungsleitsystem")
    out, unavailable = await resolve_figure_placements(
        _results(BULLET, verdict="unbacked") + _results("Since 2019 at Beispiel Diagnostik."), idx, SPLIT, stub)
    assert stub.calls == 0 and unavailable == 0
    assert collect_items(_results("Since 2019 at Beispiel Diagnostik."), idx, SPLIT) == []


@pytest.mark.asyncio
async def test_a_letter_sentence_is_asked_with_its_paragraph():
    idx = _claimable_index(SPLIT)
    letter = {"body": {"paragraphs": ["Intro.",
        "I connected the production MES with the laboratory systems. "
        "These integrations shortened the time from sample to result by 30 percent."]}}
    seen = {}

    class Spy(Stub):
        async def aparse_json(self, prompt, **kw):
            seen["prompt"] = prompt
            return await super().aparse_json(prompt, **kw)

    res = _results("These integrations shortened the time from sample to result by 30 percent.",
                   location="body.paragraphs[1][1]", kind="sentence")
    out, _ = await resolve_figure_placements(res, idx, SPLIT, Spy("Fertigungsleitsystem"), letter_data=letter)
    item = json.loads([l for l in seen["prompt"].splitlines() if l.startswith('{"id"')][0])
    assert "I connected the production MES" in item["paragraph"]
    assert out[0].verdict.verdict == "misattributed"

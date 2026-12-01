# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 seam test: the figure placement judgement runs inside ``audit_document``
for a CV and a letter, its hold survives the delivered report's JSON round trip,
and an unanswered judgement makes that report incomplete (MD-G13)."""
from __future__ import annotations

import re

import pytest

from applire.schemas.oracle import TruthfulnessReport
from applire.services.oracle import incomplete_reason
from applire.services.oracle.selfaudit import build_self_audit_report

WID = "11111111-1111-1111-1111-111111111111"
VAULT = {
    "personal_info": {"name": "Test Person"},
    "work_experience": [{
        "id": WID, "role": "Leiterin Labor-IT", "company": "Beispiel Diagnostik GmbH",
        "start_date": "2019-04", "is_current": True,
        "responsibilities": ["Fertigungsleitsystem an die Laborsysteme gekoppelt, sodass Chargendaten automatisch übernommen werden."],
        "achievements": ["Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt."],
    }],
}
CV = {"summary": "", "work_history": [{
    "id": WID, "role": "Leiterin Labor-IT", "company": "Beispiel Diagnostik GmbH",
    "bullets": ["Connected the production MES with laboratory systems so that batch data is transferred "
                "automatically; sample-to-result turnaround was reduced by 30%.",
                "Reduced sample-to-result turnaround by 30%."]}], "skills": []}
LETTER = {"body": {"paragraphs": [
    "Dear Hiring Manager,",
    "At Beispiel Diagnostik GmbH I connected the production MES with the laboratory systems. "
    "These integrations shortened the time from sample to result by 30 percent."]}}


class Judge:
    """Credits each item to the unit naming the MES coupling, except a bare result."""

    def __init__(self, broken=False):
        self.broken = broken

    async def aparse_json(self, prompt, **kw):
        if "checks every statement in those documents against the profile" in (kw.get("system") or "").lower():
            # ADR-103: the statement call — the mock reader agrees with the comparisons
            from applire.providers.llm.mock import MockLLMProvider

            return await MockLLMProvider().aparse_json(prompt, **kw)
        if "which piece of work is the FIGURE" not in (kw.get("system") or ""):
            return {"items": []}  # every other seam: no usable answer, as a provider outage
        if self.broken:
            return {"items": "x"}
        units = dict(re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE))
        mes = [u for u, t in units.items() if "Fertigungsleitsystem" in t]
        items = []
        for line in prompt.splitlines():
            m = re.match(r'^\{"id": "(I\d+)".*"statement": "([^"]*)"', line)
            if m:
                bare = m.group(2).startswith("Reduced")
                items.append({"id": m.group(1), "works": [] if bare else [{"words": "MES", "units": mes}],
                              "result_units": list(units)})
        return {"items": items}


def _held(report: dict) -> list[dict]:
    return [c for c in report["claims"] if c["verdict"].get("detail_key") == "figureOnOtherWork"]


@pytest.mark.asyncio
async def test_cv_hold_reaches_the_delivered_report():
    rep = await build_self_audit_report(VAULT, tailored_data=CV, provider=Judge(), document_language="en")
    held = _held(rep)
    assert [c["claim"]["location"] for c in held] == ["work_history[0].bullets[0]"]
    model = TruthfulnessReport.model_validate(rep)  # the stored dict's schema seam
    v = next(c.verdict for c in model.claims if c.claim.location == "work_history[0].bullets[0]")
    # ADR-103: the statement call held it — the placement's key and verdict stay, the
    # checker names the call that decided (attribution_round / review_state read it)
    assert v.verdict == "misattributed" and v.checker == "statement_check"
    assert v.detail_key == "figureOnOtherWork"
    assert rep.get("placement_unavailable", 0) == 0


@pytest.mark.asyncio
async def test_letter_hold_reaches_the_delivered_report():
    rep = await build_self_audit_report(VAULT, letter_data=LETTER, provider=Judge(), document_language="en")
    assert any("These integrations" in c["claim"]["text"] for c in _held(rep))


@pytest.mark.asyncio
async def test_an_unanswered_judgement_makes_the_report_incomplete():
    rep = await build_self_audit_report(VAULT, tailored_data=CV, provider=Judge(broken=True), document_language="en")
    assert _held(rep) == []
    assert rep["placement_unavailable"] >= 1
    assert incomplete_reason(rep) is not None

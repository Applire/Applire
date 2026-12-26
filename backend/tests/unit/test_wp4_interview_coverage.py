# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recorded no closes the open members it rules out, and nothing else (787:167; closing only
since 2026-12-26, ADR-100 cl. 9, ruling R2-5). The binding itself: test_b7_g_scoped_denial.py.
What an answer shows is judged by the new-evidence call: tests/unit/test_859_*.

Synthetic data only (an invented German lab-automation vault).
"""
from __future__ import annotations

import copy
import json

import pytest

from applire.services import gap_coverage
from applire.services.interview import coverage_judge as cj

_MES_BULLET = "Kopplung des Fertigungsleitsystems der Reagenzienfertigung an die Laborsysteme."
_TEAM = "Führung eines Teams von vier Technikerinnen in zwei Schichten."

VAULT = {
    "personal_info": {"name": "Mara Testfall"},
    "work_experience": [
        {
            "id": "w-1",
            "company": "Probelabor Nord GmbH",
            "role": "Laborautomatisierung",
            "start_date": "2020-01",
            "is_current": True,
            "responsibilities": [_MES_BULLET, _TEAM],
            "achievements": [],
            "technologies": ["Python"],
        }
    ],
    "skills": [{"name": "Python", "status": "confirmed"}],
    "metadata": {
        "denied_concepts": [{"concept": "SAP PP", "statement": "SAP PP habe ich nie genutzt.",
                             "source": "interview", "date": "2026-11-04", "denial_level": "direct"}],
        # the answers of THIS session wrote both bullets (receipts, ADR-046)
        "enrichment_history": [{
            "id": "rec-1", "source": "interview", "source_session_id": "s-1",
            "timestamp": "2026-11-04T10:00:00Z",
            "changes": [{"section": "work_experience", "field": "responsibilities",
                         "action": "added", "new_value": [_MES_BULLET, _TEAM]}],
        }],
    },
}

JOB = {
    "role_title": "Integration Lead",
    "required_skills": ["MES", "Team leadership", "Kubernetes"],
    "nice_to_have_skills": ["TOGAF"],
    "keywords": ["Python"],
    "seniority_level": "senior",
    "company_culture_signals": [],
    "language_requirement": None,
    "scope_requirements": [{"requirement": "Budget", "jd_quote": "a budget of 2m"}],
}


def _row(concept, status, *, sources=("required",), quote=None, **extra):
    row = {
        "concept": concept,
        "surface_forms": [concept],
        "sources": list(sources),
        "fit_weight": 1.0 if "required" in sources else 0.5,
        "status": status,
        "claimable": status in ("direct", "partial"),
        "evidence": "before",
        "jd_phrase": f"You know {concept}.",
        "narrative_backed": False,
    }
    if quote:
        row["backing"] = {"quote": quote, "instrument": "quote"}
    row.update(extra)
    return row


def _ledger():
    return [
        _row("MES", "gap"),
        _row("Team leadership", "partial", quote="Führung eines Teams", adjacent_evidence="leads shifts"),
        _row("Kubernetes", "gap"),
        _row("TOGAF", "gap", sources=("nice_to_have",)),
        _row("Python", "direct", sources=("keyword",), quote="Python", narrative_backed=True),
    ]


class FakeProvider:
    """Records each call's prompt; answers with the classifications given."""

    def __init__(self, classifications=None, *, raises=None):
        self.classifications = classifications or []
        self.raises = raises
        self.calls: list[dict] = []

    async def aparse_json(self, prompt, **kwargs):
        self.calls.append({"prompt": prompt, **kwargs})
        if self.raises:
            raise self.raises
        return {"classifications": copy.deepcopy(self.classifications)}


def _cls(requirement, status, quote=None, reason="judged"):
    c = {"requirement": requirement, "status": status, "reason": reason, "surface_forms": [requirement]}
    if quote:
        c["evidence_quote"] = quote
    return c


def _by(ledger):
    return {r["concept"]: r for r in ledger}


async def _run(ledger, members, provider, vault=VAULT):
    return await cj.close_ruled_out_members(
        ledger, members, job_inputs=JOB, profile_json=vault, provider=provider
    )


# --- targets & prompt -------------------------------------------------------


@pytest.mark.asyncio
async def test_the_call_classifies_only_the_open_members_deciding_rows_in_their_own_lists():
    prov = FakeProvider([])
    await _run(_ledger(), ["MES", "Team leadership", "Python"], prov)
    assert len(prov.calls) == 1
    prompt = prov.calls[0]["prompt"]
    req = json.loads(prompt.split("REQUIREMENTS")[-1][prompt.split("REQUIREMENTS")[-1].index("{"):].rsplit("}", 1)[0] + "}")
    # Python is direct (covered) — not re-judged; the open ones keep their list
    assert req == {"required": ["MES", "Team leadership"], "nice_to_have": [], "keywords": []}
    # the JOB ANALYSIS block is narrowed too (no second, contradicting list) and
    # carries no scope bars (their own floor, never lifted here)
    assert '"Kubernetes"' not in prompt and '"TOGAF"' not in prompt and "a budget of 2m" not in prompt
    # the gap analysis's own system prompt — one judge for Q1 (ADR-066)
    from applire.prompts.gap_analysis import SYSTEM_PROMPT

    assert SYSTEM_PROMPT in prov.calls[0]["system"]


@pytest.mark.asyncio
async def test_no_open_target_means_no_call():
    prov = FakeProvider([])
    out, closed = await _run(_ledger(), ["Python"], prov)
    assert prov.calls == [] and closed == [] and out == _ledger()


@pytest.mark.asyncio
async def test_without_a_recorded_no_there_is_no_call():
    vault = copy.deepcopy(VAULT)
    vault["metadata"]["denied_concepts"] = []
    prov = FakeProvider([])
    out, closed = await _run(_ledger(), ["MES"], prov, vault=vault)
    assert prov.calls == [] and closed == [] and out == _ledger()


@pytest.mark.asyncio
async def test_a_met_verdict_with_a_verified_quote_raises_nothing():
    prov = FakeProvider([_cls("MES", "direct", _MES_BULLET), _cls("Team leadership", "direct", _TEAM)])
    out, closed = await _run(_ledger(), ["MES", "Team leadership"], prov)
    assert len(prov.calls) == 1 and closed == [] and out == _ledger()


@pytest.mark.asyncio
async def test_a_provider_failure_changes_nothing():
    prov = FakeProvider(raises=RuntimeError("boom"))
    out, closed = await _run(_ledger(), ["MES"], prov)
    assert closed == [] and out == _ledger()


@pytest.mark.asyncio
async def test_the_input_ledger_is_not_mutated():
    ledger = _ledger()
    before = copy.deepcopy(ledger)
    prov = FakeProvider([_cls("MES", "direct", _MES_BULLET)])
    await _run(ledger, ["MES"], prov)
    assert ledger == before

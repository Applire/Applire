# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MD-SG18 (precedent GB-27 / MD-G13 under ADR-103 "the call decides").

A placement item or a cross-language text item that did not answer, on a statement
the statement check then DECIDED, does not make the audit incomplete: the call read
the statement against the profile and decided it. A seam item on a statement the call
never decided still makes the audit incomplete, and so does the call's own failure.
"Uncertain" is an answer and is never counted.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from applire.prompts import statement_check as sc
from applire.prompts.oracle_judgement import ORACLE_JUDGEMENT_SYSTEM_PROMPT
from applire.services.oracle import audit_document, incomplete_reason
from applire.services.oracle import statement_check as stc

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_oracle_letter_placement import FOREIGN, PROFILE, _letter  # noqa: E402
from test_oracle_placement_unavailable import CASES, FAILURES, FOREIGN_2, _Down, _each, _verdict  # noqa: E402


class _WithCall:
    """The seams' double plus the statement call: ``reply`` for every statement
    ("backed", "timeout" raises, "garbage" is no reply)."""

    def __init__(self, seams, reply="backed", per=None):
        self.seams, self.reply, self.per = seams, reply, per or {}
        self.placement_calls = 0
        self.asked: list[str] = []

    @property
    def model(self):
        return "double"

    async def aparse_json(self, prompt, system=None, **kw):
        if sc.is_statement_check_system(system):
            self.asked.append(prompt)
            reply = next((r for k, r in self.per.items() if k in prompt.split("Statement:", 1)[-1].split("\n", 1)[0]),
                         self.reply)
            if reply == "timeout":
                raise asyncio.TimeoutError()
            if reply == "garbage":
                return {"mock": True}
            return {"analysis": "double", "verdict": reply, "profile_entry": ""}
        try:
            return await self.seams.aparse_json(prompt, system=system, **kw)
        finally:
            self.placement_calls = getattr(self.seams, "placement_calls", 0)


@pytest.fixture(autouse=True)
def _fresh_cache():
    stc._CACHE.clear()
    yield
    stc._CACHE.clear()


def _decided(v):
    return bool((v.detail_params or {}).get("statement_check_replies"))


async def _letter_audit(failure, lang, *, reply="backed", statement_check=True):
    profile, letter, doc_lang, needle = CASES[lang]
    prov = _WithCall(_Down(FAILURES[failure] if isinstance(failure, str) else failure), reply)
    report = await audit_document("cover_letter", profile, letter_data=letter, provider=prov,
                                  document_language=doc_lang, statement_check=statement_check)
    return report, prov, needle


@pytest.mark.parametrize("lang", ["en", "de"])
@pytest.mark.parametrize("failure", list(FAILURES))
@pytest.mark.asyncio
async def test_an_unanswered_placement_on_a_statement_the_call_decided_is_a_complete_audit(failure, lang):
    report, prov, needle = await _letter_audit(failure, lang)
    assert prov.placement_calls == 1, "the placement judge was never asked"
    assert _decided(_verdict(report, needle)), "the call did not decide the statement"
    assert report.placement_unavailable == 0
    assert incomplete_reason(report) is None


@pytest.mark.parametrize("failure", ["timeout", "citation_drop"])
@pytest.mark.asyncio
async def test_without_the_call_an_unanswered_placement_still_makes_the_audit_incomplete(failure):
    report, prov, needle = await _letter_audit(failure, "en", statement_check=False)
    assert not _decided(_verdict(report, needle))
    assert report.placement_unavailable == 1
    assert incomplete_reason(report) == "placement_unavailable"


@pytest.mark.parametrize("reply", ["timeout", "garbage"])
@pytest.mark.asyncio
async def test_the_calls_own_failure_still_makes_the_audit_incomplete(reply):
    report, prov, needle = await _letter_audit("citation_drop", "en", reply=reply)
    assert prov.asked, "the call was never asked"
    assert not _decided(_verdict(report, needle))
    assert incomplete_reason(report) == "placement_unavailable"
    assert report.placement_unavailable >= 1


@pytest.mark.asyncio
async def test_each_unanswered_item_is_counted_on_its_own_statement():
    """Two placements unanswered; the call decides one statement and gives no reply on
    the other: the undecided one counts twice (its item and the call), the decided one never."""
    prov = _WithCall(_Down(FAILURES["malformed_item"]), per={"mentor": "garbage"})
    report = await audit_document("cover_letter", PROFILE, letter_data=_letter(FOREIGN, FOREIGN_2), provider=prov,
                                  document_language="en", statement_check=True)
    assert _decided(_verdict(report, "I also built Prometheus"))
    assert not _decided(_verdict(report, "mentor"))
    assert report.statement_check_unavailable == 1
    assert report.placement_unavailable == 2


@pytest.mark.parametrize("answer", ["uncertain", False])
@pytest.mark.asyncio
async def test_uncertain_stays_an_answer_with_the_call_on(answer):
    report, prov, needle = await _letter_audit(
        _each(lambda c: {"corresponds": answer, "vault_quote": ""}), "en", reply="timeout")
    # The call failed on every statement: incomplete for THAT reason only, never for the answer.
    assert report.statement_check_unavailable >= 1
    assert report.placement_unavailable == report.statement_check_unavailable


# ── the cross-language text item (ADR-068 cl. 2a, RULING T-5) ───────────────


class _TextJudge:
    """The judgement double of the text attachment: "invented" quotes a line no
    offered unit holds (a dropped citation), "raise" fails the call."""

    def __init__(self, answer):
        self.answer = answer

    async def aparse_json(self, prompt, system=None, **kw):
        if system != ORACLE_JUDGEMENT_SYSTEM_PROMPT:
            return {}
        if self.answer == "raise":
            raise RuntimeError("provider down")
        import re
        items = re.findall(r"^ITEM (\d+) \(mode: (\w+)\):", prompt, re.M)
        return {"items": [{"index": int(i), "corresponds": True if mode == "backing" else "uncertain",
                           "vault_quote": "steht so nirgends im Profil"} for i, mode in items]}


_PROFILE = {
    "personal_info": {"name": "Lena Beispiel"},
    "work_experience": [{
        "id": "w-vd", "company": "Veltrup Diagnostik GmbH", "role": "Leiterin Labor-IT",
        "start_date": "2019-01", "is_current": True,
        "achievements": ["Automatisierte End-to-End-Tests für alle Systemkopplungen aufgebaut, die vor jedem Release laufen."],
    }],
    "skills": [], "languages": [{"language": "Deutsch", "level": "Muttersprache"}],
}
_BULLET = "Built automated end-to-end tests for all system couplings, executed before every release."
_CV = {"contact": {"name": "Lena Beispiel"}, "summary": "", "skills": [], "education": [], "certifications": [],
       "languages": [], "work_history": [{"id": "w-vd", "company": "Veltrup Diagnostik GmbH",
                                           "role": "Leiterin Labor-IT", "start_date": "2019-01",
                                           "end_date": "heute", "bullets": [_BULLET]}]}


@pytest.fixture
def text_seam_on(monkeypatch):
    import applire.services.oracle.audit as A
    monkeypatch.setattr(A, "CROSS_LANGUAGE_TEXT_SEAM_ON", True)


async def _cv_audit(answer, *, reply="backed", statement_check=True):
    prov = _WithCall(_TextJudge(answer), reply)
    report = await audit_document("cv", _PROFILE, tailored_data=_CV, provider=prov, document_language="en",
                                  statement_check=statement_check)
    return report, _verdict(report, "Built automated end-to-end tests")


@pytest.mark.parametrize("answer", ["invented", "raise"])
@pytest.mark.asyncio
async def test_an_unanswered_text_item_on_a_statement_the_call_decided_is_a_complete_audit(text_seam_on, answer):
    report, v = await _cv_audit(answer)
    assert _decided(v)
    assert report.placement_unavailable == 0 and incomplete_reason(report) is None


@pytest.mark.parametrize("answer", ["invented", "raise"])
@pytest.mark.asyncio
async def test_without_the_call_an_unanswered_text_item_still_makes_the_audit_incomplete(text_seam_on, answer):
    report, v = await _cv_audit(answer, statement_check=False)
    assert not _decided(v)
    assert incomplete_reason(report) == "placement_unavailable"

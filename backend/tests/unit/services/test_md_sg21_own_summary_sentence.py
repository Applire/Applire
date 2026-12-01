# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MD-SG21 (precedent SG-21, ADR-062 cl. 1): a CV summary statement EQUAL to a sentence of
the person's own ``professional_summary`` (in the document's language) is backed by
code, without a call.

Equality only: case-folded, runs of non-word characters collapsed. No translation, no
containment, no "most words". Summary statements only. A limit or denial of the person
named in the sentence, or any fixed check that flagged it, sends it to the call (or
leaves it to the rule) exactly as before."""
from __future__ import annotations

import asyncio

import pytest

from applire.prompts import statement_check as sc
from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict
from applire.services.oracle import statement_check as stc
from applire.services.oracle.audit import audit_document

OWN = "Backend engineer with 8 years of experience designing and operating Python services for data-heavy products."
SECOND = "Strong focus on relational data modelling, API design and reliability."
PROFILE = {
    "professional_summary": {"en": f"{OWN} {SECOND}", "de": "Backend-Entwickler mit 8 Jahren Erfahrung in Python-Diensten."},
    "work_experience": [{"id": "w1", "role": "Backend Engineer", "company": "Cargonaut", "start_date": "2015-10",
                         "responsibilities": ["Designed and operated Python services."], "technologies": ["Python"]}],
    "skills": [{"name": "Python", "status": "confirmed"}],
    "metadata": {"denied_concepts": [
        {"concept": "Kubernetes", "date": "2026-11-30", "source": "interview", "statement": "No Kubernetes in production."},
    ]},
}


class Calls:
    model = "double"

    def __init__(self, reply="not_backed"):
        self.reply, self.asked = reply, []

    async def aparse_json(self, prompt, *, system=None, **kw):
        if not sc.is_statement_check_system(system):
            return {}  # the employer-part and reason-language calls: no answer, nothing changes
        self.asked.append(prompt.split("Statement: ", 1)[-1].split("\n", 1)[0])
        return {"analysis": "The profile does not record this.", "verdict": self.reply, "profile_entry": ""}


@pytest.fixture(autouse=True)
def _fresh_cache():
    stc._CACHE.clear()
    yield
    stc._CACHE.clear()


def _r(text, location="summary[0]", verdict="grounded", key=None, checker="grounding"):
    return ClaimResult(claim=Claim(text=text, location=location, kind="sentence"),
                       verdict=ClaimVerdict(verdict=verdict, checker=checker, detail_key=key))


def _run(results, *, kind="cv", lang="en", profile=PROFILE, ledger=None, prov=None):
    prov = prov or Calls()
    out, unchecked = asyncio.run(stc.apply_statement_check(
        results, document_kind=kind, document_language=lang, profile=profile, provider=prov, keyword_ledger=ledger))
    assert unchecked == 0
    return out, prov


@pytest.mark.parametrize("text", [
    OWN,
    OWN.upper(),
    "Backend engineer — with 8 years of experience, designing and operating Python services for data-heavy products",
])
def test_a_summary_sentence_equal_to_the_persons_own_is_backed_without_a_call(text):
    out, prov = _run([_r(text)])
    assert prov.asked == []
    v = out[0].verdict
    assert (v.verdict, v.checker) == ("grounded", "grounding")  # already grounded: the receipt stays
    assert v.detail_params["statement_check"] == "own_summary"


def test_an_ungrounded_equal_sentence_gets_the_backed_verdict_and_keeps_its_comparison():
    out, prov = _run([_r(OWN, verdict="unverifiable", key="noCloseEvidence")])
    v = out[0].verdict
    assert prov.asked == []
    assert (v.verdict, v.checker, v.detail_key) == ("grounded", "statement_check", "statementBacked")
    assert v.detail_params["statement_check"] == "own_summary" and v.detail_params["comparison"] == "noCloseEvidence"


@pytest.mark.parametrize("text", [
    OWN.replace("8 years", "12 years"),                    # not equal: more years
    OWN.replace(" for data-heavy products", ""),            # contained in the sentence, not equal
    f"{OWN} {SECOND}",                                      # two sentences joined
    "Backend engineer with 8 years of experience designing Python services for data-heavy products.",  # most words
])
def test_anything_but_equality_goes_to_the_call(text):
    out, prov = _run([_r(text)])
    assert set(prov.asked) == {text}
    assert out[0].verdict.detail_key == "statementNotBacked"


def test_the_summary_in_another_language_is_not_compared():
    out, prov = _run([_r(OWN)], lang="de")  # the person's German summary differs; no translation
    assert set(prov.asked) == {OWN}


def test_a_plain_string_summary_is_compared():
    out, prov = _run([_r(SECOND)], profile={**PROFILE, "professional_summary": f"{OWN} {SECOND}"})
    assert prov.asked == []


def test_a_bullet_equal_to_a_summary_sentence_goes_to_the_call():
    out, prov = _run([_r(OWN, location="work_history[0].bullets[0]")])
    assert set(prov.asked) == {OWN}


def test_a_letter_sentence_goes_to_the_call():
    out, prov = _run([_r(OWN, location="body.paragraphs[1][0]")], kind="cover_letter")
    assert set(prov.asked) == {OWN}


def test_a_limit_of_the_person_named_in_the_sentence_sends_it_to_the_call():
    text = "Platform engineer running Kubernetes clusters."
    profile = {**PROFILE, "professional_summary": {"en": text}}
    out, prov = _run([_r(text)], profile=profile)
    assert set(prov.asked) == {text}


def test_a_denied_posting_term_named_in_the_sentence_sends_it_to_the_call():
    ledger = [{"concept": "data-heavy products", "status": "denied", "surface_forms": []}]
    out, prov = _run([_r(OWN)], ledger=ledger)
    assert prov.asked != [] or out[0].verdict.verdict == "unbacked"
    assert out[0].verdict.detail_params.get("statement_check") != "own_summary"


def test_a_flag_the_call_decides_goes_to_the_call():
    out, prov = _run([_r(OWN, verdict="inflated", key="skillNoEvidence")])
    assert set(prov.asked) == {OWN}


def test_a_flag_held_by_a_fixed_rule_stays_held_and_is_not_asked():
    out, prov = _run([_r(OWN, verdict="unbacked", key="tenureExceedsVault", checker="numbers")])
    assert prov.asked == []
    assert out[0].verdict.verdict == "unbacked" and "statement_check" not in (out[0].verdict.detail_params or {})


def test_through_the_audit_the_persons_own_summary_sentence_asks_nothing():
    cv = {"summary": OWN, "work_history": [{"id": "w1", "role": "Backend Engineer", "company": "Cargonaut",
                                            "start_date": "2015-10", "bullets": ["Designed and operated Python services."]}],
          "skills": ["Python"]}
    prov = Calls(reply="backed")
    rep = asyncio.run(audit_document("cv", PROFILE, tailored_data=cv, provider=prov, document_language="en",
                                     statement_check=True))
    assert OWN not in prov.asked
    [row] = [c for c in rep.claims if c.claim.location == "summary[0]"]
    assert row.verdict.verdict == "grounded" and row.verdict.detail_params["statement_check"] == "own_summary"


def test_a_letter_line_at_a_summary_location_still_goes_to_the_call():
    out, prov = _run([_r(OWN, location="summary[0]")], kind="cover_letter")
    assert set(prov.asked) == {OWN}

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adversarial probes for MD-SG21 (own summary sentence backed by code).

Expectation from the claim: a statement is accepted without a call only when it is
EQUAL to a sentence of the person's own summary. A statement that states more (a
different quantity, a different language name) is not equal and goes to the call."""
from __future__ import annotations

import asyncio

import pytest

from applire.prompts import statement_check as sc
from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict
from applire.services.oracle import statement_check as stc


class Calls:
    model = "double"

    def __init__(self):
        self.asked = []

    async def aparse_json(self, prompt, *, system=None, **kw):
        if not sc.is_statement_check_system(system):
            return {}
        self.asked.append(prompt.split("Statement: ", 1)[-1].split("\n", 1)[0])
        return {"analysis": "x", "verdict": "not_backed", "profile_entry": ""}


@pytest.fixture(autouse=True)
def _fresh():
    stc._CACHE.clear()
    yield
    stc._CACHE.clear()


def _profile(summary, **extra):
    return {"professional_summary": summary, "work_experience": [], "skills": [], "metadata": {}, **extra}


def _run(text, summary, *, lang="en", location="summary[0]", kind="cv"):
    prov = Calls()
    r = ClaimResult(claim=Claim(text=text, location=location, kind="sentence"),
                    verdict=ClaimVerdict(verdict="grounded", checker="grounding"))
    out, _ = asyncio.run(stc.apply_statement_check([r], document_kind=kind, document_language=lang,
                                                   profile=_profile(summary), provider=prov))
    return out[0].verdict, prov


@pytest.mark.parametrize("own,stated", [
    ("Backend engineer with 10 years of experience in Python.", "Backend engineer with 10+ years of experience in Python."),
    ("Backend engineer with strong C and Python skills.", "Backend engineer with strong C++ and Python skills."),
    ("Backend engineer with strong C and Python skills.", "Backend engineer with strong C# and Python skills."),
    ("Engineer who managed budgets of 5 million euros.", "Engineer who managed budgets of 5 million euros+."),
])
def test_a_sentence_stating_more_than_the_own_one_is_not_equal(own, stated):
    v, prov = _run(stated, own)
    assert prov.asked, f"accepted without a call: {v.detail_params}"


def test_a_missing_document_language_does_not_read_every_language():
    own = {"en": "Backend engineer with solid Python skills.", "de": "Backend-Ingenieur mit soliden Python-Kenntnissen."}
    v, prov = _run("Backend-Ingenieur mit soliden Python-Kenntnissen.", own, lang=None)
    assert prov.asked


def test_cover_letter_never_uses_the_own_summary():
    own = "Backend engineer with solid Python skills."
    v, prov = _run(own, own, kind="cover_letter", location="summary[0]")
    assert (v.detail_params or {}).get("statement_check") != "own_summary"


def test_a_summary_given_as_list_does_not_raise_or_back():
    v, prov = _run("Backend engineer with solid Python skills.", ["Backend engineer with solid Python skills."])
    assert v is not None


def test_decimal_point_is_not_a_space():
    own = "Reduced the error rate by 1.5 percent."
    v, prov = _run("Reduced the error rate by 1 5 percent.", own)
    # equal keys: the stated text prints a different figure ("1 5")
    assert prov.asked


def test_other_section_location_is_never_backed():
    own = "Backend engineer with solid Python skills."
    for loc in ("experience[0].bullets[0]", "summary", "summary[0].x", "xsummary[0]"):
        v, prov = _run(own, own, location=loc)
        assert (v.detail_params or {}).get("statement_check") != "own_summary", loc


from applire.services.oracle.audit import audit_document  # noqa: E402


@pytest.mark.parametrize("own,stated", [
    ("Backend engineer with 10 years of experience in Python services.", "Backend engineer with 10+ years of experience in Python services."),
    ("Backend engineer with strong C and Python skills in services.", "Backend engineer with strong C++ and Python skills in services."),
])
def test_real_audit_path_stated_more_reaches_the_call(own, stated):
    profile = _profile({"en": own}, work_experience=[{"id": "w1", "role": "Backend Engineer", "company": "Cargonaut",
                                                       "start_date": "2015-10", "responsibilities": ["Built services."],
                                                       "technologies": ["Python", "C"]}],
                       skills=[{"name": "Python", "status": "confirmed"}, {"name": "C", "status": "confirmed"}])
    cv = {"summary": stated, "work_experience": [{"id": "w1", "role": "Backend Engineer", "company": "Cargonaut",
                                                   "start_date": "2015-10", "bullets": ["Built services."]}],
          "skills": ["Python"]}
    prov = Calls()
    rep = asyncio.run(audit_document("cv", profile, tailored_data=cv, provider=prov, document_language="en",
                                     statement_check=True))
    [row] = [c for c in rep.claims if c.claim.location == "summary[0]"]
    assert (row.verdict.detail_params or {}).get("statement_check") != "own_summary", (row.claim.text, row.verdict)

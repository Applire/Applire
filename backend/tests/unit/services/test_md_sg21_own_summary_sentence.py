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
    OWN[:-1],                                    # O-10: one trailing terminator is ignored
    "  Backend engineer with 8 years of  experience designing and operating Python services for data-heavy products. ",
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
    # O-10: punctuation inside the sentence is part of what it says
    "Backend engineer \u2014 with 8 years of experience, designing and operating Python services for data-heavy products",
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



# ── O-10: the strict key (only typographic variants of one character, case, whitespace
#    and one trailing terminator are ignored; every other character counts) ──

@pytest.mark.parametrize("own,stated", [
    ("Engineer with 10 years of experience.", "Engineer with 10+ years of experience."),
    ("Engineer with 10 years of experience.", "Engineer with over 10 years of experience."),
    ("Engineer with strong C skills.", "Engineer with strong C++ skills."),
    ("Engineer with strong C skills.", "Engineer with strong C# skills."),
    ("Reduced the error rate by 1.5 percent.", "Reduced the error rate by 1,5 percent."),
    ("Reduced the error rate by 1.5 percent.", "Reduced the error rate by 15 percent."),
    ("Reduced the error rate by 1,5 percent.", "Reduced the error rate by 1.5 percent."),
    ("Non-smoker with a driving licence.", "Non smoker with a driving licence."),
    ("Shift lead (deputy) for the night shift.", "Shift lead for the night shift."),
    ("Shift lead for the night shift.", "Shift lead (deputy) for the night shift."),
    ("Engineer with 10 years of experience.", "Senior engineer with 10 years of experience."),
    ("Engineer with 10 years of experience.", "Engineer with 10 years of experience.."),
    ("Engineer with 10 years of experience.", "Engineer with 10 years of experience!?"),
    ("Engineer with 10/12 shifts.", "Engineer with 10 12 shifts."),
    ("Support engineer for 24/7 operations.", "Support engineer for 247 operations."),
    ("Engineer, mentor and team lead.", "Engineer mentor and team lead."),
    ("Cut costs by 10% per year.", "Cut costs by 10 per year."),
    ("Non-smoker with a driving licence.", "Nonsmoker with a driving licence."),
    ("Shift lead (deputy) for the night shift.", "Shift lead deputy for the night shift."),
])
def test_a_statement_that_differs_by_any_other_character_goes_to_the_call(own, stated):
    out, prov = _run([_r(stated)], profile={**PROFILE, "professional_summary": {"en": own}})
    assert set(prov.asked) == {stated}


@pytest.mark.parametrize("own,stated", [
    ("Engineer with 10 years of experience.", "Engineer with 10 years of experience"),            # trailing period
    ("Engineer with 10 years of experience!", "Engineer with 10 years of experience."),            # one terminator each
    ("Engineer known as the \u201cfixer\u201d of legacy code.", 'Engineer known as the "fixer" of legacy code.'),
    ("Engineer who is the team\u2019s go-to person.", "Engineer who is the team's go-to person."),
    ("Ingenieur, im Team \u201eder Fixer\u201c genannt.", 'Ingenieur, im Team "der Fixer" genannt.'),
    ("Engineer for Python\u2013Go services.", "Engineer for Python-Go services."),                  # the dash family
    ("Engineer with 10\u00a0years of experience.", "Engineer with 10 years of experience."),        # no-break space
    ("Ingenieurin f\u0075\u0308r Medizintechnik.", "Ingenieurin f\u00fcr Medizintechnik."),         # NFC
])
def test_typographic_variants_of_one_character_are_equal(own, stated):
    out, prov = _run([_r(stated)], profile={**PROFILE, "professional_summary": {"en": own}})
    assert prov.asked == []
    assert out[0].verdict.detail_params["statement_check"] == "own_summary"


def test_a_per_language_summary_without_a_document_language_compares_nothing():
    out, prov = _run([_r(OWN)], lang=None)
    assert set(prov.asked) == {OWN}


def test_a_plain_string_summary_without_a_document_language_is_compared():
    out, prov = _run([_r(OWN)], lang=None, profile={**PROFILE, "professional_summary": OWN})
    assert prov.asked == []


def test_a_withdrawn_limit_does_not_send_the_sentence_to_the_call_a_standing_one_does():
    text = "Platform engineer running Kubernetes clusters."
    limit = {"concept": "Kubernetes", "date": "2026-11-30", "source": "interview", "statement": "No Kubernetes."}
    for withdrawn, asked in ((True, set()), (False, {text})):
        stc._CACHE.clear()
        entry = {**limit, **({"withdrawn_at": "2026-12-01"} if withdrawn else {})}
        profile = {**PROFILE, "professional_summary": {"en": text}, "metadata": {"denied_concepts": [entry]}}
        out, prov = _run([_r(text)], profile=profile)
        assert set(prov.asked) == asked, withdrawn


@pytest.mark.parametrize("own,stated", [
    ("Engineer with 10 years of experience in Python services.", "Engineer with 10+ years of experience in Python services."),
    ("Engineer with strong C skills in Python services.", "Engineer with strong C# skills in Python services."),
    ("Engineer who cut costs by 1.5 percent in Python services.", "Engineer who cut costs by 1,5 percent in Python services."),
    ("Engineer (deputy) for Python services.", "Engineer for Python services."),
])
def test_through_the_audit_a_statement_saying_more_reaches_the_call(own, stated):
    profile = {**PROFILE, "professional_summary": {"en": own}}
    cv = {"summary": stated, "work_history": [{"id": "w1", "role": "Backend Engineer", "company": "Cargonaut",
                                                "start_date": "2015-10", "bullets": ["Designed and operated Python services."]}],
          "skills": ["Python"]}
    prov = Calls(reply="backed")
    rep = asyncio.run(audit_document("cv", profile, tailored_data=cv, provider=prov, document_language="en",
                                     statement_check=True))
    [row] = [c for c in rep.claims if c.claim.location == "summary[0]"]
    assert (row.verdict.detail_params or {}).get("statement_check") != "own_summary"
    assert stated in prov.asked

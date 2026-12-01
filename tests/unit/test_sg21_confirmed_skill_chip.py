# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ruling SG-21: a CV skill chip equal to a confirmed profile skill (case-folded) is
backed by code without a call, unless one of the person's own limit statements names
that skill; then it goes to the call as before. "Confirmed" is the profile's
``status="confirmed"``, never ``unconfirmed`` or ``denied``. The one computed exception
to "every statement is judged by the call" (ADR-103, ADR-062 clause 1)."""
from __future__ import annotations

import asyncio

import pytest

from applire.prompts import statement_check as sc
from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict
from applire.services.oracle import statement_check as stc


class _Recorder:
    model = "double"

    def __init__(self, reply: str = "not_backed") -> None:
        self.reply = reply
        self.statements: list[str] = []

    async def aparse_json(self, prompt, *, system=None, **kw):
        assert system == sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV
        self.statements.append(prompt.split("Statement: ", 1)[-1].split("\n", 1)[0])
        return {"analysis": "double", "verdict": self.reply, "profile_entry": ""}


@pytest.fixture(autouse=True)
def _fresh_cache():
    stc._CACHE.clear()
    yield
    stc._CACHE.clear()


def _chip(text: str, i: int = 0, verdict: str = "grounded", key: str | None = None) -> ClaimResult:
    return ClaimResult(claim=Claim(text=text, location=f"skills[{i}]", kind="skill"),
                       verdict=ClaimVerdict(verdict=verdict, checker="grounding", detail_key=key))


def _profile(skills, denied=()):
    return {
        "work_experience": [{"id": "w1", "role": "Instructional Designer", "company": "Dreisam Pflege",
                             "start_date": "2021-03", "responsibilities": ["Built courses in Rise."]}],
        "skills": list(skills),
        "metadata": {"denied_concepts": list(denied)},
    }


def _run(results, profile, provider):
    return asyncio.run(stc.apply_statement_check(
        results, document_kind="cv", document_language="en", profile=profile, provider=provider,
        tailored_data={"skills": [r.claim.text for r in results]}))


def test_a_chip_equal_to_a_confirmed_skill_is_backed_without_a_call():
    prov = _Recorder()
    out, unchecked = _run([_chip("payment settlement")],
                          _profile([{"name": "Payment Settlement", "status": "confirmed"}]), prov)
    assert prov.statements == [] and unchecked == 0
    v = out[0].verdict
    assert v.verdict == "grounded" and v.detail_params.get("statement_check") == "confirmed_skill"


def test_a_chip_a_limit_statement_names_goes_to_the_call():
    prov = _Recorder()
    denied = [{"concept": "produktiver Einsatz von Articulate Storyline", "source": "interview",
               "statement": "Storyline habe ich nur in der Testversion ausprobiert."}]
    out, _ = _run([_chip("Articulate Storyline")],
                  _profile([{"name": "Articulate Storyline", "status": "confirmed"}], denied), prov)
    assert prov.statements == ["Articulate Storyline"] * len(prov.statements) and prov.statements
    assert out[0].verdict.detail_key == "statementNotBacked"


def test_a_limit_statement_names_the_skill_in_its_own_words():
    prov = _Recorder()
    denied = [{"concept": "e-learning authoring in production", "source": "interview",
               "statement": "I have only tried Articulate Storyline in the trial version."}]
    _run([_chip("Articulate Storyline")], _profile([{"name": "Articulate Storyline", "status": "confirmed"}], denied), prov)
    assert prov.statements


def test_a_withdrawn_limit_no_longer_sends_the_chip_to_the_call():
    prov = _Recorder()
    denied = [{"concept": "Articulate Storyline", "statement": "Never used it.", "withdrawn_at": "2026-12-01"}]
    _run([_chip("Articulate Storyline")], _profile([{"name": "Articulate Storyline", "status": "confirmed"}], denied), prov)
    assert prov.statements == []


@pytest.mark.parametrize("status", ["unconfirmed", "denied", None])
def test_only_the_confirmed_state_counts(status):
    prov = _Recorder()
    entry = {"name": "Kafka"} if status is None else {"name": "Kafka", "status": status}
    _run([_chip("Kafka")], _profile([entry]), prov)
    assert prov.statements, status


def test_a_chip_that_only_contains_a_confirmed_skill_goes_to_the_call():
    prov = _Recorder()
    _run([_chip("IFRS (Übungsbewertungen)")], _profile([{"name": "IFRS", "status": "confirmed"}]), prov)
    assert prov.statements


def test_a_word_inside_another_word_is_not_a_limit_naming_the_skill():
    prov = _Recorder()
    denied = [{"concept": "Gopher protocol", "statement": "No."}]
    _run([_chip("Go")], _profile([{"name": "Go", "status": "confirmed"}], denied), prov)
    assert prov.statements == []


def test_only_cv_skill_chips_are_exempt():
    prov = _Recorder()
    r = ClaimResult(claim=Claim(text="Payment Settlement", location="summary[0]", kind="sentence"),
                    verdict=ClaimVerdict(verdict="unverifiable", checker="grounding", detail_key="noCloseEvidence"))
    _run([r], _profile([{"name": "Payment Settlement", "status": "confirmed"}]), prov)
    assert prov.statements


def test_a_rule_that_stays_still_holds_an_equal_chip():
    """A flag the call does not decide is never asked and never released by SG-21."""
    prov = _Recorder()
    held = _chip("Kafka", verdict="unbacked", key="deniedTermNamed")
    out, _ = _run([held], _profile([{"name": "Kafka", "status": "confirmed"}]), prov)
    assert prov.statements == [] and out[0].verdict.detail_key == "deniedTermNamed"

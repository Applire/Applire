# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MD-SG26 (re-probe R8): a letter sentence that states the person's own limit with
"not yet" and a "but …" tail was held twice:

1. the denied-term rule (ADR-103 cl. 6b): the clause splitter read the adverb "yet" in
   "not yet" as a contrast and cut the negation off the term's segment;
2. the invented-limit fact (#664): the clause names ONE object, "reference designs for
   integration platforms", whose head is the denied concept and whose other part the
   person holds; the compound rule took the two parts only side by side.

The fixes: "yet" stays a boundary except right after "not", "n't" or "never"; one closed
preposition may join the two parts of one object. A denied term claimed as the person's
own still holds, in any language pair, and a lack of a held item stays invented."""
from __future__ import annotations

import asyncio

import pytest

from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict
from applire.services.limit_grounding import COMPOUND_LINKS, ungrounded_limits
from applire.services.oracle import extract as ex
from applire.services.oracle.statement_check import apply_denied_term_rule

LEDGER = [
    {"concept": "Reference designs", "status": "denied", "surface_forms": ["Reference designs"],
     "denied_by": "Referenzdesigns für Integrationsplattformen"},
    {"concept": "Integration platforms", "status": "direct", "surface_forms": ["Integration platforms"]},
    {"concept": "LIMS integration", "status": "direct", "surface_forms": ["LIMS integration"]},
]
DENIED = [{"concept": "Referenzdesigns für Integrationsplattformen", "date": "2026-12-01", "source": "interview",
           "denial_level": "direct",
           "statement": "Referenzdesigns für Integrationsplattformen habe ich bisher nicht erstellt."}]
R8 = ("I have not yet created reference designs for integration platforms, but my LIMS integration through a "
      "central platform and interface strategy provide relevant experience to build on.")


def _rule_holds(text: str) -> bool:
    r = ClaimResult(claim=Claim(text=text, location="body.paragraphs[0][0]", kind="sentence"),
                    verdict=ClaimVerdict(verdict="grounded", checker="grounding"))
    return apply_denied_term_rule([r], LEDGER)[0].verdict.detail_key == "deniedTermNamed"


def _limits(text: str) -> list[str]:
    return [f.concept for f in ungrounded_limits({"body": {"paragraphs": [text]}}, LEDGER, DENIED)]


# ── the probe rows (o/report-o9.md §5) ──

@pytest.mark.parametrize("text,held,limits", [
    (R8, False, []),
    ("I have not created reference designs for integration platforms, but my LIMS integration gives me a base.",
     False, []),
    ("I haven't yet created reference designs for integration platforms, but my LIMS work is a base.", False, []),
    ("I have never yet created reference designs for integration platforms, but my LIMS work is a base.", False, []),
    # complements: the denied term claimed as hers still holds (English sentence, German denial)
    ("At Veltrup I created reference designs for integration platforms.", True, []),
    ("I have not yet led a large team, but I created reference designs for integration platforms at Veltrup.",
     True, []),
    ("I have not yet led a large team yet I created reference designs for integration platforms at Veltrup.",
     True, []),
    # complements: a lack of an item the person holds stays an invented limit
    ("I have not yet worked with integration platforms, but I know LIMS.", False, ["Integration platforms"]),
    ("I have not created reference designs or worked with integration platforms.", False, ["Integration platforms"]),
])
def test_the_probe_rows(text, held, limits):
    assert _rule_holds(text) is held
    assert _limits(text) == limits


# ── the splitter ──

@pytest.mark.parametrize("text,segments", [
    ("I have not yet created reference designs", ["I have not yet created reference designs"]),
    ("I haven't yet created reference designs", ["I haven't yet created reference designs"]),
    ("I have never yet created reference designs", ["I have never yet created reference designs"]),
    ("I led no team yet I created reference designs", ["I led no team", "I created reference designs"]),
    ("I have not led a team, but I created X", ["I have not led a team", "but I created X"]),
])
def test_yet_is_a_boundary_except_right_after_a_negation(text, segments):
    assert ex._ID_SEGMENT_SPLIT_RE.split(text) == segments


def test_the_identifier_rule_reads_a_not_yet_limit_as_a_denial():
    """The #701 sibling on the same splitter: an identifier the person says they have not
    yet worked with is inside the denial; one claimed after "yet" (a contrast) is not."""
    assert ex.named_in_denial_segment("I have not yet worked with ISO 13485, but I introduced audits.", "13485")
    assert not ex.named_in_denial_segment("I led no audit yet I introduced ISO 13485 controls.", "13485")


def test_the_keyword_reading_reads_a_not_yet_limit_as_a_denial():
    """The D-4b sibling: every occurrence after the negation, in its own segment."""
    assert ex.form_in_denial_segment("I have not yet created reference designs, but I built APIs.", "reference designs")
    assert not ex.form_in_denial_segment("I led no team yet I created reference designs.", "reference designs")


# ── the compound links ──

@pytest.mark.parametrize("link", COMPOUND_LINKS)
def test_every_link_joins_one_object(link):
    assert _limits(f"I have not created reference designs {link} integration platforms.") == []


def test_a_german_compound_with_fuer_is_one_object():
    ledger = [{"concept": "Referenzdesigns", "status": "denied", "surface_forms": ["Referenzdesigns"]},
              {"concept": "Integrationsplattformen", "status": "direct", "surface_forms": ["Integrationsplattformen"]}]
    text = "Referenzdesigns für Integrationsplattformen habe ich noch nicht erstellt."
    assert [f.concept for f in ungrounded_limits({"body": {"paragraphs": [text]}}, ledger, [])] == []


def test_two_words_between_the_parts_are_two_objects():
    assert _limits("I have not created reference designs nor integration platforms.") == ["Integration platforms"]


# ── seams: the letter's v2 findings and the audit ──

def test_r8_through_the_letters_v2_findings():
    from applire.services.cover_letter import _letter_v2_findings

    letter = {"salutation": "Dear Ms Berger,", "body": {"paragraphs": [R8]}, "closing": "Kind regards,"}
    found = _letter_v2_findings(letter, profile_json={"metadata": {"denied_concepts": DENIED}},
                                keyword_ledger=LEDGER, denied_concepts=DENIED)
    assert [f for f in found if f.family == "limit"] == []
    letter["body"]["paragraphs"] = ["I have not yet worked with integration platforms, but I know LIMS."]
    found = _letter_v2_findings(letter, profile_json={"metadata": {"denied_concepts": DENIED}},
                                keyword_ledger=LEDGER, denied_concepts=DENIED)
    assert [f.subjects for f in found if f.family == "limit"] == [("Integration platforms",)]


class _Calls:
    model = "double"

    async def aparse_json(self, prompt, *, system=None, **kw):
        from applire.prompts import statement_check as sc

        if sc.is_statement_check_system(system):
            return {"analysis": "The profile records this.", "verdict": "backed", "profile_entry": ""}
        return {}  # triage and the other seams: no answer, the sentence is audited


PROFILE = {
    "work_experience": [{"id": "w1", "role": "Leiterin Labor-IT", "company": "Veltrup Diagnostik GmbH",
                         "start_date": "2019-04",
                         "responsibilities": ["Connected the LIMS to SAP S/4HANA through a central integration platform."],
                         "technologies": ["LIMS", "SAP S/4HANA"]}],
    "metadata": {"denied_concepts": DENIED},
}


@pytest.mark.parametrize("text,held", [
    (R8, False),
    ("At Veltrup I created reference designs for integration platforms.", True),
])
def test_r8_through_the_audit(text, held):
    from applire.services.oracle.audit import audit_document

    rep = asyncio.run(audit_document("cover_letter", PROFILE, letter_data={"body": {"paragraphs": [text]}},
                                     provider=_Calls(), document_language="en", keyword_ledger=LEDGER,
                                     statement_check=True))
    keys = [c.verdict.detail_key for c in rep.claims]
    assert ("deniedTermNamed" in keys) is held

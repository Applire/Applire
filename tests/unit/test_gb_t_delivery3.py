# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers delivery run 3 (WP-T): the delivered sentences, with
synthetic names, as regression fixtures for the Oracle's truth checks."""
from __future__ import annotations

import pytest

from applire.services.oracle import audit as A

NURSE_VAULT = {
    "personal_info": {"name": "Mira Quell", "email": "mira@example.org"},
    "professional_summary": {"en": "Intensive care nurse with seven years of acute-care experience, calm and "
                                   "structured in handovers and in the care of ventilated adult patients."},
    "work_experience": [
        {"id": "w-sa", "company": "St. Aldric's Hospital Trust", "role": "Staff Nurse, Adult Intensive Care Unit",
         "start_date": "2021-03", "is_current": True,
         "achievements": [
             "Care of ventilated patients, invasive monitoring (arterial/CVC), vasoactive infusions and CRRT in a Level 3 ICU.",
             "Structured handovers for one or two level-3 patients at every shift change.",
             "Preceptor for newly qualified nurses.",
             "Member of the deteriorating-patient response team, including NEWS2 escalation on the ward.",
             "Acted as the unit's link nurse for pressure-injury prevention and supported two audit cycles.",
         ]},
        {"id": "w-sw", "company": "St. Aldric's Hospital Trust", "role": "Senior Staff Nurse, Surgical Ward",
         "start_date": "2018-01", "end_date": "2021-02",
         "achievements": ["Post-operative care for general and orthopaedic surgery."]},
    ],
    "skills": [{"name": "CRRT"}],
    "languages": [{"language": "English", "level": "Native"}],
}

LETTER = {
    "body": {"paragraphs": [
        "At St. Aldric's Hospital Trust, as Staff Nurse, Adult Intensive Care Unit, I care for ventilated "
        "patients in a Level 3 ICU, using invasive monitoring, vasoactive infusions and CRRT. I provide "
        "structured handovers for one or two level-3 patients at every shift change. I am also a preceptor "
        "for newly qualified nurses.",
    ]},
}


@pytest.mark.asyncio
async def test_a_letter_naming_a_saints_hospital_keeps_its_employer_for_every_sentence():
    """Delivered letter (St. Aldate's, synthetic here): the splitter broke at "St.",
    the claim began "Aldric's Hospital Trust…" and every later sentence named no
    employer (attributionUnresolved)."""
    rep = await A.audit_document("cover_letter", NURSE_VAULT, letter_data=LETTER, provider=None,
                                 document_language="en", entailment=False)
    texts = [c.claim.text for c in rep.claims]
    assert not any(t.startswith("Aldric") or t.rstrip().endswith("At St.") for t in texts), texts
    assert [c.claim.text[:40] for c in rep.claims if c.verdict.detail_key == "attributionUnresolved"] == []


# ── finding 2: a regulated designation the profile records is not a job title ──

from applire.services.oracle.posting_words import posting_title_unheld, unheld_titles  # noqa: E402

RN_SUMMARY = ("Registered Nurse with 7 years of acute-care experience across India and the UK, "
              "including 4 years in adult intensive care.")
RN_POSTING = ["Registered Nurse — Intensive Care Unit (m/f/d)"]


def _vault(certs=(), degrees=(), headline=None, roles=("Staff Nurse, Adult Intensive Care Unit",)):
    return {
        "personal_info": {"name": "Mira Quell", **({"headline": headline} if headline else {})},
        "work_experience": [{"id": f"w{i}", "company": "St. Aldric's Hospital Trust", "role": r}
                            for i, r in enumerate(roles)],
        "certifications": [{"name": c} for c in certs],
        "education": [{"degree": d} for d in degrees],
    }


@pytest.mark.parametrize("vault", [
    _vault(certs=["NMC Registered Nurse (Adult)"]),
    _vault(certs=["Registered Nurse"]),
    _vault(headline="RN / Registered Nurse — Intensive Care"),
])
def test_a_designation_the_profile_records_as_a_qualification_is_not_a_title_claim(vault):
    """Delivered CV (synthetic here): the summary's "Registered Nurse" was held as a
    title no position holds; the profile records it as a licence (and headline)."""
    assert posting_title_unheld(RN_SUMMARY, vault, RN_POSTING) is None


def test_a_designation_the_profile_does_not_record_is_still_held():
    assert posting_title_unheld(RN_SUMMARY, _vault(certs=["Advanced Life Support (ALS)"]), RN_POSTING) == "registered nurse"


@pytest.mark.parametrize("text,posting,vault", [
    ("Bilanzbuchhalterin mit zehn Jahren Erfahrung im Konzernabschluss.", ["Bilanzbuchhalter (m/w/d)"],
     _vault(certs=["Geprüfte Bilanzbuchhalterin (IHK)"], roles=("Buchhalterin",))),
    ("Industriemeister mit Erfahrung in der Fertigungssteuerung.", ["Industriemeister (m/w/d)"],
     _vault(degrees=["Industriemeister Metall (IHK)"], roles=("Schichtleiter",))),
    ("Staatlich anerkannte Erzieherin mit Leitungserfahrung.", ["Erzieherin (m/w/d)"],
     _vault(degrees=["Staatlich anerkannte Erzieherin"], roles=("Gruppenleitung Kita",))),
])
def test_german_designations_recorded_as_qualifications_are_not_title_claims(text, posting, vault):
    assert posting_title_unheld(text, vault, posting) is None
    bare = {**vault, "certifications": [], "education": []}
    assert posting_title_unheld(text, bare, posting) is not None


@pytest.mark.parametrize("cert,posting", [
    ("Certified Scrum Product Owner (CSPO)", "Product Owner (m/w/d)"),
    ("Professional Scrum Master I", "Scrum Master"),
    ("Projektmanagement-Fachmann (IPMA Level D)", "Projektmanager (m/w/d)"),
])
def test_a_certificate_that_only_contains_a_role_name_does_not_make_it_held(cert, posting):
    """A role name inside a certificate's name is no designation of the person."""
    title = posting.split(" (")[0]
    text = f"{title} mit fünf Jahren Erfahrung in agilen Teams."
    assert posting_title_unheld(text, _vault(certs=[cert], roles=("Softwareentwickler",)), [posting]) is not None


@pytest.mark.parametrize("certs,held", [([{"name": "NMC Registered Nurse (Adult)"}], []), ([], ["titleNotHeld"])])
@pytest.mark.asyncio
async def test_the_composer_summary_naming_the_recorded_licence_is_not_held(certs, held):
    vault = {**NURSE_VAULT, "certifications": certs}
    cv = {"contact": {"name": "Mira Quell"}, "summary": RN_SUMMARY, "skills": [], "languages": [],
          "work_history": [{"id": "w-sa", "company": "St. Aldric's Hospital Trust",
                            "role": "Staff Nurse, Adult Intensive Care Unit", "start_date": "2021-03",
                            "is_current": True, "bullets": []}]}
    rep = await A.audit_document("cv", vault, tailored_data=cv, provider=None, document_language="en",
                                 entailment=False, posting_titles=tuple(RN_POSTING))
    assert [c.verdict.detail_key for c in rep.claims if c.claim.location.startswith("summary")
            and c.verdict.detail_key == "titleNotHeld"] == held

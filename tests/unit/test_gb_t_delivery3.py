# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers delivery run 3 (WP-T): the delivered sentences, with
synthetic names, as regression fixtures for the Oracle's truth checks."""
from __future__ import annotations

import pytest

from applire.services.oracle import audit as A

NURSE_VAULT = {
    "personal_info": {"name": "Mira Quell", "email": "mira@example.org"},
    "work_experience": [
        {"id": "w-sa", "company": "St. Aldric's Hospital Trust", "role": "Staff Nurse, Adult Intensive Care Unit",
         "start_date": "2021-03", "is_current": True,
         "achievements": [
             "Care of ventilated patients, invasive monitoring (arterial/CVC), vasoactive infusions and CRRT in a Level 3 ICU.",
             "Structured handovers for one or two level-3 patients at every shift change.",
             "Preceptor for newly qualified nurses.",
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

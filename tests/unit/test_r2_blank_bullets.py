# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Delivery run 2026-12-26, D-2: the writer model returned an empty bullet; it was stored
and printed as a gap in the CV."""

import pytest

from applire.schemas.cv import TailoredEducationEntry, TailoredProjectEntry, TailoredWorkEntry


@pytest.mark.parametrize("entry", [TailoredWorkEntry, TailoredProjectEntry, TailoredEducationEntry])
def test_a_bullet_without_text_is_dropped_and_the_order_stays(entry):
    assert entry(bullets=["A", "", "  \n", None, "\u00a0", "B "]).bullets == ["A", "B "]


def test_a_stored_cv_with_an_empty_bullet_prints_no_gap():
    from applire.schemas.cv import TailoredCVData
    from applire.services.office_export.cv_docx import render_cv_docx
    from io import BytesIO

    from docx import Document

    stored = {
        "contact": {"name": "Jana Beispiel"},
        "work_history": [{"company": "Klinikum", "role": "Pflegefachkraft", "bullets": ["Nachtdienst", ""]}],
    }
    data = TailoredCVData.model_validate(stored)
    doc = Document(BytesIO(render_cv_docx(data, lang="de", accent_color="#12233E")))
    bullets = [p.text for p in doc.paragraphs if p.style.name.lower().startswith("list")]
    assert bullets == ["Nachtdienst"]

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 (ADR-101 amended 2026-11-27, cl. 4): the work the person said has no figure
reaches the CV writer and its review source, under its own header; a withdrawn
record and an empty list add nothing."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_cv_generation_stated_limits_wiring import _LEDGER, _profile_json, _run_render_cv_background  # noqa: E402

from applire.services.vault_evidence import render_no_figure_block  # noqa: E402

REC = {"id": "r1", "entry_id": "w1", "works": ["Built and owned the RAG pipeline data layer."],
       "statement": "A figure for that I do not have.", "source": "interview", "date": "2026-11-25"}


def test_the_block_names_the_entry_the_work_and_the_words():
    block = render_no_figure_block(_profile_json(metadata={"unquantified_works": [REC]}))
    assert block.startswith("=== WORK THE CANDIDATE HAS NO FIGURE FOR")
    assert "Northwind Labs · ML Engineer: Built and owned the RAG pipeline data layer." in block
    assert '"A figure for that I do not have."' in block
    assert "never write that there is no figure (DEL-1)" in block


@pytest.mark.parametrize("meta", [{}, {"unquantified_works": []},
                                  {"unquantified_works": [dict(REC, withdrawn_at="2026-11-26")]}])
def test_nothing_to_say_adds_nothing(meta):
    assert render_no_figure_block(_profile_json(metadata=meta)) == ""


@pytest.mark.asyncio
async def test_the_cv_writer_and_its_review_source_receive_it():
    fallback, review = await _run_render_cv_background(
        profile_json=_profile_json(metadata={"unquantified_works": [REC]}), ledger=_LEDGER)
    assert "WORK THE CANDIDATE HAS NO FIGURE FOR" in fallback["stated_limits_block"]
    assert "A figure for that I do not have." in review["source"]

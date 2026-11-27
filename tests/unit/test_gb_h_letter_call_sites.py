# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (WP-H), letter half: the call sites of the point-class call and of the
letter's code facts, through the real render paths (CV and letter).

* the CV terminal review and the letter's terminal review hand the class call the
  profile the document was written from;
* the letter's review-only round declares its code facts by key, so they stay code facts
  on the card and never reach the class call.

These two call-site changes sit in the writer files (``services/cv.py``,
``services/cover_letter.py``) and land with them; until they do, the tests below are
expected to fail (strict)."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))
sys.path.insert(0, str(Path(__file__).parent))

import test_letter_v2 as lv2  # noqa: E402
from test_letter_v2 import _site_prompt_without_the_shared_context, db, v2  # noqa: E402,F401

_PENDING_CALL_SITES = pytest.mark.xfail(
    strict=True,
    reason="lands with the writer-file change (gate-blockers h/patches/01 and 02); remove this marker then",
)


def _spy():
    import applire.services.point_class as pc

    real = pc.classify_open_points
    calls: list[dict] = []

    async def spy(outcome, **kw):
        calls.append({"outcome": outcome, **kw})
        return await real(outcome, **kw)

    return patch.object(pc, "classify_open_points", spy), calls


async def _letter_after_condense(db):
    condensed = lv2._draft(lv2._ENGLISH_BODY)
    verdict = {"approved": False, "issues": [
        {"severity": "blocking", "issue": "The condense dropped the HGB closing claim."}]}
    ids = await lv2._seed(db)
    spy, calls = _spy()
    with spy:
        rec = await lv2._run(db, ids, payload=condensed, pages=2, review_verdict=verdict)
    return rec, calls


@_PENDING_CALL_SITES
@pytest.mark.asyncio
async def test_the_letter_terminal_review_hands_the_class_call_its_profile(db, v2):  # noqa: F811
    _rec, calls = await _letter_after_condense(db)
    assert calls
    for c in calls:
        assert isinstance(c.get("profile"), dict) and c["profile"].get("work_experience") is not None


@_PENDING_CALL_SITES
@pytest.mark.asyncio
async def test_the_letters_review_only_code_facts_are_declared_by_their_check(db, v2):  # noqa: F811
    from applire.prompts.point_class import POINT_CLASS_SYSTEM_PROMPT, POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT
    from applire.services.terminal_review_outcome import build_terminal_review_check

    rec, _calls = await _letter_after_condense(db)
    outcome = rec["audit"]["terminal_review"]
    page = [t for t in outcome.blocking_issues if t.startswith("[letter.page_length]")]
    assert page and (page[0], "letter.page_length") in outcome.check_issues
    class_prompts = [p for p, s in rec["systems"] if s in (POINT_CLASS_SYSTEM_PROMPT, POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT)]
    assert class_prompts and all("[letter.page_length]" not in p for p in class_prompts)
    notes = build_terminal_review_check(outcome, document="cover_letter").notes
    assert ("code", "letter.page_length") in [(n.kind, n.key) for n in notes]

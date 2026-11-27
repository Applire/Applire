# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (WP-H), CV half: the call sites of the point-class call and of the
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

import test_cv_terminal_review as cvt  # noqa: E402
from test_cv_terminal_review import db  # noqa: E402,F401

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


@_PENDING_CALL_SITES
@pytest.mark.asyncio
async def test_the_cv_terminal_review_hands_the_class_call_its_profile(db):  # noqa: F811
    ids = await cvt._seed(db)
    captured: list = []
    spy, calls = _spy()
    with spy:
        await cvt._run_pipeline(
            db, ids, captured=captured,
            review_fake=cvt._fake_review_settling(
                captured, settled_draft=lambda d: d,
                blocking=("The summary should surface the 12-person team lead.",),
            ),
        )
    assert calls, "the class call ran"
    profile = calls[-1].get("profile")
    assert isinstance(profile, dict) and profile.get("work_experience"), calls[-1].keys()



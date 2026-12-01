# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ruling SG-20 at the letter generation loop: the truth round's audit and the
delivered report's audit both hand the posting's job context to the statement call
(``cover_letter._letter_truth_audit`` at its two call sites)."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_outcome_critic_integration import _run_generation, db, seeded  # noqa: E402,F401

JC = ["Builds conveyor systems for airports"]


@pytest.mark.asyncio
async def test_the_letter_loop_and_its_delivered_audit_read_the_job_context(seeded):  # noqa: F811
    from applire.services.oracle import statement_check as stc

    db_, job, _profile, _cv, cl = seeded
    job.job_context = JC
    await db_.commit()
    seen: list = []
    real = stc.apply_statement_check

    async def spy(results, **kw):
        seen.append(kw.get("job_context"))
        return await real(results, **kw)

    stc._CACHE.clear()
    with patch("applire.services.oracle.statement_check.apply_statement_check", new=spy):
        await _run_generation(db_, job, cl, [{"findings": []}])
    stc._CACHE.clear()
    assert len(seen) >= 2 and all(s == JC for s in seen), seen

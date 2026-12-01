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


@pytest.mark.parametrize("part,held", [("employer", False), ("candidate", True)])
@pytest.mark.asyncio
async def test_the_generated_letters_audit_runs_the_employer_part_call(seeded, part, held):  # noqa: F811
    """MD-SG12 at the letter generation door: a statement the call holds in the
    delivered letter's audit gets the employer-part call; only "employer" leaves it
    unheld, as the chip."""
    import test_outcome_critic_integration as oci

    from applire.prompts.statement_part import STATEMENT_PART_SYSTEM_PROMPT
    from applire.services.oracle import statement_check as stc

    db_, job, _profile, _cv, cl = seeded
    asked: list[str] = []
    base = oci._mock_provider

    def wrapped(side_effect):
        prov = base(side_effect)
        inner = prov.aparse_json.side_effect

        async def answer(prompt, *, system=None, **kw):
            if system == STATEMENT_PART_SYSTEM_PROMPT:
                asked.append(prompt)
                return {"part": part}
            if oci._STATEMENT_CALL in (system or "").lower() and "ISO-9001" in prompt.split("Statement: ", 1)[-1][:300]:
                return {"analysis": "not in the profile", "verdict": "not_backed", "profile_entry": ""}
            return await inner(prompt, system=system, **kw)

        prov.aparse_json.side_effect = answer
        return prov

    stc._CACHE.clear()
    stc._PART_CACHE.clear()
    with patch.object(oci, "_mock_provider", wrapped):
        await _run_generation(db_, job, cl, [{"findings": []}])
    stc._CACHE.clear()
    stc._PART_CACHE.clear()
    await db_.refresh(cl)
    claims = (cl.truthfulness_report or {}).get("claims") or []
    keys = [c["verdict"].get("detail_key") for c in claims if "ISO-9001" in c["claim"]["text"]]
    assert asked, "the employer-part call never ran at the generation door"
    assert ("statementNotBacked" in keys) is held
    assert ("statementCannotTell" in keys) is (not held)

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An import's merge that timed out is tried once more (GB-28 step 1, WP-V).

Gate set on gpt-6-luna@eu: 5 of 158 merge calls ended at the 180-second timeout,
2 of them imports (a LinkedIn upload, a CV pasted at the agent door); neither was
redone. A timeout was never retried (RULING B4-4, written for an interview turn,
where the person's resend is the retry). An import has no turn to resend: its
merge is tried once more, and a second failure fails the import as before
(job ``failed`` with ``llm_timeout``; the agent door's "not saved" error), so the
person is told and nothing is half-merged. Interview turns keep B4-4.
"""
from __future__ import annotations

from typing import Any

import pytest

from applire.exceptions import LLMTimeoutError, ReconcileFailedError
from applire.schemas.profile import MasterProfileData, Skill
from applire.services.profile.import_jobs import classify_import_error
from applire.services.profile.reconcile.engine import reconcile
from applire.services.profile.reconcile.import_bridge import reconcile_import

IMPORT_SOURCES = ("cv_upload", "cv_paste", "linkedin_import", "xing_import")
TURN_SOURCES = ("interview", "agent_interview", "testimony")


class _Queue:
    """Returns (or raises) one queued item per call; counts calls."""

    def __init__(self, items: list[Any]) -> None:
        self.items = list(items)
        self.calls = 0

    async def aparse_json(self, prompt: str, **kwargs: Any) -> Any:
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


_EMPTY = {"ops": [], "ambiguities": [], "denials": []}


@pytest.mark.asyncio
@pytest.mark.parametrize("source", IMPORT_SOURCES)
async def test_an_import_merge_that_timed_out_is_tried_once_more(source: str) -> None:
    provider = _Queue([LLMTimeoutError("timed out after 180s"), dict(_EMPTY)])
    await reconcile(MasterProfileData(), {"skills": []}, source, provider)
    assert provider.calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("source", IMPORT_SOURCES)
async def test_a_second_timeout_fails_the_import_with_its_own_code(source: str) -> None:
    second = LLMTimeoutError("timed out after 180s")
    provider = _Queue([LLMTimeoutError("timed out after 180s"), second, dict(_EMPTY)])
    with pytest.raises(ReconcileFailedError) as info:
        await reconcile(MasterProfileData(), {"skills": []}, source, provider)
    assert provider.calls == 2
    assert info.value.__cause__ is second
    assert classify_import_error(info.value) == "llm_timeout"


@pytest.mark.asyncio
@pytest.mark.parametrize("source", TURN_SOURCES)
async def test_a_turn_keeps_b4_4_no_retry_on_a_timeout(source: str) -> None:
    provider = _Queue([LLMTimeoutError("timed out after 180s"), dict(_EMPTY)])
    with pytest.raises(ReconcileFailedError):
        await reconcile(MasterProfileData(), "info", source, provider)
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_seam_the_import_bridge_retries_the_timed_out_merge() -> None:
    """The import doors (browser upload, agent `import_cv`, LinkedIn) all merge
    through `reconcile_import`; its call reaches the core with the import source."""
    existing = MasterProfileData(skills=[Skill(name="Python", status="confirmed")])
    incoming = MasterProfileData(skills=[Skill(name="SQL", status="confirmed")])
    payload = {"ops": [{"op": "upsert_skill", "name": "SQL", "said": "SQL", "category": "technical"}],
               "ambiguities": [], "denials": []}
    provider = _Queue([LLMTimeoutError("timed out after 180s"), payload] + [dict(_EMPTY)] * 5)
    result = await reconcile_import(existing, incoming, "cv_paste", provider)
    assert provider.calls >= 2
    assert "SQL" in [s.name for s in result.merged_profile.skills]

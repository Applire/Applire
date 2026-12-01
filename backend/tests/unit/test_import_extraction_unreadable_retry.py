# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The CV import's extraction call: a repeated answer is read, an unreadable reply is
asked once more (gate run 1, 2026-12-01; RULING SG-9's reason applied to the
extraction call, MD-SG18).

Gate run 1: marcus1's CV import failed at the EXTRACTION call (not the merge) with
"reply holds a second JSON value after the first"; the job ended ``invalid_document``
("Wir konnten diese Datei nicht lesen"), ``retried = false``, and the person uploaded
the same file again by hand, which worked. The merge already retries any failure once
(R2-13) and a timeout once on an import (SG-9); the extraction call retried nothing
but a truncation or timeout (into the segmented path). SG-9's reason (the person
should not upload again for a transient failure) holds for an unreadable reply on a
document import: the single extraction call is asked ONCE more; a second unreadable
reply fails the import as before, with the same code and copy.

Seams: the real ``RequestyProvider.aparse_json`` body (transport faked) under the
real ``extract_with_fallback``, which every import door calls (CV upload, MCP
``import_cv``, the LinkedIn/XING text doors). Fixture:
``tests/files/gate1_repeated_reply/cv_extraction.txt`` (provenance in its README).
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from applire.config import settings
from applire.exceptions import LLMResponseParseError, LLMTimeoutError
from applire.services.profile import extract_segmented
from applire.services.profile.extract_segmented import extract_with_fallback
from applire.services.profile.import_jobs import classify_import_error

_FILES = Path(__file__).resolve().parents[3] / "tests" / "files" / "gate1_repeated_reply"
_CAPTURED = (_FILES / "cv_extraction.txt").read_text(encoding="utf-8")
_FIRST = json.JSONDecoder().raw_decode(_CAPTURED)[0]
_GOOD = {"personal_info": {"name": "Erika Example"}, "work_experience": []}
# Two DIFFERENT answers: unreadable outside the merge (R2-13).
_UNREADABLE = json.dumps(_GOOD) + "\n" + json.dumps({**_GOOD, "skills": []})


def _requesty(monkeypatch, replies):
    monkeypatch.setattr(settings, "requesty_model", "m")
    with patch("openai.AsyncOpenAI"):
        from applire.providers.llm.requesty import RequestyProvider
        p = RequestyProvider(api_key="test-key")
    p._parse_json = AsyncMock(side_effect=list(replies))
    return p


@pytest.fixture(autouse=True)
def _single_call_path(monkeypatch):
    monkeypatch.setattr(extract_segmented, "_should_segment_extraction_upfront", AsyncMock(return_value=False))


async def _extract(provider):
    return await extract_with_fallback("CV text", provider, system="sys", user_prompt="cv")


@pytest.mark.asyncio
async def test_the_captured_repeated_reply_is_read_in_one_call(monkeypatch) -> None:
    p = _requesty(monkeypatch, [_CAPTURED])
    assert await _extract(p) == _FIRST
    assert p._parse_json.await_count == 1


@pytest.mark.asyncio
async def test_an_unreadable_reply_is_asked_once_more(monkeypatch) -> None:
    p = _requesty(monkeypatch, [_UNREADABLE, json.dumps(_GOOD)])
    assert await _extract(p) == _GOOD
    assert p._parse_json.await_count == 2


@pytest.mark.asyncio
async def test_a_second_unreadable_reply_fails_the_import_as_before(monkeypatch) -> None:
    p = _requesty(monkeypatch, [_UNREADABLE, _UNREADABLE, json.dumps(_GOOD)])
    with pytest.raises(LLMResponseParseError) as info:
        await _extract(p)
    assert p._parse_json.await_count == 2  # one retry, never a third call
    # Same code, same copy as today ("Wir konnten diese Datei nicht lesen").
    assert classify_import_error(info.value) == "invalid_document"


@pytest.mark.asyncio
async def test_a_timeout_still_takes_the_segmented_path(monkeypatch) -> None:
    p = _requesty(monkeypatch, [LLMTimeoutError("t")])
    seg = AsyncMock(return_value=_GOOD)
    monkeypatch.setattr(extract_segmented, "extract_profile_segmented", seg)
    assert await _extract(p) == _GOOD
    assert p._parse_json.await_count == 1
    seg.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_retry_that_times_out_takes_the_segmented_path(monkeypatch) -> None:
    p = _requesty(monkeypatch, [_UNREADABLE, LLMTimeoutError("t")])
    seg = AsyncMock(return_value=_GOOD)
    monkeypatch.setattr(extract_segmented, "extract_profile_segmented", seg)
    assert await _extract(p) == _GOOD
    assert p._parse_json.await_count == 2
    seg.assert_awaited_once()

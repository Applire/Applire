# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The session message route never answers an unreadable model reply with a bare 409.

Gate run on gpt-6-luna@eu: twice the question writer's reply held a second JSON
object, the provider raised ``LLMResponseParseError`` (a ``json.JSONDecodeError``,
so a ``ValueError``), and the route's ``ValueError`` arm answered 409 with the
exception text and logged nothing; the web showed an unnamed error and the
person resent. The turn commits once, after its question is written, so nothing
was saved: the route now answers 503 ``answer_not_saved`` (the copy the gaps page
already shows: resend the same answer) and logs one WARNING line naming the
session and the error class, never the answer. A plain ``ValueError`` keeps 409
and is logged too.

Run:
    LLM_PROVIDER=mistral DATABASE_URL=sqlite+aiosqlite:///:memory: PYTHONPATH=backend \\
      python3 -m pytest tests/unit/test_session_message_unreadable_reply.py -q
"""
import copy
import logging
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).parent))
from test_r2_13_interview_not_saved import (  # noqa: E402,F401 — the shared harness + fixture
    _ANSWER,
    _ENGINE,
    _empty_engine,
    _provider,
    _seed,
    db,
)

_LOGGER = "applire.routers.session"


async def _post(session, record, writer):
    from applire.routers.session import post_message
    from applire.schemas.session import SessionMessageRequest

    user = MagicMock()
    user.id = None
    with (
        patch(_ENGINE, new=_empty_engine()),
        patch("applire.services.session.question_generator_with_profile", new=writer),
        patch("applire.services.session._cluster_question", new=writer),
    ):
        with pytest.raises(HTTPException) as info:
            await post_message(
                record.id, SessionMessageRequest(message=_ANSWER), session, _provider(), user
            )
    return info.value


@pytest.mark.asyncio
async def test_an_unreadable_question_reply_is_answer_not_saved_not_a_bare_409(db, caplog):
    from applire.exceptions import LLMResponseParseError

    session, _factory = db
    record, _profile = await _seed(session)
    exc = LLMResponseParseError(
        "Requesty reply holds a second JSON value after the first",
        '{"question": "a"} {"question": "b"}', 18, second_value=True,
    )
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        err = await _post(session, record, AsyncMock(side_effect=exc))

    assert err.status_code == 503
    assert err.detail["error_code"] == "answer_not_saved"
    assert err.detail["turn_state"] == "not_saved"
    lines = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert len(lines) == 1
    assert "LLMResponseParseError" in lines[0] and str(record.id) in lines[0]
    assert _ANSWER not in lines[0], "the log line never carries the answer"


@pytest.mark.asyncio
async def test_the_turn_behind_the_unreadable_reply_saved_nothing(db):
    """The 503 is honest only if the turn committed nothing: a resend is then an
    ordinary turn, not a second answer."""
    from applire.exceptions import LLMResponseParseError
    from applire.models.session import InterviewSession

    session, factory = db
    record, _profile = await _seed(session)
    await session.commit()
    before = copy.deepcopy(record.state)
    asked_before = record.questions_asked
    record_id = record.id
    await _post(session, record, AsyncMock(side_effect=LLMResponseParseError("x")))
    await session.rollback()
    async with factory() as fresh:
        row = (await fresh.execute(
            select(InterviewSession).where(InterviewSession.id == record_id)
        )).scalar_one()
        assert row.state["messages"] == before["messages"]
        assert row.questions_asked == asked_before


@pytest.mark.asyncio
async def test_a_plain_value_error_keeps_409_and_is_logged(db, caplog):
    session, _factory = db
    record, _profile = await _seed(session)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        err = await _post(session, record, AsyncMock(side_effect=ValueError("Session is already complete")))
    assert err.status_code == 409
    lines = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert len(lines) == 1 and "ValueError" in lines[0]

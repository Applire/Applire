# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The vault merge keeps the model's later, corrected answer (GB-28 step 1, WP-V).

Measured on the captured vault-merge replies of two runs (gpt-6-luna@eu, 158 + 156
calls): 19 replies held a second complete answer of the same shape after the first
(16 behind stray text or a note, 3 directly after it). Read one by one: the later
answer corrected the first in 11 (it dropped a skill the person never said, a
made-up target, a bullet the profile already held, a skill the same reply denied),
was the same or a rewording in 8, and was worse in none. So the merge keeps the
LAST complete answer of the first one's shape. Every other caller keeps today's rule
(a tail is discarded; a second value directly after the first raises): their later
objects were rewordings, not corrections.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from applire.exceptions import LLMResponseParseError
from applire.providers.llm.json_reply import (
    later_answer_wins,
    parse_json_reply,
    take_discarded_tail,
)

_SHAPE = {"ops": [], "ambiguities": [], "denials": [], "no_example": [], "no_figure": []}


def _answer(**over: Any) -> dict:
    return {**_SHAPE, **over}


FIRST = _answer(ops=[
    {"op": "add_bullets", "target": "id_w2", "responsibilities": ["Ran supplier audits in English."]},
    {"op": "upsert_skill", "name": "English", "target": "id_something", "category": "language"},
])
SECOND = _answer(ops=[
    {"op": "add_bullets", "target": "id_w2", "responsibilities": ["Ran supplier audits in English."]},
])


def _reply(*parts: Any) -> str:
    return "".join(p if isinstance(p, str) else json.dumps(p, ensure_ascii=False) for p in parts)


@pytest.mark.parametrize(
    "reply",
    [
        _reply(FIRST, "\n\nThe output must be repaired.\n", SECOND),  # a note, then the fix
        _reply(FIRST, "random stray tokens", SECOND),  # stray tokens between
        _reply(FIRST, SECOND),  # directly after (today: a parse failure and a retry)
        _reply(FIRST, "\n", FIRST, " (oops) ", SECOND, "\n"),  # three answers
        _reply("```json\n", FIRST, "\n```\n", SECOND),  # behind a closing fence
    ],
)
def test_the_merge_keeps_the_last_complete_answer(reply: str) -> None:
    with later_answer_wins():
        assert parse_json_reply(reply, provider="Stub") == SECOND


def test_a_later_answer_may_add_a_key_the_first_lacked() -> None:
    later = _answer(empty_reason="nothing_actionable")
    with later_answer_wins():
        assert parse_json_reply(_reply(_SHAPE, "x", later), provider="Stub") == later


def test_an_object_of_another_shape_in_the_tail_is_not_an_answer() -> None:
    """A quoted op inside the model's note is no answer: the first is kept and the
    tail is discarded, as today."""
    reply = _reply(FIRST, ' I should drop {"op": "upsert_skill", "name": "English"} here.')
    with later_answer_wins():
        assert parse_json_reply(reply, provider="Stub") == FIRST


def test_the_schema_s_required_keys_decide_the_shape() -> None:
    schema = {"schema": {"type": "object", "required": ["ops", "denials", "extra"]}}
    later = _answer(extra=1)
    with later_answer_wins():
        assert parse_json_reply(_reply(_SHAPE, " ", later), provider="Stub", json_schema=schema) == later
        # a later object without the required key is no answer: today's rules hold
        assert parse_json_reply(_reply(later, " note ", _SHAPE), provider="Stub", json_schema=schema) == later
        with pytest.raises(LLMResponseParseError):
            parse_json_reply(_reply(later, " ", _SHAPE), provider="Stub", json_schema=schema)


def test_a_broken_later_answer_leaves_the_last_complete_one() -> None:
    reply = _reply(FIRST, " ", SECOND, ' then {"ops": [ {"op": "add_bul')
    with later_answer_wins():
        assert parse_json_reply(reply, provider="Stub") == SECOND


def test_outside_the_merge_today_s_rules_hold() -> None:
    assert parse_json_reply(_reply(FIRST, "stray text", SECOND), provider="Stub") == FIRST
    with pytest.raises(LLMResponseParseError):
        parse_json_reply(_reply(FIRST, SECOND), provider="Stub")


def test_the_scope_ends_with_the_block() -> None:
    with later_answer_wins():
        pass
    with pytest.raises(LLMResponseParseError):
        parse_json_reply(_reply(FIRST, SECOND), provider="Stub")


def test_the_info_line_counts_the_answers_and_carries_no_text(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="applire.providers.llm.json_reply"):
        with later_answer_wins():
            parse_json_reply(_reply(FIRST, "note", SECOND), provider="Stub", model="m")
    lines = [r.getMessage() for r in caplog.records if "LLM_JSON_LATER_ANSWER_KEPT" in r.getMessage()]
    assert lines == ["LLM_JSON_LATER_ANSWER_KEPT provider=Stub model=m answers=2"]
    assert "supplier" not in lines[0]
    # the dropped text reaches the debug log only
    assert "upsert_skill" in (take_discarded_tail() or "")


# ── seams: every provider's aparse_json, and the merge's own call ────────────

from tests.unit.test_json_reply_parse import _PROVIDERS  # noqa: E402


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(set(_PROVIDERS) - {"anthropic"}))
async def test_seam_each_provider_keeps_the_later_answer_inside_the_merge_block(monkeypatch, name):
    provider = _PROVIDERS[name](monkeypatch, _reply(FIRST, "\nnote\n", SECOND))
    with later_answer_wins():
        assert await provider.aparse_json("reconcile") == SECOND
    provider = _PROVIDERS[name](monkeypatch, _reply(FIRST, "\nnote\n", SECOND))
    assert await provider.aparse_json("reconcile") == FIRST


@pytest.mark.asyncio
async def test_seam_the_vault_merge_reads_the_later_answer(monkeypatch) -> None:
    """The reconcile core's ONE call runs inside the block: the merge applies the
    model's corrected answer, through the real Requesty provider's parse."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.engine import reconcile
    from applire.services.profile.reconcile.ops import UpsertSkill

    first = _answer(ops=[{"op": "upsert_skill", "name": "Helm", "said": "Helm", "category": "technical"}])
    later = _answer(ops=[{"op": "upsert_skill", "name": "Kubernetes", "said": "Kubernetes", "category": "technical"}])
    provider = _PROVIDERS["requesty"](monkeypatch, _reply(first, "\nThe output must be repaired.\n", later))

    result = await reconcile(
        MasterProfileData(), {"answer": "I ran Kubernetes and wrote Helm charts."}, "testimony", provider
    )

    assert [o.name for o in result.ops if isinstance(o, UpsertSkill)] == ["Kubernetes"]

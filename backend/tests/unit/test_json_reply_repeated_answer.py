# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reply that repeats the same answer is one answer (gate run 1, 2026-12-01).

Two calls of gate run 1 (gpt-6-luna@eu) failed with "second JSON value after the
first": the CV import's extraction call (the import failed as an unreadable file and
the person uploaded again by hand) and an interview question (the turn answered "not
saved"). Both replies held the SAME complete answer twice. The vault merge's
later-answer rule (GB-28 step 1) is set around the merge call only, so it never
reached these two calls. A repeat of the same answer leaves nothing unseen (the rule
R2-13 guards against "half an answer kept unseen"), so every caller reads it as
the one answer. A second value that DIFFERS still raises outside the merge.

Fixtures: ``tests/files/gate1_repeated_reply/`` (provenance in its README).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from applire.exceptions import LLMResponseParseError
from applire.providers.llm.json_reply import (
    later_answer_wins,
    parse_json_reply,
    take_discarded_tail,
)

_FILES = Path(__file__).resolve().parents[3] / "tests" / "files" / "gate1_repeated_reply"
_DECODER = json.JSONDecoder()


def _captured(name: str) -> str:
    return (_FILES / name).read_text(encoding="utf-8")


def _first(text: str):
    return _DECODER.raw_decode(text.lstrip())[0]


@pytest.mark.parametrize("name", ["cv_extraction.txt", "interview_question.txt"])
def test_the_captured_reply_is_read_as_its_one_answer(name: str) -> None:
    reply = _captured(name)
    assert parse_json_reply(reply, provider="Requesty") == _first(reply)


_A = {"question": "Welche Erfahrung hast du mit Lean?", "choices": [{"ask": "x", "level": "partial"}]}
_B = {"question": "Welche Erfahrung hast du mit Lean Management?", "choices": None}


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


@pytest.mark.parametrize(
    "reply",
    [
        _j(_A) + _j(_A),  # glued
        _j(_A) + " \n\n" + _j(_A),  # the captured separator
        _j(_A) + "\n" + _j(_A) + "\n" + _j(_A) + "\n",  # three times
        "```json\n" + _j(_A) + "\n```\n```json\n" + _j(_A) + "\n```",  # each fenced
        _j(_A) + "\n" + json.dumps(_A, indent=2, ensure_ascii=False),  # same value, other layout
        _j(_A) + "\n" + _j(_A) + "\n\nNote: I wrote it twice.",  # a prose tail after the repeat
    ],
    ids=["glued", "captured-separator", "three", "fenced", "re-indented", "prose-tail"],
)
def test_a_repeat_of_the_same_answer_is_one_answer(reply: str) -> None:
    assert parse_json_reply(reply, provider="T") == _A


@pytest.mark.parametrize(
    "reply",
    [
        _j(_A) + "\n" + _j(_B),  # a different second answer
        _j(_A) + "\n" + _j(_A) + "\n" + _j(_B),  # a repeat, then a different one
        _j(_A) + "\n" + _j(_A) + "\n[1, 2]",  # a repeat, then another JSON value
    ],
    ids=["different", "repeat-then-different", "repeat-then-array"],
)
def test_a_different_second_value_still_raises(reply: str) -> None:
    with pytest.raises(LLMResponseParseError) as info:
        parse_json_reply(reply, provider="T")
    assert info.value.second_value is True
    assert info.value.doc == reply


def test_the_repeat_is_named_by_count_only(caplog) -> None:
    secret = {"question": "Felix Example, born 1990, Kafka at Acme?"}
    with caplog.at_level(logging.INFO, logger="applire.providers.llm.json_reply"):
        assert parse_json_reply(_j(secret) + "\n" + _j(secret), provider="T", model="m") == secret
    lines = [r.getMessage() for r in caplog.records if "LLM_JSON_REPEAT_DROPPED" in r.getMessage()]
    assert lines == ["LLM_JSON_REPEAT_DROPPED provider=T model=m answers=2"]
    assert "Felix" not in caplog.text
    take_discarded_tail()


def test_the_merge_still_keeps_its_later_answer() -> None:
    first = {"ops": [{"op": "a"}], "denials": []}
    later = {"ops": [], "denials": ["b"]}
    with later_answer_wins():
        assert parse_json_reply(_j(first) + _j(first) + _j(later), provider="T") == later


def test_a_prose_first_reply_with_two_values_still_raises() -> None:
    # B8-15's "two candidates after prose" rule is not touched.
    with pytest.raises(LLMResponseParseError):
        parse_json_reply("Here it is:\n" + _j(_A) + "\n" + _j(_A), provider="T")

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING K-1 (#889) — a dispute's ``choices`` (texts) and ``outcomes`` (keys) are the same
answers in the same order, for every kind of dispute, in both languages, at the door."""
from __future__ import annotations

import pytest

from applire.services.interview_graph import build_conflict_clusters, outcome_of_choice
from applire.services.profile.decisions import conflict_shape
from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    DE, EDU, EN, ENGLISH_DEGREE, Provider, _entry, _import, _mcp, _open_disputes, _profile, _seed, _vault, db,
)

#: one field per kind: a degree, a name that may be two entries, a name only, a date of
#: an entry, a figure, a bullet list, a profile text, an entry the dispute cannot name
KINDS = [
    ("education", "degree", "e", 4), ("work_experience", "role", "e", 4), ("education", "field", "e", 3),
    ("certifications", "name", "e", 3), ("work_experience", "start_date", "e", 3),
    ("work_experience", "team_size", "e", 2), ("education", "grade", "e", 2),
    ("work_experience", "responsibilities", "e", 4), ("professional_summary", "de", None, 2),
    ("work_experience", "role", None, 2),
]
OLD, NEW = "Alt 1", "Neu 2"


def _cluster(section, field, entity_id, lang):
    _ids, _cats, by_id = build_conflict_clusters([{
        "conflict_id": "c", "section": section, "field": field, "entity_id": entity_id,
        "existing_value": OLD, "incoming_value": NEW,
    }], lang)
    return by_id["conflict:c"]


@pytest.mark.parametrize("lang", ["de", "en"])
@pytest.mark.parametrize("section,field,entity_id,count", KINDS)
def test_both_lists_hold_the_same_answers_in_the_same_order(section, field, entity_id, count, lang):
    outcomes = conflict_shape(section, field, entity_id)[1]
    choices = _cluster(section, field, entity_id, lang)["choices"]
    assert len(choices) == len(outcomes) == count == len(set(choices))
    assert OLD in choices[outcomes.index("keep_current")] and NEW in choices[outcomes.index("take_new")]
    two = {"de": ["zwei", "Zwei"], "en": ["two", "Two"]}[lang]
    for outcome, words in {"same_two_languages": {"de": ["Dasselbe"], "en": ["The same thing"]}[lang],
                           "keep_both": two if field not in ("responsibilities",) else ["Beide", "both"],
                           "merge": ["Zusammenführen", "Combine"]}.items():
        if outcome in outcomes:
            assert any(w in choices[outcomes.index(outcome)] for w in words), (outcome, choices)
    assert [outcome_of_choice(c, choices, outcomes) for c in choices] == outcomes


def test_a_question_stored_with_two_texts_still_reads_them_as_keep_and_take():
    outcomes = conflict_shape("education", "degree", "e")[1]
    old = ["Keep current: a", "Use the new value: b"]
    assert [outcome_of_choice(c, old, outcomes) for c in old] == ["keep_current", "take_new"]
    assert outcome_of_choice("Keep", old, outcomes) is None and outcome_of_choice("", ["", "x"], outcomes) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["same_two_languages", "keep_current", "take_new", "keep_both"])
async def test_an_agent_that_sends_the_text_gets_that_answer(db, outcome):
    await _seed(db, _profile())
    provider = Provider([ENGLISH_DEGREE])
    await _import(db, provider)
    started = await _mcp("run_interview", {}, db, provider)
    outcomes = started["current_conflict"]["outcomes"]
    assert len(started["choices"]) == len(outcomes) == 4
    turn = await _mcp("send_message", {
        "session_id": started["session_id"], "message": started["choices"][outcomes.index(outcome)]}, db, provider)
    assert turn["interpreted"]["outcome"] == outcome
    pj = await _vault(db)
    assert not _open_disputes(pj) and len(pj["education"]) == (2 if outcome == "keep_both" else 1)
    assert ("names_by_language" in _entry(pj, "education", EDU)) is (outcome == "same_two_languages")


@pytest.mark.asyncio
async def test_combine_as_text_writes_nothing_and_asks_for_the_sentence(db):
    from tests.support.r2_profile_doors import JOB

    pj = _profile()
    pj["work_experience"][0]["achievements"] = ["Kosten um 8 % gesenkt"]
    await _seed(db, pj)
    provider = Provider([{"op": "flag_conflict", "target": JOB, "field": "achievements",
                          "existing": "Kosten um 8 % gesenkt", "incoming": "Kosten um 12 % gesenkt",
                          "values": ["8 %", "12 %"]}])
    await _import(db, provider)
    started = await _mcp("run_interview", {}, db, provider)
    i = started["current_conflict"]["outcomes"].index("merge")
    turn = await _mcp("send_message", {"session_id": started["session_id"], "message": started["choices"][i]}, db, provider)
    assert turn["interpreted"]["follow_up"] and len(_open_disputes(await _vault(db))) == 1


def test_the_tool_text_and_the_guide_say_what_to_send():
    from pathlib import Path

    import applire.mcp.server as server

    text = Path(server.__file__).read_text(encoding="utf-8")
    assert "On a dispute send 'outcome', not choice text." in " ".join(
        text.replace('"\n        "', "").split())
    guide = " ".join((Path(server.__file__).parent / "AGENT_GUIDE.md").read_text(encoding="utf-8").split())
    assert "For a dispute send `outcome`, never the text from `choices`" in guide

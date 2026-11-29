# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING I-5 — the refused-denial topic bookkeeping (``interview.refusal_reask``)
on its own. The walk through ``send_message`` is ``test_853_negation_hole_reask``."""
from __future__ import annotations

import pytest

from applire.services.interview import refusal_reask as rr

CLUSTERS = {
    "c-food": {"id": "c-food", "gaps": ["IFS", "Lebensmittelindustrie"], "jd_skills": ["BRC"]},
    "c-crypto": {"id": "c-crypto", "gaps": ["crypto"], "jd_skills": []},
}


@pytest.mark.parametrize(("item", "topic"), [
    ("direkte Produktion für Lebensmittelkunden", "c-food"),   # names no member: the asked gap
    ("BRC", "c-food"),                                           # a jd_skill of the asked gap
    ("crypto payments", "c-crypto"),                             # another cluster's member
])
def test_topic_of(item, topic):
    assert rr.topic_of(item, "c-food", CLUSTERS) == topic


def test_a_jd_skill_of_another_cluster_is_that_cluster_topic():
    assert rr.topic_of("BRC", "c-crypto", CLUSTERS) == "c-food"


def test_only_the_first_refusal_of_the_asked_topic_counts():
    state: dict = {}
    assert rr.note_refusal(state, "c-food", ["crypto"], CLUSTERS) is False      # another topic
    assert rr.note_refusal(state, "c-food", [], CLUSTERS) is False
    assert rr.note_refusal(state, "c-food", ["direkte Produktion"], CLUSTERS) is True
    assert rr.note_refusal(state, "c-food", ["direkte Produktion"], CLUSTERS) is False  # second


@pytest.mark.parametrize(("kw", "expected"), [
    ({}, True),
    ({"first_refusal": False}, False),
    ({"reask_turn": True}, False),
    ({"excluded": True}, False),
    ({"budget_left": 0}, False),                    # resolve_gap's next call: spent elsewhere
    ({"budget_left": 0, "asks_here": 2}, True),     # spent HERE by the gap's own follow-up
])
def test_should_queue(kw, expected):
    args = {"first_refusal": True, "budget_left": 1, "asks_here": 1, "reask_turn": False, "excluded": False}
    args.update(kw)
    assert rr.should_queue({}, "c-food", **args) is expected


def test_queue_appends_once_and_grows_the_ceiling_by_one():
    state = {"critical_gaps": ["c-food", "c-api"], "hard_ceiling": 4, "current_gap_index": 1}
    rr.queue(state, "c-food", "Have you worked in the food industry?")
    assert state["critical_gaps"] == ["c-food", "c-api", "c-food"] and state["hard_ceiling"] == 5
    assert rr.is_reask_turn(state, "c-food", 2) and not rr.is_reask_turn(state, "c-food", 0)
    assert rr.reask_question(state) is None                       # c-api is current
    state["current_gap_index"] = 2
    assert rr.reask_question(state) == "Have you worked in the food industry?"
    state["current_gap_index"] = 0
    assert rr.reask_question(state) is None                       # the first ask is not the re-ask
    args = {"first_refusal": True, "budget_left": 1, "asks_here": 1, "reask_turn": False, "excluded": False}
    assert rr.should_queue(state, "c-food", **args) is False   # once per gap and session


def test_count_turn():
    state: dict = {}
    assert [rr.count_turn(state, "a"), rr.count_turn(state, "a"), rr.count_turn(state, "b")] == [1, 2, 1]


# --- Delivery run 3 (cross3, agent door): the re-ask was a NEW writer question
# both times. The queue stored the re-ask's INDEX in ``critical_gaps``; asks
# queued later right after the current cluster (bullet-replace, scope,
# leadership kind) were inserted IN FRONT of it, so the stored index pointed at
# another entry (stored 9 and 10, the re-asks stood at 11 and 12). The re-ask
# is now the gap's n-th occurrence in the queue, which an insertion of other
# entries does not move. ---


@pytest.mark.parametrize("insert_at", [2, 3])
def test_an_ask_inserted_in_front_of_the_queued_reask_does_not_lose_it(insert_at):
    state = {"critical_gaps": ["c-invest", "c-safety", "c-food"], "hard_ceiling": 9, "current_gap_index": 2}
    rr.queue(state, "c-invest", "Can you describe your investment budgeting?")
    ids = state["critical_gaps"]
    # cross3: bullet-replace / scope asks queued right after the current cluster
    state["critical_gaps"] = [*ids[:insert_at], "bullet-replace-1", "scope-team-size", *ids[insert_at:]]
    at = state["critical_gaps"].index("c-invest", 1)
    assert at == 5
    assert rr.is_reask_turn(state, "c-invest", at)
    assert not rr.is_reask_turn(state, "c-invest", 0), "the first ask is not the re-ask"
    assert not rr.is_reask_turn(state, "bullet-replace-1", insert_at)
    state["critical_gaps"] = [*state["critical_gaps"], "leadership-kind"]
    assert not rr.is_reask_turn(state, "c-invest", at + 1), "the entry must BE the gap"
    state["current_gap_index"] = at
    assert rr.reask_question(state) == "Can you describe your investment budgeting?"
    for idx in range(len(state["critical_gaps"])):
        if idx != at:
            state["current_gap_index"] = idx
            assert rr.reask_question(state) is None


def test_two_queued_reasks_each_find_their_own_entry_after_insertions():
    state = {"critical_gaps": ["c-invest", "c-food", "c-lead"], "hard_ceiling": 9, "current_gap_index": 1}
    rr.queue(state, "c-invest", "Q invest?")
    rr.queue(state, "c-food", "Q food?")
    ids = state["critical_gaps"]
    state["critical_gaps"] = [*ids[:3], "bullet-replace-1", "leadership-kind", *ids[3:]]
    got = {}
    for idx, gap in enumerate(state["critical_gaps"]):
        state["current_gap_index"] = idx
        if rr.reask_question(state):
            got[gap] = (idx, rr.reask_question(state))
    assert got == {"c-invest": (5, "Q invest?"), "c-food": (6, "Q food?")}


def test_a_legacy_index_entry_still_reads_as_before():
    """A session queued before this fix stored the index itself."""
    state = {"critical_gaps": ["c-food", "c-api", "c-food"], "current_gap_index": 2,
             rr.QUEUED_KEY: {"c-food": 2}, rr.QUESTION_KEY: {"c-food": "Q food?"}}
    assert rr.is_reask_turn(state, "c-food", 2) and rr.reask_question(state) == "Q food?"
    assert not rr.is_reask_turn(state, "c-food", 0)

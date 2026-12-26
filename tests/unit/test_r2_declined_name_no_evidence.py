# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ruling N-1s (#889): a title the person declined, or one an import could not place, stays
in the decision trail and backs nothing. Written through the real import and answer doors,
read through the real evidence functions."""
from __future__ import annotations

import json

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    JOB, Reader, _card_client, _doc, _match, _mcp, _open_disputes, _profile, _seed, _vault, db,
)

CLINIC = "Klinikum Nord"
DEPUTY, HEAD = "Stellvertretende Stationsleitung", "Head Nurse"


async def _state(db, state, answer="existing", door="card"):
    """The stored profile after the import (and the answer), with the trail as written."""
    work = {"id": JOB, "company": CLINIC, "role": DEPUTY, "start_date": "2018-04", "responsibilities": ["Dienstplanung für 24 Pflegekräfte"]}
    await _seed(db, {**_profile(), "work_experience": [work], "education": [], "certifications": []})
    provider = Reader([_match(f"{CLINIC} / {HEAD}")], verdict=None if state == "unclear" else (lambda a, b: (False, "de", "en")))
    await _doc(db, provider, work_experience=[{"company": CLINIC, "role": HEAD, "start_date": "2018-04"}])
    if state == "answered" and door == "card":
        async with await _card_client(db) as ac:
            conflict = _open_disputes(await _vault(db))[0]["conflict_id"]
            assert (await ac.post(f"/api/profile/conflicts/{conflict}/resolve", json={"resolution": answer})).status_code == 200
    elif state == "answered":
        started = await _mcp("run_interview", {}, db, Reader())
        outcome = {"existing": "keep_current", "incoming": "take_new"}[answer]
        await _mcp("send_message", {"session_id": started["session_id"], "outcome": outcome}, db, Reader())
    return await _vault(db)


CASES = [("open", None, "card", HEAD, DEPUTY), ("unclear", None, "card", HEAD, DEPUTY),
         ("answered", "existing", "card", HEAD, DEPUTY), ("answered", "incoming", "card", DEPUTY, HEAD),
         ("answered", "existing", "interview", HEAD, DEPUTY), ("answered", "incoming", "interview", DEPUTY, HEAD)]


@pytest.mark.asyncio
@pytest.mark.parametrize("state,answer,door,declined,held", CASES)
async def test_no_reader_of_the_trail_takes_the_declined_title_as_evidence(db, state, answer, door, declined, held):
    from applire.prompts.gap_analysis import _interview_statements
    from applire.services.ats_audit import _norm
    from applire.services.cover_letter_positioning import find_availability_testimony
    from applire.services.cv_diff import profile_literal_corpus as diff_corpus
    from applire.services.keyword_ledger import _posting_word_corpus, profile_literal_corpus
    from applire.services.oracle.matchers import build_vault_index
    from applire.services.posting_terms import _Reader as PersonText
    from applire.services.profile.span_provenance import _source_texts
    from applire.services.prompt_view import prompt_profile_view
    from applire.schemas.profile import MasterProfileData

    pj = await _state(db, state, answer, door)
    assert declined in json.dumps(pj, ensure_ascii=False)  # the trail does keep it
    profile = MasterProfileData.model_validate(pj)
    for corpus in (profile_literal_corpus(pj), diff_corpus(pj), _posting_word_corpus(pj)):
        assert _norm(declined) not in corpus and _norm(held) in corpus
    person = PersonText(pj)
    assert not person.held(declined) and person.held(held)
    index = build_vault_index(profile)
    assert not [u for u in index.units if declined in u.text]
    assert not [t for t in _source_texts(profile) if declined in t]
    for text in (_interview_statements(pj), prompt_profile_view(pj)):
        assert declined not in json.dumps(text, ensure_ascii=False)
    # an answer in an interview is filed as one: the gap prompt reads those records
    said = [{**r, "source": "interview"} for r in pj["metadata"]["enrichment_history"]]
    asked = _interview_statements({**pj, "metadata": {"enrichment_history": said}})
    assert len(asked) == len(said) and declined not in json.dumps(asked, ensure_ascii=False)
    assert find_availability_testimony([], pj["metadata"]["enrichment_history"]) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["open", "unclear"])
async def test_no_change_of_the_import_carries_the_dropped_wording(db, state):
    pj = await _state(db, state)
    assert HEAD not in json.dumps([r["changes"] for r in pj["metadata"]["enrichment_history"]])


def test_only_name_sections_are_touched_and_a_live_name_still_counts():
    from applire.services.keyword_ledger import profile_literal_corpus

    record = {"changes": [
        {"section": "work_experience", "field": "role", "old_value": HEAD, "new_value": DEPUTY, "rejected": [HEAD]},
        {"section": "skills", "field": "name", "new_value": HEAD},
    ], "matched": [{"section": "skills", "incoming": "K8s"}, {"section": "education", "incoming": "Nursing BSc"}]}
    pj = {"work_experience": [], "metadata": {"enrichment_history": [record]}}
    corpus = profile_literal_corpus(pj)
    assert "k8s" in corpus and "nursing bsc" not in corpus and "head nurse" in corpus
    lost = {**pj, "metadata": {"enrichment_history": [{"changes": [], "not_applied": [
        {"section": None, "label": "match_existing: Klinikum Nord / Ward Manager", "reason": "target_unresolved"}]}]}}
    assert "ward manager" not in profile_literal_corpus(lost)
    assert record["changes"][0]["rejected"] == [HEAD]  # a copy: the trail is not changed
    live = {**pj, "work_experience": [{"role": HEAD}], "metadata": {"enrichment_history": [{"changes": record["changes"][:1]}]}}
    assert "head nurse" in profile_literal_corpus(live)
    assert "head nurse" not in profile_literal_corpus({**live, "work_experience": []})


def test_a_removed_language_name_is_no_evidence():
    from applire.services.keyword_ledger import profile_literal_corpus

    change = {"section": "work_experience", "field": "role", "action": "removed", "rationale_key": "names_removed",
              "old_value": {"de": DEPUTY, "en": HEAD}}
    pj = {"work_experience": [{"role": DEPUTY}], "metadata": {"enrichment_history": [{"changes": [change]}]}}
    assert "head nurse" not in profile_literal_corpus(pj) and "stationsleitung" in profile_literal_corpus(pj)

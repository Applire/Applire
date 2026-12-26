# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#889 — a name edited while a question about it is open: no answer to the old
question writes over the edit; the person is asked again with the current name."""
from __future__ import annotations

import copy

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    DE, EDU, EN, ENGLISH_DEGREE, Provider, _entry, _import, _mcp, _open_disputes, _profile, _seed, _vault, db,
)

ANSWERS = ["same_two_languages", "keep_current", "take_new"]
#: stored name, the document's name, the name the person types meanwhile
CASES = [(DE, EN, "Diplom-Logistikerin"), (EN, DE, "Master of Arts in Logistics")]


async def _asked(db, stored, incoming):
    pj = _profile()
    pj["education"][0]["degree"] = stored
    await _seed(db, pj)
    entry = {**ENGLISH_DEGREE, "degree": incoming}
    provider = Provider([entry], tags=("de", "en") if stored == DE else ("en", "de"))
    await _import(db, provider, entry)
    return provider


async def _rename(db, name):
    rows = copy.deepcopy((await _vault(db))["education"])
    rows[0]["degree"] = name
    await _mcp("update_profile", {"section": "education", "data": rows}, db, Provider())


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ANSWERS)
@pytest.mark.parametrize("stored,incoming,typed", CASES)
async def test_an_answer_to_the_old_question_writes_nothing_and_asks_again(db, stored, incoming, typed, outcome):
    provider = await _asked(db, stored, incoming)
    started = await _mcp("run_interview", {}, db, provider)
    await _rename(db, typed)
    turn = await _mcp("send_message", {"session_id": started["session_id"], "outcome": outcome}, db, provider)
    entry = _entry(await _vault(db), "education", EDU)
    assert entry["degree"] == typed and "names_by_language" not in entry
    assert (turn["current_conflict"]["existing_value_display"], turn["current_conflict"]["incoming_value_display"]) \
        == (typed, incoming)

    # answered with the current name: each wording under its own language
    await _mcp("send_message", {"session_id": started["session_id"], "outcome": "same_two_languages"}, db, provider)
    entry = _entry(await _vault(db), "education", EDU)
    de, en = (typed, incoming) if stored == DE else (incoming, typed)
    assert entry["degree"] == typed and entry["names_by_language"] == {"degree": {"de": de, "en": en}}
    assert entry["bullets"] == ["Semester abroad in Gothenburg"]


@pytest.mark.asyncio
@pytest.mark.parametrize("resolution", ["existing", "incoming", "same_two_languages"])
async def test_the_rest_door_refuses_the_old_question_too(db, resolution):
    from applire.services.profile import resolve_conflict

    await _asked(db, DE, EN)
    (shown,) = _open_disputes(await _vault(db))
    await _rename(db, "Diplom-Logistikerin")
    with pytest.raises(LookupError):
        await resolve_conflict(shown["conflict_id"], resolution, None, db, user_id=HARNESS_USER_ID)
    pj = await _vault(db)
    assert _entry(pj, "education", EDU)["degree"] == "Diplom-Logistikerin"
    assert [(c["existing_value"], c["incoming_value"]) for c in _open_disputes(pj)] == [("Diplom-Logistikerin", EN)]


@pytest.mark.asyncio
async def test_a_question_stored_before_this_release_is_held_to_the_entry_as_well(db):
    """Edited while no re-basing existed: the stored dispute still shows the old name."""
    from applire.services.profile import ConflictChanged, resolve_conflict

    await _asked(db, DE, EN)
    pj = await _vault(db)
    pj["education"][0]["degree"] = "Diplom-Logistikerin"
    await _seed(db, pj)
    (shown,) = _open_disputes(pj)
    for resolution in ("same_two_languages",):
        with pytest.raises(ConflictChanged):
            await resolve_conflict(shown["conflict_id"], resolution, None, db, user_id=HARNESS_USER_ID)
    after = await _vault(db)
    assert after["education"][0]["degree"] == "Diplom-Logistikerin"
    assert [c["existing_value"] for c in _open_disputes(after)] == ["Diplom-Logistikerin"]


@pytest.mark.asyncio
async def test_a_respelled_name_keeps_the_question_and_its_answer_takes_the_new_spelling(db):
    provider = await _asked(db, DE, EN)
    started = await _mcp("run_interview", {}, db, provider)
    await _rename(db, "Diplom Wirtschaftsingenieurin")
    await _mcp("send_message", {"session_id": started["session_id"], "outcome": "same_two_languages"}, db, provider)
    entry = _entry(await _vault(db), "education", EDU)
    assert entry["degree"] == "Diplom Wirtschaftsingenieurin"
    assert entry["names_by_language"] == {"degree": {"de": "Diplom Wirtschaftsingenieurin", "en": EN}}


@pytest.mark.asyncio
async def test_typing_the_other_name_answers_the_question(db):
    await _asked(db, DE, EN)
    await _rename(db, EN)
    pj = await _vault(db)
    assert not _open_disputes(pj)
    assert _entry(pj, "education", EDU)["bullets"] == ["Semester abroad in Gothenburg"]


def test_the_question_shows_the_stored_name_not_the_models_reading():
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import FlagConflict

    out = apply_ops(MasterProfileData.model_validate(_profile()), [
        FlagConflict(target=EDU, field="degree", existing="Diplom (Wirtschaft)", incoming=EN)], "cv_upload")
    assert [(c.existing_value, c.incoming_value) for c in out.conflicts] == [(DE, EN)]

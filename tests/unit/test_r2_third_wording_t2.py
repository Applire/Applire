# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-110 am. 2026-12-26 (#889) — "the same in two languages" on a THIRD wording never
takes the place of the other language's recorded name, and the reply says what was stored."""
from __future__ import annotations

import pytest

from applire.services.profile.names import assign, for_document, left_out
from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    DE, EDU, EN, ENGLISH_DEGREE, Provider, _entry, _import, _mcp, _open_disputes, _profile, _seed, _vault, db,
)

PAIR = {"de": "Leiterin", "en": "Head"}
T = lambda ex, inc: {"existing": ex, "incoming": inc}  # noqa: E731


@pytest.mark.parametrize("held,existing,incoming,tags,want", [
    # nothing recorded: as before
    ({}, "Leiterin", "Head", T("de", "en"), PAIR),
    ({}, "Head", "Leiterin", T(None, "de"), PAIR),
    ({}, "Leiterin", "Head", None, PAIR),
    # a third wording of the stored value's own language, or of an unknown one
    (PAIR, "Leiterin", "Chefin", T("de", "de"), PAIR),
    (PAIR, "Head", "Lead", T("en", "en"), PAIR),
    (PAIR, "Leiterin", "Chefin", T("de", None), PAIR),
    (PAIR, "Leiterin", "Chefin", None, PAIR),
    # the record outranks a wrong tag on the stored value
    (PAIR, "Leiterin", "Chefin", T("en", "de"), PAIR),
    # a new wording of the other language replaces that language's wording
    (PAIR, "Leiterin", "Lead", T("de", "en"), {"de": "Leiterin", "en": "Lead"}),
    (PAIR, "Head", "Chefin", T("en", "de"), {"de": "Chefin", "en": "Head"}),
    # one language recorded: the stored value takes the free one
    ({"en": "Head"}, "Leiterin", "Chefin", T("de", "de"), PAIR),
    ({"en": "Head"}, "Leiterin", "Lead", T("de", "en"), {"de": "Leiterin", "en": "Lead"}),
    ({"de": "Leiterin"}, "Leiterin", "Head", T("de", "en"), PAIR),
    # already recorded: nothing moves
    (PAIR, "Leiterin", "head", T("de", "de"), PAIR),
    (PAIR, "Lead", "leiterin", T("de", "en"), PAIR),
])
def test_each_wording_keeps_its_language(held, existing, incoming, tags, want):
    assert assign(existing, incoming, tags, held) == want


def test_what_stands_under_no_language_is_named():
    assert left_out(PAIR, "Chefin", "leiterin", "Chefin", "") == ["Chefin"]


async def _third(db, stored, pair, third, tags):
    pj = _profile()
    pj["education"][0].update({"degree": stored, "names_by_language": {"degree": pair}})
    await _seed(db, pj)
    provider = Provider([{**ENGLISH_DEGREE, "degree": third}], tags=tags)
    await _import(db, provider, {**ENGLISH_DEGREE, "degree": third})
    assert [c["incoming_value"] for c in _open_disputes(await _vault(db))] == [third]
    started = await _mcp("run_interview", {}, db, provider)
    turn = await _mcp(
        "send_message", {"session_id": started["session_id"], "outcome": "same_two_languages"}, db, provider)
    return turn["interpreted"]["saved_names"], await _vault(db), provider


@pytest.mark.asyncio
@pytest.mark.parametrize("stored,third,tags", [
    (DE, "Dipl.-Wirt.-Ing. (Universität)", ("de", "de")),
    (EN, "M.Sc. Industrial Engineering and Management", ("en", "en")),
])
async def test_a_third_wording_becomes_a_further_name(db, stored, third, tags):
    names, pj, provider = await _third(db, stored, {"de": DE, "en": EN}, third, tags)
    entry = _entry(pj, "education", EDU)
    assert entry["names_by_language"] == {"degree": {"de": DE, "en": EN}} and entry["degree"] == stored
    assert third in entry["degree_aliases"] and not _open_disputes(pj)
    assert (names["de"], names["en"], names["other"], names["other_kept"]) == (DE, EN, third, True)
    assert [for_document(pj, lang)["education"][0]["degree"] for lang in ("de", "en")] == [DE, EN]
    # the same file again asks nothing
    await _import(db, provider, {**ENGLISH_DEGREE, "degree": third})
    assert not _open_disputes(await _vault(db))


@pytest.mark.asyncio
async def test_a_newer_wording_of_the_other_language_takes_its_place_and_the_old_one_is_named(db):
    newer = "Diploma in Industrial Engineering"
    names, pj, _ = await _third(db, DE, {"de": DE, "en": EN}, newer, ("de", "en"))
    entry = _entry(pj, "education", EDU)
    assert entry["names_by_language"] == {"degree": {"de": DE, "en": newer}}
    assert (names["en"], names["other"], names["other_kept"]) == (newer, EN, True) and EN in entry["degree_aliases"]


@pytest.mark.asyncio
async def test_a_field_without_further_names_says_that_the_third_is_not_saved(db):
    pj = _profile()
    pj["education"][0]["names_by_language"] = {"field": {"de": "Logistik", "en": "Logistics"}}
    await _seed(db, pj)
    incoming = {**ENGLISH_DEGREE, "degree": DE, "field": "Lagerwirtschaft"}
    provider = Provider([incoming], tags=("de", "de"))
    await _import(db, provider, incoming)
    started = await _mcp("run_interview", {}, db, provider)
    turn = await _mcp(
        "send_message", {"session_id": started["session_id"], "outcome": "same_two_languages"}, db, provider)
    names = turn["interpreted"]["saved_names"]
    assert (names["de"], names["en"], names["other"], names["other_kept"]) == (
        "Logistik", "Logistics", "Lagerwirtschaft", False)

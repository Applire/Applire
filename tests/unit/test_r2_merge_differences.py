# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#895 — merging two entries: a value the second one states differently is named in
the preview and asked about afterwards; it never vanishes without a word."""
from __future__ import annotations

import copy

import pytest

from applire.schemas.entry_merge import EntryMergeRequest
from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    DE, EDU, EN, ENGLISH_DEGREE, JOB, Provider, _entry, _import, _open_disputes, _profile, _seed, _vault, db,
)

SECOND = "73333333-3333-4333-8333-333333333334"


def _two(section="education", first=None, second=None) -> dict:
    pj = _profile()
    row = pj[section][0]
    row.update(first or {})
    pj[section].append({**copy.deepcopy(row), "id": SECOND, **(second or {})})
    return pj


async def _merge(db, pj, section="education", target=EDU):
    from applire.services.profile.entry_merge import entry_merge

    await _seed(db, pj)
    ask = lambda mode: EntryMergeRequest(section=section, target_id=target, source_id=SECOND, mode=mode)  # noqa: E731
    preview = await entry_merge(db, ask("preview"), Provider(), user_id=HARNESS_USER_ID)
    await entry_merge(db, ask("commit"), Provider(), user_id=HARNESS_USER_ID)
    after = await _vault(db)
    named = {(d.field, d.target_value, d.source_value) for d in preview.differences}
    asked = {(c["field"], c["existing_value"], c["incoming_value"]) for c in _open_disputes(after)}
    assert all(c["entity_id"] == target for c in _open_disputes(after))
    return named, asked, after


@pytest.mark.asyncio
@pytest.mark.parametrize("thesis,other", [
    ("Lagerstandorte in Norddeutschland", "Tourenplanung im Winter"),
    ("Warehouse locations", "Route planning in winter"),
    ("Lagerstandorte", "Lagerstandorte in Bremen"),
])
async def test_a_different_thesis_and_grade_are_named_and_asked(db, thesis, other):
    named, asked, after = await _merge(db, _two(
        first={"thesis_title": thesis, "grade": "1,3"}, second={"thesis_title": other, "grade": "2,0", "degree": EN}))
    assert named == asked == {("thesis_title", thesis, other), ("grade", "1,3", "2,0")}
    (entry,) = after["education"]
    assert (entry["thesis_title"], entry["grade"]) == (thesis, "1,3") and EN in entry["degree_aliases"]


@pytest.mark.asyncio
async def test_what_is_the_same_or_missing_is_no_question(db):
    named, asked, after = await _merge(db, _two(
        first={"grade": "1,3", "field": "Logistik"},
        second={"grade": "1.3", "field": "logistik", "thesis_title": "Tourenplanung"}))
    assert named == asked == set()
    assert after["education"][0]["thesis_title"] == "Tourenplanung"


@pytest.mark.asyncio
async def test_two_recorded_wordings_of_one_name_are_no_question(db):
    named, asked, _ = await _merge(db, _two(
        first={"names_by_language": {"field": {"de": "Logistik", "en": "Logistics"}}},
        second={"field": "Logistics", "names_by_language": {}}))
    assert named == asked == set()


@pytest.mark.asyncio
@pytest.mark.parametrize("section,target,first,second,field", [
    ("work_experience", JOB, {"location": "Bremen"}, {"location": "Kiel"}, "location"),
    ("work_experience", JOB, {"budget_managed": "2 Mio. EUR"}, {"budget_managed": "3 Mio. EUR"}, "budget_managed"),
])
async def test_positions_follow_the_same_rule(db, section, target, first, second, field):
    named, asked, _ = await _merge(db, _two(section, first, second), section, target)
    assert named == asked == {(field, first[field], second[field])}


def test_dates_names_and_an_answered_size_are_decided_elsewhere():
    from applire.schemas.profile import LeadershipKindRecord, ProjectEntry, WorkEntry
    from applire.services.profile.reconcile.apply import differing_scalars

    a = WorkEntry(id="a", company="A GmbH", role="Leiterin", start_date="2016-01", is_current=True, team_size=5)
    b = WorkEntry(id="b", company="A AG", role="Head", start_date="2017-01", is_current=False, team_size=9)
    assert differing_scalars(a, b) == [("team_size", 5, 9)]
    b.leadership_kind_record = LeadershipKindRecord(option="disciplinary", source="web", team_size=9)
    assert differing_scalars(a, b) == []
    p, q = ProjectEntry(id="p", name="Lager", role="Leitung"), ProjectEntry(id="q", name="Depot", role="Mitarbeit")
    assert differing_scalars(p, q) == [("role", "Leitung", "Mitarbeit")]


@pytest.mark.asyncio
@pytest.mark.parametrize("resolution", ["existing", "same_two_languages"])
async def test_one_degree_after_the_question_asks_about_the_other_thesis(db, resolution):
    """The second document's thesis rides on the degree question; it is not dropped with the answer."""
    from applire.services.profile import resolve_conflict

    pj = _profile()
    pj["education"][0]["thesis_title"] = "Lagerstandorte"
    await _seed(db, pj)
    entry = {**ENGLISH_DEGREE, "thesis_title": "Route planning"}
    await _import(db, Provider([entry]), entry)
    (c,) = _open_disputes(await _vault(db))
    await resolve_conflict(c["conflict_id"], resolution, None, db, user_id=HARNESS_USER_ID)
    after = await _vault(db)
    assert _entry(after, "education", EDU)["thesis_title"] == "Lagerstandorte"
    assert [(c["field"], c["incoming_value"]) for c in _open_disputes(after)] == [("thesis_title", "Route planning")]

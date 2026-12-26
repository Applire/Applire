# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING N-3d — an entry this CV saved and somebody changed afterwards: what is typed
next is applied to the entry as it is now, never mixed with the one it once was."""
from __future__ import annotations

import pytest

from applire.services.profile import patch_profile_section
from applire.services.profile.reconcile.ops import SetNameWordings
from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_certificates import ID
from tests.support.r2_profile_doors import EDU, db  # noqa: F401 — db is a fixture
from tests.support.r2_section_editor import _entries, _shown, open_editor  # noqa: F401 — fixture

NAME = {"certification": "name", "education": "degree"}
SECTION = {"certification": "certifications", "education": "education"}
DATE = {"certification": "date_obtained", "education": "end_date"}
BODY = {"certification": "issuing_organization", "education": "institution"}
LINE = {
    "certification": ("name", "issuing_organization", "date_obtained", "expiry_date"),
    "education": ("degree", "field", "institution", "start_date", "end_date"),
}
#: another certificate or degree, typed over the printed one in step 1
OTHER = {
    "certification": {"name": "First aider", "issuing_organization": "DRK", "date_obtained": "2024", "expiry_date": "2026"},
    "education": {"degree": "MBA", "field": "Marketing", "institution": "IU Berlin", "start_date": "2019-10", "end_date": "2021-09"},
}
ELSEWHERE = ["name", "body", "date", "detail added", "detail removed", "wording"]
TYPED = ["original", "date", "name", "name and date"]


def _text(kind, values):
    return " · ".join(values.get(f) or "" for f in LINE[kind]) + ("\nOwn bullet" if kind == "education" else "")


async def _now(db, kind):
    rows = await _entries(db, SECTION[kind])
    known = set(ID.values()) - {ID["adr"]}
    return next(r for r in rows if kind == "education" or r["id"] not in known)


async def _change(db, kind, **over):
    entry_id = (await _now(db, kind))["id"]
    rows = [{**r, **over} if r["id"] == entry_id else r for r in await _entries(db, SECTION[kind])]
    await patch_profile_section(SECTION[kind], rows, db, user_id=HARNESS_USER_ID)


async def _elsewhere(db, kind, what):
    """The profile page after step 1; returns the field of the line it changed, if any."""
    if what == "wording":
        now = await _now(db, kind)
        pair = {"de": now[NAME[kind]], "en": "Its English name"}
        rows = await _entries(db, SECTION[kind])
        await patch_profile_section(
            SECTION[kind], rows, db, user_id=HARNESS_USER_ID,
            then=[SetNameWordings(section=SECTION[kind], entry_id=now["id"], field=NAME[kind], pair=pair)])
        return None
    over = {
        "name": {NAME[kind]: "Named elsewhere"}, "body": {BODY[kind]: "Body elsewhere"},
        "date": {DATE[kind]: "2023-03"},
        "detail added": {"credential_id": "GG-77"} if kind == "certification" else {"grade": "2,0", "thesis_title": "Preisbildung"},
        "detail removed": {"expiry_date": None} if kind == "certification" else {"bullets": []},
    }[what]
    await _change(db, kind, **over)
    return next((f for f in over if f in LINE[kind] or f == "bullets"), None)


@pytest.mark.parametrize("lang", ["de", "en"])
@pytest.mark.parametrize("typed", TYPED)
@pytest.mark.parametrize("what", ELSEWHERE)
@pytest.mark.parametrize("kind", ["certification", "education"])
@pytest.mark.asyncio
async def test_matrix_after_another_entry_was_typed(db, open_editor, kind, what, typed, lang):  # noqa: F811
    ed = await open_editor(lang)
    sec = await ed.section(kind, _shown(lang)[0 if kind == "certification" else 1])
    await ed.save(sec["section_id"], _text(kind, OTHER[kind]))
    field = await _elsewhere(db, kind, what)
    base = await _now(db, kind)

    values = dict(OTHER[kind])
    if "date" in typed:
        values[DATE[kind]] = "2025-05"
    if "name" in typed:
        values[NAME[kind]] = "Typed name"
    text = sec["content"] if typed == "original" else _text(kind, values)
    told = await ed.save(sec["section_id"], text)
    now = await _now(db, kind)

    if typed in ("original", "name and date"):  # another one again: the text and nothing else
        parts = [*text.split("\n")[0].split(" · "), "", "", ""]
        line = {f: parts[i] or None for i, f in enumerate(LINE[kind])}
        assert {f: now[f] or None for f in LINE[kind]} == line
        assert not now.get("names_by_language")
        for detail in ("credential_id", "credential_url", "grade", "thesis_title", "relevant_coursework",
                       "degree_aliases", "institution_aliases"):
            assert not now.get(detail), detail
        assert (now.get("bullets") or []) == text.split("\n")[1:]
        lost = any(base.get(f) and not now.get(f) for f in ("expiry_date", "credential_id", "grade", "bullets")) or what == "wording"
        assert told == ("replaced" if lost else "saved") and bool(ed.removed) == lost and not ed.kept
        return

    want = dict(base)
    if typed == "date":
        want[DATE[kind]] = "2025-05"
    elif what == "wording":
        want["names_by_language"] = {NAME[kind]: {**base["names_by_language"][NAME[kind]], lang: "Typed name"}}
        if lang == "de":
            want[NAME[kind]] = "Typed name"
    else:
        want[NAME[kind]] = "Typed name"
    aliases = [e.pop("degree_aliases", None) for e in (want, now)]
    assert now == want, "only what was typed, on the entry as it is now"
    assert "MBA" not in (aliases[1] or []) or lang == "en"
    stale = field and field != {"date": DATE[kind], "name": NAME[kind]}[typed]
    assert (told, ed.kept) == (("kept_newer", [field]) if stale else ("saved", []))
    # the same text once more changes nothing, and what was typed can be taken back whole
    assert await ed.save(sec["section_id"], text) == ("kept_newer" if stale else "unchanged")
    assert ed.kept == ([field] if stale else [])
    await ed.save(sec["section_id"], _text(kind, OTHER[kind]))
    back = await _now(db, kind)
    for e in (back, base):
        e.pop("degree_aliases", None)
    assert back == base


@pytest.mark.parametrize("what", ["body", "date", "detail added"])
@pytest.mark.parametrize("kind", ["certification", "education"])
@pytest.mark.asyncio
async def test_after_a_corrected_name_the_original_text_takes_only_the_name_back(db, open_editor, kind, what):  # noqa: F811
    ed = await open_editor("en")
    before = await _now(db, kind)
    shown = _shown("en")[0 if kind == "certification" else 1]
    sec = await ed.section(kind, shown)
    await ed.save(sec["section_id"], sec["content"].replace(shown, "Corrected"))
    field = await _elsewhere(db, kind, what)
    changed = await _now(db, kind)
    told = await ed.save(sec["section_id"], sec["content"])
    now = await _now(db, kind)
    assert now["names_by_language"][NAME[kind]] == before["names_by_language"][NAME[kind]]
    for f in set(now) - {"names_by_language", "degree_aliases"}:
        assert now[f] == changed[f], f
    assert (told, ed.kept) == (("kept_newer", [field]) if field else ("saved", []))


@pytest.mark.parametrize("typed", TYPED)
@pytest.mark.parametrize("kind", ["certification", "education"])
@pytest.mark.parametrize("saved_before", [True, False])
@pytest.mark.asyncio
async def test_an_entry_replaced_elsewhere_is_left_alone_and_that_is_said(db, open_editor, kind, typed, saved_before):  # noqa: F811
    ed = await open_editor("en")
    sec = await ed.section(kind, _shown("en")[0 if kind == "certification" else 1])
    values = dict(OTHER[kind])
    if saved_before:
        await ed.save(sec["section_id"], _text(kind, values))
    else:
        values = dict(zip(LINE[kind], sec["content"].split("\n")[0].split(" · ")))
    await _change(db, kind, **{NAME[kind]: "Third", BODY[kind]: "Third body", DATE[kind]: "2022"})
    third = await _now(db, kind)
    if typed != "original":
        values[DATE[kind]] = "2025-05" if "date" in typed else values[DATE[kind]]
        values[NAME[kind]] = "Typed name" if "name" in typed else values[NAME[kind]]
        assert await ed.save(sec["section_id"], _text(kind, values)) == "no_entry"
    else:
        assert await ed.save(sec["section_id"], sec["content"]) == "no_entry"
    assert await _now(db, kind) == third
    if kind == "education" and not saved_before:
        return  # a degree is found by its printed name, and nothing links the two any more
    # the text says what the entry is now: it is the same one again
    values.update({NAME[kind]: "Third", BODY[kind]: "Third body", DATE[kind]: "2022-02"})
    await ed.save(sec["section_id"], _text(kind, values))
    now = await _now(db, kind)
    assert (now["id"], now[DATE[kind]], now[BODY[kind]]) == (third["id"], "2022-02", "Third body")


@pytest.mark.asyncio
async def test_a_change_from_another_cv_counts_as_one_from_elsewhere(db, open_editor):  # noqa: F811
    first = await open_editor("en")
    sec = await first.section("certification", _shown("en")[0])
    await first.save(sec["section_id"], "First aider · DRK · 2024")
    now = await _now(db, "certification")
    from applire.services.cv_entry_save import save_key

    rows = [{**r, "name": "Ersthelferin"} if r["id"] == now["id"] else r for r in await _entries(db, "certifications")]
    await patch_profile_section("certifications", rows, db, user_id=HARNESS_USER_ID, source_session_id=save_key("other-cv", "certification", 0, now["id"]))
    assert await first.save(sec["section_id"], sec["content"]) == "saved"
    now = await _now(db, "certification")
    assert (now["name"], now["issuing_organization"], now["date_obtained"], now["credential_id"]) == (_shown("en")[0], "IHK", "2020", None)


@pytest.mark.asyncio
async def test_a_wording_that_moved_with_the_name_is_no_change_from_elsewhere(db, open_editor):  # noqa: F811
    """A respelled degree at another school: the save itself exchanges the alias."""
    ed = await open_editor("en")
    before = await _now(db, "education")
    sec = await ed.section("education", _shown("en")[1])
    typed = sec["content"].replace("Industrial Engineer", "Industrial-Engineer").replace(_shown("en")[2], "Elsewhere College")
    assert await ed.save(sec["section_id"], typed.replace("2014-03", "2015-03")) == "replaced"
    assert await ed.save(sec["section_id"], sec["content"]) == "saved"
    after = await _now(db, "education")
    assert sorted(after.pop("degree_aliases")) == sorted(before.pop("degree_aliases")) and after == before


@pytest.mark.asyncio
async def test_a_wording_changed_elsewhere_is_not_reset_by_a_new_date(db, open_editor):  # noqa: F811
    ed = await open_editor("en")
    sec = await ed.section("certification", _shown("en")[0])
    await ed.save(sec["section_id"], "Corrected · IHK · 2020")
    pair = {"de": _shown("de")[0], "en": "Named elsewhere"}
    await _change(db, "certification", names_by_language={"name": pair})
    assert await ed.save(sec["section_id"], "Corrected · IHK · 2021") == "kept_newer"
    now = await _now(db, "certification")
    assert (now["names_by_language"]["name"], now["date_obtained"], ed.kept) == (pair, "2021", ["name"])


@pytest.mark.asyncio
async def test_a_field_this_cv_changed_two_saves_ago_can_be_typed_back(db, open_editor):  # noqa: F811
    ed = await open_editor("en")
    name = _shown("en")[0]
    sec = await ed.section("certification", name)
    await ed.save(sec["section_id"], f"{name} · TÜV · 2020")
    await _change(db, "certification", credential_id="GG-77")
    await ed.save(sec["section_id"], f"{name} · TÜV · 2021")
    await _change(db, "certification", credential_url="https://example.org/gg-77")
    assert await ed.save(sec["section_id"], f"{name} · IHK · 2021") == "saved"
    now = await _now(db, "certification")
    assert (now["issuing_organization"], now["date_obtained"], now["credential_id"]) == ("IHK", "2021", "GG-77")


@pytest.mark.asyncio
async def test_the_other_recorded_wording_in_the_text_is_not_typed_anew(db, open_editor):  # noqa: F811
    ed = await open_editor("en")
    german = _shown("de")[0]
    sec = await ed.section("certification", _shown("en")[0])
    await ed.save(sec["section_id"], f"{german} · IHK · 2021")
    pair = {"de": "Umbenannt", "en": "Renamed"}
    await _change(db, "certification", name="Umbenannt", names_by_language={"name": pair})
    assert await ed.save(sec["section_id"], f"{german} · IHK · 2022") == "kept_newer"
    now = await _now(db, "certification")
    assert (now["name"], now["names_by_language"]["name"], now["date_obtained"]) == ("Umbenannt", pair, "2022")


@pytest.mark.asyncio
async def test_the_other_schools_other_names_go_with_it(db, open_editor):  # noqa: F811
    ed = await open_editor("de")
    sec = await ed.section("education", _shown("de")[1])
    await ed.save(sec["section_id"], _text("education", OTHER["education"]))
    await _change(db, "education", institution="Body elsewhere")
    await patch_profile_section(
        "education", await _entries(db, "education"), db, user_id=HARNESS_USER_ID,
        then=[SetNameWordings(section="education", entry_id=EDU, field="institution", aliases=["Body alias"])])
    assert (await _now(db, "education"))["institution_aliases"] == ["Body alias"]
    await ed.save(sec["section_id"], _text("education", {**OTHER["education"], "degree": "Typed name", "end_date": "2025-05"}))
    now = await _now(db, "education")
    assert now["institution"] == "IU Berlin" and not now.get("institution_aliases")


@pytest.mark.asyncio
async def test_another_issuer_and_date_beside_a_name_changed_elsewhere(db, open_editor):  # noqa: F811
    """The name stays as it is there; both what went and what stayed is said."""
    ed = await open_editor("en")
    sec = await ed.section("certification", _shown("en")[0])
    await ed.save(sec["section_id"], "First aider · DRK · 2024")
    await _change(db, "certification", name="Ersthelferin", credential_id="EH-1")
    assert await ed.save(sec["section_id"], "First aider · ASB · 2025") == "replaced"
    now = await _now(db, "certification")
    assert (now["name"], now["issuing_organization"], now["date_obtained"], now["credential_id"]) == ("Ersthelferin", "ASB", "2025", None)
    assert (ed.removed, ed.kept) == (["credential_id"], ["name"])


@pytest.mark.asyncio
async def test_without_an_earlier_save_nothing_is_called_newer(db, open_editor):  # noqa: F811
    ed = await open_editor("en")
    name = _shown("en")[0]
    sec = await ed.section("certification", name)
    await _change(db, "certification", issuing_organization="TÜV")
    assert await ed.save(sec["section_id"], f"{name} · IHK · 2021") == "saved" and ed.kept == []
    now = await _now(db, "certification")
    assert (now["issuing_organization"], now["date_obtained"]) == ("TÜV", "2021")


@pytest.mark.asyncio
async def test_a_bullet_typed_with_another_degree_can_be_taken_out(db, open_editor):  # noqa: F811
    ed = await open_editor("de")
    sec = await ed.section("education", _shown("de")[1])
    text = _text("education", OTHER["education"])
    await ed.save(sec["section_id"], text)
    await _change(db, "education", grade="2,0")
    assert await ed.save(sec["section_id"], text.split("\n")[0] + "\n") == "saved"
    now = await _now(db, "education")
    assert not now.get("bullets") and now["grade"] == "2,0"


@pytest.mark.asyncio
async def test_a_bullet_this_cv_added_can_still_be_taken_out(db, open_editor):  # noqa: F811
    ed = await open_editor("de")
    sec = await ed.section("education", _shown("de")[1])
    line = sec["content"].split("\n")[0]
    await ed.save(sec["section_id"], line + "\nOne\nTwo")
    await _change(db, "education", grade="1,0")
    assert await ed.save(sec["section_id"], line + "\nTwo") == "saved"
    now = await _now(db, "education")
    assert (now["id"], now["bullets"], now["grade"]) == (EDU, ["Thesis on routes", "Two"], "1,0")


@pytest.mark.asyncio
async def test_a_date_typed_in_another_form_is_still_this_cvs_own_save(db, open_editor):  # noqa: F811
    ed = await open_editor("en")
    before = await _now(db, "certification")
    sec = await ed.section("certification", _shown("en")[0])
    await ed.save(sec["section_id"], "First aider · DRK · 03.2024")
    await ed.save(sec["section_id"], sec["content"])
    assert await _now(db, "certification") == before
    # and the same date in the next text is not typed anew
    await ed.save(sec["section_id"], "First aider · DRK · 03.2024")
    await _change(db, "certification", credential_id="GG-77")
    assert await ed.save(sec["section_id"], "First aider · DRK · 03.2024") == "unchanged"
    await _change(db, "certification", date_obtained="2024-04")
    assert await ed.save(sec["section_id"], "First aider · DRK · 03.2024") == "kept_newer"
    assert (await _now(db, "certification"))["date_obtained"] == "2024-04"


@pytest.mark.asyncio
async def test_a_bullet_of_the_other_degree_goes_with_it(db, open_editor):  # noqa: F811
    """One line without a break leaves the bullets of this entry alone, not another's."""
    ed = await open_editor("de")
    before = await _now(db, "education")
    sec = await ed.section("education", _shown("de")[1])
    line = sec["content"].split("\n")[0]
    await ed.save(sec["section_id"], _text("education", OTHER["education"]))
    await ed.save(sec["section_id"], _text("education", {**OTHER["education"], "end_date": "2021-10"}) + "\nLater")
    await ed.save(sec["section_id"], line.replace("2014-03", "2014-04"))
    assert (await _now(db, "education"))["bullets"] == before["bullets"]

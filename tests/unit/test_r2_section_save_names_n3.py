# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING N-3 — a certificate or degree edited in a CV and saved to the profile too: all
of the edit or nothing, through the real route, for an entry with two recorded names."""
from __future__ import annotations

import json

import pytest

from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_certificates import ADR_EN, ID, KEY, CertificateProvider, generate, pin
from tests.support.r2_profile_doors import DE, EN, _vault, db  # noqa: F401 — db is a fixture
from tests.support.r2_section_editor import (  # noqa: F401 — open_editor is a fixture
    ADR_DE, SCHOOL_DE, SCHOOL_EN, _cert, _edu, _shown, _vault_json, open_editor,
)


# ── (c) another certificate, another degree ────────────────────────────────


@pytest.mark.parametrize("lang", ["en", "de"])
@pytest.mark.asyncio
async def test_a_retyped_certificate_replaces_the_whole_entry(db, open_editor, lang):
    ed = await open_editor(lang)
    before = await _cert(db)
    sec = await ed.section("certification", _shown(lang)[0])
    assert await ed.save(sec["section_id"], "First aider · DRK · 2024") == "replaced"
    assert ed.removed == ["credential_id", "credential_url", "other_names"]
    new = await _cert(db, "First aider")
    assert not (new["credential_id"] or new["credential_url"] or new["expiry_date"])
    assert (new["issuing_organization"], new["date_obtained"]) == ("DRK", "2024")
    assert not new.get("names_by_language"), "the old name's wordings are gone"
    assert await _cert(db) is None, "nothing takes it for the old one"
    assert not [c for c in (await _vault(db))["certifications"] if c["name"] in (ADR_DE, ADR_EN)]
    # undo: the generated text again brings everything back
    assert await ed.save(sec["section_id"], sec["content"]) == "saved"
    assert await _cert(db) == before and await _cert(db, "First aider") is None


@pytest.mark.parametrize("lang", ["en", "de"])
@pytest.mark.asyncio
async def test_a_retyped_degree_replaces_the_whole_entry(db, open_editor, lang):
    ed = await open_editor(lang)
    before = await _edu(db)
    sec = await ed.section("education", _shown(lang)[1])
    assert await ed.save(sec["section_id"], "MBA · Marketing · IU Berlin · 2019-10 · 2021-09") == "replaced"
    assert ed.removed == ["grade", "thesis_title", "relevant_coursework", "bullets", "other_names"]
    e = await _edu(db)
    assert [e[k] for k in ("degree", "field", "institution", "start_date", "end_date")] == [
        "MBA", "Marketing", "IU Berlin", "2019-10", "2021-09"]
    assert not e.get("names_by_language") and not e.get("degree_aliases") and not e.get("institution_aliases")
    assert not (e["grade"] or e["thesis_title"] or e["relevant_coursework"] or e.get("bullets"))
    assert e["id"] == before["id"]
    assert await ed.save(sec["section_id"], sec["content"]) == "saved"
    after = await _edu(db)
    assert sorted(after.pop("degree_aliases")) == sorted(before.pop("degree_aliases")) and after == before


@pytest.mark.asyncio
async def test_the_next_cv_never_prints_a_mix(db, open_editor):
    from applire.models.job import JobAnalysis
    from applire.models.profile import MasterProfile

    ed = await open_editor("en")
    sec = await ed.section("certification", ADR_EN)
    await ed.save(sec["section_id"], "First aider · DRK · 2024")
    await db.refresh(ed.cv)
    profile, job = await db.get(MasterProfile, ed.cv.profile_id), await db.get(JobAnalysis, ed.cv.job_analysis_id)
    await db.refresh(profile), await db.refresh(job)

    class Fits(CertificateProvider):
        async def aparse_json(self, prompt, system=None, **kw):
            return {"approved": True, "issues": [], "certificates": []}  # nothing judged: all are printed

    cv = await generate(db, profile, job, Fits(), lang="en")
    rows = {(c["name"], c["issuing_organization"], c["date_obtained"]) for c in cv.tailored_data["certifications"]}
    assert ("First aider", "DRK", "2024") in rows and not [r for r in rows if r[0] in (ADR_DE, ADR_EN)]


# ── (a) and (b): the same entry ────────────────────────────────────────────


@pytest.mark.parametrize("lang,typed", [("en", ADR_DE), ("de", ADR_EN), ("en", ADR_EN)])
@pytest.mark.asyncio
async def test_a_recorded_wording_keeps_the_names_and_saves_the_rest(db, open_editor, lang, typed):
    ed = await open_editor(lang)
    before = await _cert(db)
    sec = await ed.section("certification", _shown(lang)[0])
    assert await ed.save(sec["section_id"], f"{typed} · TÜV · 2021") == "replaced"
    # the names and the certificate stay; the other issuer's number does not
    assert await _cert(db) == {**before, "issuing_organization": "TÜV", "date_obtained": "2021",
                               "credential_id": None, "credential_url": None}
    assert ed.removed == ["credential_id", "credential_url"]


@pytest.mark.parametrize("both", [True, False])
@pytest.mark.parametrize("lang,main,pair", [
    ("en", ADR_DE, {"de": ADR_DE, "en": "Better name"}),
    ("de", "Better name", {"de": "Better name", "en": ADR_EN}),
])
@pytest.mark.asyncio
async def test_only_the_name_corrects_the_wording_of_the_cvs_language(db, open_editor, lang, main, pair, both):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.second_wording import refused_wording

    ed = await open_editor(lang, _vault_json(both))
    before = await _cert(db)
    sec = await ed.section("certification", _shown(lang)[0])
    tail = sec["content"].partition(" · ")[2]
    assert await ed.save(sec["section_id"], f"Better name · {tail}") == "saved"
    now = await _cert(db)
    assert (now["name"], now["names_by_language"]["name"]) == (main, pair) and now["id"] == before["id"]
    assert not refused_wording(MasterProfileData.model_validate(await _vault(db)), ID["adr"], "name", _shown(lang)[0])
    await ed.save(sec["section_id"], sec["content"])
    assert await _cert(db) == before


@pytest.mark.parametrize("lang,main,pair", [
    ("en", DE, {"de": DE, "en": "Better degree"}), ("de", "Better degree", {"de": "Better degree", "en": EN}),
])
@pytest.mark.asyncio
async def test_only_the_degree_corrects_the_wording_of_the_cvs_language(db, open_editor, lang, main, pair):
    ed = await open_editor(lang)
    before = await _edu(db)
    sec = await ed.section("education", _shown(lang)[1])
    assert await ed.save(sec["section_id"], sec["content"].replace(_shown(lang)[1], "Better degree")) == "saved"
    e = await _edu(db)
    assert (e["degree"], e["names_by_language"]["degree"]) == (main, pair)
    assert e["names_by_language"]["institution"] == {"de": SCHOOL_DE, "en": SCHOOL_EN} and e["grade"] == "1,3"
    await ed.save(sec["section_id"], sec["content"])
    after = await _edu(db)
    assert sorted(after.pop("degree_aliases")) == sorted(before.pop("degree_aliases")) and after == before


@pytest.mark.asyncio
async def test_a_respelled_name_is_a_correction_also_beside_a_new_date(db, open_editor):
    ed = await open_editor("en")
    sec = await ed.section("certification", ADR_EN)
    await ed.save(sec["section_id"], "Dangerous-Goods Safety Adviser · IHK · 2021")
    now = await _cert(db)
    assert now["names_by_language"]["name"] == {"de": ADR_DE, "en": "Dangerous-Goods Safety Adviser"}
    assert now["date_obtained"] == "2021"


@pytest.mark.asyncio
async def test_another_school_alone_is_a_correction_and_with_a_date_another_one(db, open_editor):
    ed = await open_editor("de")
    sec = await ed.section("education", DE)
    await ed.save(sec["section_id"], sec["content"].replace(SCHOOL_DE, "TU Musterstadt-Nord"))
    e = await _edu(db)
    assert e["names_by_language"]["institution"] == {"de": "TU Musterstadt-Nord", "en": SCHOOL_EN} and e["degree"] == DE
    await ed.save(sec["section_id"], sec["content"].replace(SCHOOL_DE, "FH Anderswo").replace("2014-03", "2015-03"))
    e = await _edu(db)
    assert (e["institution"], e["end_date"], e["degree"]) == ("FH Anderswo", "2015-03", DE)
    assert set(e["names_by_language"]) == {"degree"} and e["degree_aliases"], "the degree's own names stay"
    assert not (e["grade"] or e["thesis_title"] or e.get("bullets") or e.get("institution_aliases"))


# ── the order of two saves ─────────────────────────────────────────────────


@pytest.mark.parametrize("lang", ["en", "de"])
@pytest.mark.parametrize("first", ["name", "rest"])
@pytest.mark.asyncio
async def test_two_saves_end_where_one_save_ends(db, open_editor, lang, first):
    ed = await open_editor(lang)
    before = await _cert(db)
    shown = _shown(lang)[0]
    sec = await ed.section("certification", shown)
    await ed.save(sec["section_id"], "First aider · IHK · 2020" if first == "name" else f"{shown} · DRK · 2024")
    await ed.save(sec["section_id"], "First aider · DRK · 2024")
    new = await _cert(db, "First aider")
    assert (new["issuing_organization"], new["date_obtained"]) == ("DRK", "2024") and not new.get("names_by_language")
    assert await _cert(db) is None
    again = await ed.save(sec["section_id"], "First aider · DRK · 2024")
    assert again == "unchanged" and (await _cert(db, "First aider"))["id"] == new["id"]
    await ed.save(sec["section_id"], sec["content"])
    assert await _cert(db) == before


@pytest.mark.asyncio
async def test_undo_leaves_what_somebody_changed_in_the_profile_since(db, open_editor):
    from applire.services.profile import patch_profile_section

    ed = await open_editor("en")
    sec = await ed.section("certification", ADR_EN)
    await ed.save(sec["section_id"], f"{ADR_EN} · DRK · 2024")
    rows = (await _vault(db))["certifications"]
    next(c for c in rows if c["id"] == ID["adr"])["issuing_organization"] = "TÜV Nord"
    await patch_profile_section("certifications", rows, db, user_id=HARNESS_USER_ID)
    await ed.save(sec["section_id"], sec["content"])
    now = await _cert(db)
    # N-3d: the text said DRK last, so IHK is typed; the entry is replaced by the text
    assert (now["issuing_organization"], now["date_obtained"]) == ("IHK", "2020")


@pytest.mark.asyncio
async def test_undo_of_a_date_leaves_an_issuer_changed_since_and_says_so(db, open_editor):
    from applire.services.profile import patch_profile_section

    ed = await open_editor("en")
    sec = await ed.section("certification", ADR_EN)
    await ed.save(sec["section_id"], f"{ADR_EN} · IHK · 2024")
    rows = (await _vault(db))["certifications"]
    next(c for c in rows if c["id"] == ID["adr"])["issuing_organization"] = "TÜV Nord"
    await patch_profile_section("certifications", rows, db, user_id=HARNESS_USER_ID)
    assert await ed.save(sec["section_id"], sec["content"]) == "kept_newer"
    now = await _cert(db)
    assert (now["issuing_organization"], now["date_obtained"], now["credential_id"]) == ("TÜV Nord", "2020", "X-1")
    assert ed.kept == ["issuing_organization"]


# ── (d) told, never silent ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_what_cannot_be_saved_is_told_and_changes_nothing(db, open_editor, monkeypatch):
    from applire.services.profile import commit as commit_mod, patch_profile_section
    from applire.services.profile.import_guard import ImportInProgressError

    ed = await open_editor("en")
    sec = await ed.section("certification", ADR_EN)
    before = await _vault(db)
    assert await ed.save(sec["section_id"], "First aider · DRK · 2024", to_profile=False) is None
    assert await ed.save(sec["section_id"], " · DRK · 2024") == "no_name"
    assert await ed.save(sec["section_id"], f"{ADR_DE} · IHK · 2020") == "unchanged"
    assert await _vault(db) == before

    def refuse(*a, **k):
        raise ImportInProgressError(HARNESS_USER_ID)

    with monkeypatch.context() as m:
        m.setattr(commit_mod, "refuse_if_importing", refuse)
        assert await ed.save(sec["section_id"], "First aider · DRK · 2024") == "import_running"
    assert await _vault(db) == before
    assert (await ed.section("certification", "First aider"))["has_override"], "the CV holds the edit"
    await patch_profile_section("certifications", [c for c in before["certifications"] if c["id"] != ID["adr"]], db, user_id=HARNESS_USER_ID)
    assert await ed.save(sec["section_id"], "First aider · DRK · 2025") == "no_entry"
    assert await _cert(db, "First aider") is None


@pytest.mark.asyncio
async def test_a_skill_or_bullet_taken_out_is_still_in_the_profile_and_told(db, open_editor):
    pj = _vault_json()
    ed = await open_editor("en", pj)
    sec = await ed.section("education", EN)
    assert await ed.save(sec["section_id"], sec["content"].split("\n")[0].replace("2014-03", "2014-04") + "\nChoir treasurer") == "saved"
    assert (await _edu(db))["bullets"] == ["Thesis on routes", "Choir treasurer"]
    # a line without a break leaves the bullets alone; what this CV had added can be
    # taken back; what it printed at first stays in the profile, and that is said
    line = sec["content"].split("\n")[0]
    assert await ed.save(sec["section_id"], line.replace("2014-03", "2014-05")) == "saved"
    assert (await _edu(db))["bullets"] == ["Thesis on routes", "Choir treasurer"]
    assert await ed.save(sec["section_id"], line + "\n") == "saved"
    assert (await _edu(db))["bullets"] == ["Thesis on routes"]
    await db.refresh(ed.cv)
    ed.cv.content_snapshot = {**ed.cv.content_snapshot, "education": [line + "\nThesis on routes"]}
    await db.commit()
    before = await _edu(db)
    assert await ed.save(sec["section_id"], line + "\n") == "saved_kept"
    assert await ed.save(sec["section_id"], line) == "unchanged", "nothing was taken out"
    assert await ed.save(sec["section_id"], "") == "saved_kept"
    assert await _edu(db) == before
    assert await ed.save("introduction", "A new opening") is None, "never saved to the profile"
    await db.refresh(ed.cv)
    ed.cv.tailored_data = {**ed.cv.tailored_data, "skills": ["Python", "Excel"]}
    ed.cv.content_snapshot = {**ed.cv.content_snapshot, "skills": ["Python", "Excel"]}
    await db.commit()
    assert await ed.save("skills", "Python") == "saved_kept"
    assert await ed.save("skills", "Python\nExcel\nSQL") == "saved"


# ── the certificate list and the pins afterwards ───────────────────────────


@pytest.mark.asyncio
async def test_list_and_pins_after_a_replacement_and_its_undo(db, open_editor):
    from applire.services import certificate_panel as cp

    ed = await open_editor("en", pins=[pin("adr")])
    sec = await ed.section("certification", ADR_EN)

    async def view():
        v = await cp.certificates_of(ed.cv_id, db, user_id=HARNESS_USER_ID)
        return {c.name: c for c in v.in_cv}, [KEY.get(c.certificate_id) for c in v.left_out]

    shown, _ = await view()
    assert shown[ADR_EN].pinned and shown[ADR_EN].reason == "fits"
    await ed.save(sec["section_id"], "First aider · DRK · 2024")
    shown, left = await view()
    row = shown["First aider"]
    assert (row.reason, row.pinned, row.deleted_from_profile) == (None, False, False)
    assert row.certificate_id == (await _cert(db, "First aider"))["id"] and "adr" not in left
    await ed.save(sec["section_id"], sec["content"])
    shown, _ = await view()
    assert shown[ADR_EN].pinned and shown[ADR_EN].reason == "fits"
    # a corrected name is the same certificate: pin and reason stay
    await ed.save(sec["section_id"], "Dangerous Goods Officer · IHK · 2020")
    shown, _ = await view()
    assert shown["Dangerous Goods Officer"].pinned and shown["Dangerous Goods Officer"].reason == "fits"


@pytest.mark.asyncio
async def test_a_degree_without_a_mapping_gets_its_other_names_back(db, open_editor):
    pj = _vault_json()
    del pj["education"][0]["names_by_language"]
    ed = await open_editor("de", pj)
    before = await _edu(db)
    sec = await ed.section("education", DE)
    line = sec["content"].split("\n")[0]
    assert await ed.save(sec["section_id"], "MBA · Marketing · IU Berlin · 2019-10 · 2021-09\nOwn bullet") == "replaced"
    e = await _edu(db)
    assert e["bullets"] == ["Own bullet"] and not e.get("degree_aliases")
    # one line, the old degree with another date only: what went with it is back
    assert await ed.save(sec["section_id"], line.replace("2014-03", "2014-05")) == "saved"
    assert {**before, "end_date": "2014-05"} == await _edu(db), "the other degree's bullet went with it"
    assert await ed.save(sec["section_id"], sec["content"]) == "saved"
    assert await _edu(db) == before


@pytest.mark.asyncio
async def test_what_somebody_removed_since_does_not_come_back(db, open_editor):
    from applire.services.profile import patch_profile_section

    ed = await open_editor("de")
    sec = await ed.section("education", DE)
    line = sec["content"].split("\n")[0]
    await ed.save(sec["section_id"], line.replace("2014-03", "2014-05"))
    rows = (await _vault(db))["education"]
    rows[0].update({"degree_aliases": [EN], "grade": None})
    await patch_profile_section("education", rows, db, user_id=HARNESS_USER_ID)
    await ed.save(sec["section_id"], sec["content"])
    e = await _edu(db)
    assert (e["degree_aliases"], e["grade"], e["end_date"]) == ([EN], None, "2014-03")


@pytest.mark.asyncio
async def test_an_alias_removed_after_a_correction_does_not_come_back(db, open_editor):
    from applire.services.profile import patch_profile_section

    ed = await open_editor("de")
    sec = await ed.section("education", DE)
    await ed.save(sec["section_id"], sec["content"].replace(DE, "Better degree"))
    rows = (await _vault(db))["education"]
    assert "Dipl.-Ing." in rows[0]["degree_aliases"]
    rows[0]["degree_aliases"] = [a for a in rows[0]["degree_aliases"] if a != "Dipl.-Ing."]
    await patch_profile_section("education", rows, db, user_id=HARNESS_USER_ID)
    await ed.save(sec["section_id"], sec["content"])
    e = await _edu(db)
    assert e["degree"] == DE and "Dipl.-Ing." not in e["degree_aliases"]


@pytest.mark.asyncio
async def test_new_dates_alone_keep_every_detail(db, open_editor):
    ed = await open_editor("de")
    before = await _edu(db)
    sec = await ed.section("education", DE)
    line = sec["content"].split("\n")[0].replace("2008-10", "2009-10").replace("2014-03", "2015-03")
    assert await ed.save(sec["section_id"], line) == "saved" and ed.removed == []
    assert await _edu(db) == {**before, "start_date": "2009-10", "end_date": "2015-03"}


@pytest.mark.parametrize("mapped", [True, False])
@pytest.mark.asyncio
async def test_a_second_save_of_another_degree_brings_nothing_of_the_old_one(db, open_editor, mapped):
    pj = _vault_json()
    if not mapped:
        del pj["education"][0]["names_by_language"]
    ed = await open_editor("de", pj)
    before = await _edu(db)
    sec = await ed.section("education", DE)
    await ed.save(sec["section_id"], "MBA · Marketing · IU Berlin · 2019-10 · 2021-09")
    assert await ed.save(sec["section_id"], "MBA · Marketing · IU Berlin · 2019-10 · 2022-09") == "saved"
    e = await _edu(db)
    assert e["end_date"] == "2022-09" and not e.get("degree_aliases") and not e.get("bullets") and not e["grade"]
    # one line without a break: the bullets went with the entry, so they come back with it
    line = sec["content"].split("\n")[0]
    await ed.save(sec["section_id"], line.replace("2014-03", "2014-04"))
    assert (await _edu(db))["bullets"] == before["bullets"]


@pytest.mark.asyncio
async def test_a_replaced_entry_never_says_that_something_is_still_there(db, open_editor):
    pj = _vault_json()
    pj["education"][0] = {k: pj["education"][0][k] for k in ("id", "degree", "institution", "field", "start_date", "end_date")}
    ed = await open_editor("de", pj)
    sec = await ed.section("education", DE)
    await db.refresh(ed.cv)
    ed.cv.content_snapshot = {**ed.cv.content_snapshot, "education": [sec["content"].split("\n")[0] + "\nLong gone"]}
    await db.commit()
    assert await ed.save(sec["section_id"], "MBA · Marketing · IU Berlin · 2019-10 · 2021-09\n") == "saved"
    assert ed.removed == []


@pytest.mark.asyncio
async def test_an_expiry_date_goes_unless_it_is_in_the_text(db, open_editor):
    pj = _vault_json()
    next(c for c in pj["certifications"] if c["id"] == ID["adr"])["expiry_date"] = "2029"
    ed = await open_editor("en", pj)
    before = await _cert(db)
    sec = await ed.section("certification", ADR_EN)
    assert sec["content"].endswith(" · 2029")
    assert await ed.save(sec["section_id"], "First aider · DRK · 2024") == "replaced"
    assert "expiry_date" in ed.removed and (await _cert(db, "First aider"))["expiry_date"] is None
    await ed.save(sec["section_id"], "First aider · DRK · 2024 · 2026")
    assert (await _cert(db, "First aider"))["expiry_date"] == "2026" and ed.removed == []
    await ed.save(sec["section_id"], sec["content"])
    assert await _cert(db) == before


def test_every_field_of_the_entry_has_a_fate_when_it_is_replaced():
    from applire.schemas.profile import Certification, EducationEntry
    from applire.services.cv_entry_save import DETAILS
    from applire.services.cv_section_editor import ENTRY_FIELDS

    other = {  # neither in the edited line nor a detail that goes
        "certification": {"id",  # a new one
                          "names_by_language",  # the old name's wordings go
                          "status"},  # how sure the entry is, no fact of the certificate
        "education": {"id",  # stays: a pin on a degree is resolved by its quoted text
                      "names_by_language", "degree_aliases", "institution_aliases"},  # go with their name
    }
    for kind, model in (("certification", Certification), ("education", EducationEntry)):
        assert set(model.model_fields) == {*ENTRY_FIELDS[kind], *DETAILS[kind], *other[kind]}


@pytest.mark.asyncio
async def test_without_a_second_wording_everything_is_saved_as_before(db, open_editor):
    ed = await open_editor("de")
    sec = await ed.section("certification", "Staplerschein")
    assert await ed.save(sec["section_id"], "Kranschein · TÜV · 2022") == "saved"
    new = await _cert(db, "Kranschein")
    assert (new["issuing_organization"], new["date_obtained"]) == ("TÜV", "2022")
    assert "Staplerschein" not in json.dumps((await _vault(db))["certifications"], ensure_ascii=False)

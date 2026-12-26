# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rulings N-1, N-2, N-4, N-5 (#889): a name of the second CV that is not the same is asked
about, never stored behind the person's back, and a name that stands nowhere is said."""
from __future__ import annotations

import json

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    _doc, _match,
    CERT, DE, EDU, EN, ENGLISH_DEGREE, JOB, Reader, SILENT, _card_client, _entry, _held, _mcp, _names,
    _open_disputes, _profile, _second_cv, _seed, _vault, db,
)

DEPUTY, HEAD = "Stellvertretende Stationsleitung", "Head Nurse"
CLINIC = "Klinikum Nord"


def _no(a, b):
    return (False, "de", "en") if {a, b} == {DEPUTY, HEAD} else (True, "de", "en")


def _no_english_first(a, b):
    return (False, "en", "de")


def _nurse(role=DEPUTY, **job) -> dict:
    pj = _profile()
    pj["work_experience"][0].update({"company": CLINIC, "role": role, "start_date": "2018-04", **job})
    pj["education"], pj["certifications"] = [], []
    return pj


async def _nurse_cv(db, role=HEAD, verdict=_no, ops=None, **job):
    entry = {"company": CLINIC, "role": role, "start_date": "2018-04", **job}
    ops = [_match(f"{CLINIC} / {role}")] if ops is None else ops
    provider = Reader(ops, verdict=verdict)
    return await _doc(db, provider, work_experience=[entry]), provider


def _asked(pj):
    return [(c["field"], c["existing_value"], c["incoming_value"]) for c in _open_disputes(pj)]


async def _answer(db, conflict_id, resolution):
    async with await _card_client(db) as ac:
        return await ac.post(f"/api/profile/conflicts/{conflict_id}/resolve", json={"resolution": resolution})


# ── N-1: a "no" takes the alias back and asks ──────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("stored,incoming,verdict", [(DEPUTY, HEAD, _no), (HEAD, DEPUTY, _no_english_first)])
@pytest.mark.parametrize("ops", [
    None, [{"op": "upsert_work", "ref": "w1", "target": JOB, "company": CLINIC, "role": "?", "start_date": "2018-04"}],
])
async def test_a_higher_title_is_asked_about_and_no_writer_sees_it(db, stored, incoming, verdict, ops):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import names

    await _seed(db, _nurse(stored))
    outcome, _p = await _nurse_cv(db, incoming, verdict, ops and [{**ops[0], "role": incoming}])
    pj = await _vault(db)
    assert _asked(pj) == [("role", stored, incoming)] and len(pj["work_experience"]) == 1
    entry = _entry(pj, "work_experience", JOB)
    assert incoming not in json.dumps(entry) and entry["role"] == stored
    for lang in ("de", "en"):
        view = names.for_document(MasterProfileData.model_validate(pj), lang)
        assert incoming not in json.dumps(view["work_experience"], default=lambda m: m.model_dump(mode="json"))
    # one question, not also a receipt; the import does not claim to have written it
    assert not outcome.not_applied
    record = pj["metadata"]["enrichment_history"][-1]
    assert not [c for c in record["changes"] if c["field"] == "role_aliases"]
    assert not [m for m in record.get("matched", []) if m.get("aliases_added", {}).get("role_aliases")]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["existing", "incoming", "same", "both"])
async def test_the_question_is_asked_once_whatever_the_answer(db, answer):
    await _seed(db, _nurse())
    await _nurse_cv(db)
    started = await _mcp("run_interview", {}, db, Reader())
    outcome = {"existing": "keep_current", "incoming": "take_new", "same": "same_two_languages", "both": "keep_both"}[answer]
    assert started["current_conflict"]["outcomes"] == ["same_two_languages", "keep_current", "take_new", "keep_both"]
    turn = await _mcp("send_message", {"session_id": started["session_id"], "outcome": outcome}, db, Reader())
    assert turn["interpreted"]["outcome"] == outcome and not _asked(await _vault(db))
    # the same CV again: whatever op the model picks, nothing is asked and nothing comes back
    for ops in (
        None,
        [{"op": "flag_conflict", "target": JOB, "field": "role", "existing": DEPUTY, "incoming": HEAD}],
        [{"op": "upsert_work", "ref": "w1", "target": JOB, "company": CLINIC, "role": HEAD, "start_date": "2018-04"}],
    ):
        again, _p = await _nurse_cv(db, ops=ops)
        pj = await _vault(db)
        assert not _asked(pj) and again.not_applied_loss_count == 0, (ops, again.not_applied)
        assert len(pj["work_experience"]) == (2 if answer == "both" else 1)
        first = _entry(pj, "work_experience", JOB)
        if answer in ("existing", "both"):
            assert HEAD not in json.dumps(first)
    if answer == "incoming":  # the first CV once more: that name was given up
        await _nurse_cv(db, DEPUTY)
        pj = await _vault(db)
        assert not _asked(pj) and DEPUTY not in json.dumps(_entry(pj, "work_experience", JOB))


@pytest.mark.asyncio
async def test_an_edited_name_is_asked_about_again(db):
    await _seed(db, _nurse())
    await _nurse_cv(db)
    await _answer(db, _open_disputes(await _vault(db))[0]["conflict_id"], "existing")
    row = {**(await _vault(db))["work_experience"][0], "role": "Pflegefachkraft"}
    await _mcp("update_profile", {"section": "work_experience", "data": [row]}, db, Reader())
    await _nurse_cv(db, verdict=lambda a, b: (False, "de", "en"))
    assert _asked(await _vault(db)) == [("role", "Pflegefachkraft", HEAD)]


@pytest.mark.asyncio
async def test_an_open_question_is_not_asked_twice(db):
    await _seed(db, _nurse())
    await _nurse_cv(db)
    await _nurse_cv(db)
    pj = await _vault(db)
    assert len(_asked(pj)) == 1 and HEAD not in json.dumps(_entry(pj, "work_experience", JOB))


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [
    None, lambda a, b: (True, "de", "de"), lambda a, b: (True, None, "en"), lambda a, b: ("no", "de", "en"),
])
async def test_without_a_clear_reply_the_alias_goes_and_a_receipt_names_it(db, verdict):
    await _seed(db, _nurse())
    outcome, _p = await _nurse_cv(db, verdict=verdict)
    pj = await _vault(db)
    assert not _asked(pj) and HEAD not in json.dumps(_entry(pj, "work_experience", JOB))
    assert [(i.section, i.label, i.reason) for i in outcome.not_applied] == [("work_experience", HEAD, "field_populated")]


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [_no, None])
async def test_an_alias_that_was_there_before_is_not_touched(db, verdict):
    await _seed(db, _nurse(role_aliases=[HEAD]))
    await _nurse_cv(db, verdict=verdict)
    pj = await _vault(db)
    assert _entry(pj, "work_experience", JOB)["role_aliases"] == [HEAD] and not _asked(pj)


@pytest.mark.asyncio
async def test_a_further_role_with_its_own_start_is_no_name_of_this_one(db):
    await _seed(db, _nurse())
    op = {"op": "upsert_work", "ref": "w1", "target": JOB, "company": CLINIC, "role": HEAD, "start_date": "2022-01"}
    await _nurse_cv(db, ops=[op], start_date="2022-01")
    entry = _entry(await _vault(db), "work_experience", JOB)
    assert entry["role_aliases"] == [HEAD] and entry["dated_role_aliases"][0]["since"] == "2022-01"


@pytest.mark.asyncio
@pytest.mark.parametrize("stored,incoming", [("Product Owner", "Product-Owner"), ("Teamleitung", "TEAMLEITUNG")])
async def test_another_spelling_stays_quiet(db, stored, incoming):
    await _seed(db, _nurse(stored))
    outcome, provider = await _nurse_cv(db, incoming)
    assert not provider.asked and not _asked(await _vault(db)) and not outcome.not_applied


@pytest.mark.asyncio
async def test_a_title_that_only_drops_the_qualifier_is_no_name_either(db):
    await _seed(db, _nurse())
    outcome, provider = await _nurse_cv(db, "Stationsleitung")
    pj = await _vault(db)
    assert not provider.asked and not _asked(pj) and not outcome.not_applied
    assert _entry(pj, "work_experience", JOB)["role_aliases"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("company,verdict,want", [
    ("Klinikum Nord gGmbH", lambda a, b: (False, "de", "en"), None),  # the same place, written longer
    ("North Hospital", lambda a, b: (True, "de", "en"), "kept"),
    ("North Hospital", lambda a, b: (False, "de", "en"), "asked"),
    ("North Hospital", None, "told"),
])
async def test_the_employer_follows_the_same_rule(db, company, verdict, want):
    await _seed(db, _nurse())
    outcome, _p = await _nurse_cv(db, DEPUTY, verdict, company=company, ops=[_match(f"{company} / {DEPUTY}")])
    pj = await _vault(db)
    entry = _entry(pj, "work_experience", JOB)
    assert _asked(pj) == ([("company", CLINIC, company)] if want == "asked" else [])
    assert (entry.get("names_by_language") or {}).get("company") == ({"de": CLINIC, "en": company} if want == "kept" else None)
    assert (company in json.dumps(entry)) is (want in (None, "kept"))
    assert [i.label for i in outcome.not_applied] == ([company] if want == "told" else [])


@pytest.mark.asyncio
async def test_a_degree_the_facts_do_not_confirm_is_judged_too_and_two_degrees_stay_two(db):
    """Another end year: nothing is kept there, but the alias still needs a yes."""
    await _seed(db, _held(degree="Bachelor Logistik"))
    ops = [*SILENT, _match("TU Musterstadt / Master of Science in Logistics", EDU)]
    more = {"degree": "Master of Science in Logistics", "end_date": "2016-03"}
    await _second_cv(db, Reader(ops, verdict=lambda a, b: ("Bachelor" not in a, "de", "en")), edu=more)
    pj = await _vault(db)
    assert ("degree", "Bachelor Logistik", more["degree"]) in _asked(pj)
    assert more["degree"] not in json.dumps(_entry(pj, "education", EDU))


@pytest.mark.asyncio
async def test_a_yes_without_the_facts_stores_no_language_name(db):
    """The alias may stay, but which name goes into which document is not decided."""
    await _seed(db, _held(degree="Bachelor Logistik"))
    ops = [*SILENT, _match("TU Musterstadt / Bachelor of Logistics", EDU)]
    await _second_cv(db, Reader(ops), edu={"degree": "Bachelor of Logistics", "end_date": "2016-03"})
    entry = _entry(await _vault(db), "education", EDU)
    assert entry["degree_aliases"] == ["Bachelor of Logistics"] and "degree" not in (entry.get("names_by_language") or {})


# ── N-2: what stands nowhere is said ───────────────────────────────────────

GERMAN = {"id": EDU, "institution": "Universität zu Köln", "degree": "Bachelor", "field": "Betriebswirtschaft",
          "start_date": "2010-10", "end_date": "2013-09"}
ENGLISH = {"id": EDU, "institution": "University of Cologne", "degree": "Bachelor of Science",
           "field": "Business Administration", "start_date": "2010-10", "end_date": "2013-09"}


def _labels(outcome, section="education"):
    return [i.label for i in outcome.not_applied if i.section == section]


@pytest.mark.asyncio
@pytest.mark.parametrize("stored,incoming", [(GERMAN, ENGLISH), (ENGLISH, GERMAN)])
@pytest.mark.parametrize("verdict", [lambda a, b: (True, "de", "en"), lambda a, b: (False, "de", "en"), None])
async def test_a_translated_school_loses_no_name_silently(db, stored, incoming, verdict):
    pj = {**_profile(), "education": [stored], "certifications": []}
    await _seed(db, pj)
    name = f"{incoming['institution']} / {incoming['degree']}"
    outcome = await _doc(db, Reader([_match(name, EDU)], verdict=verdict), education=[incoming])
    pj = await _vault(db)
    assert len(pj["education"]) == 1
    entry = json.dumps(_entry(pj, "education", EDU), ensure_ascii=False)
    asked = [c["incoming_value"] for c in _open_disputes(pj)]
    for field in ("institution", "degree", "field"):
        told = incoming[field] in entry or incoming[field] in asked or any(incoming[field] in x for x in _labels(outcome))
        assert told or set(incoming[field].split()) <= set(stored[field].split()), field
    if verdict is None or verdict("", "")[0] is False:
        assert incoming["field"] in _labels(outcome)


@pytest.mark.asyncio
async def test_another_end_year_names_the_subject_that_was_not_taken(db):
    await _seed(db, _held(degree="Bachelor", field="Informatik"))
    ops = [*SILENT, _match("TU Musterstadt / Bachelor", EDU),
           {"op": "flag_conflict", "target": EDU, "field": "end_date", "existing": "2014-03", "incoming": "2013-09"}]
    outcome = await _second_cv(db, Reader(ops), edu={"degree": "Bachelor", "field": "Computer Science", "end_date": "2013-09"})
    assert _labels(outcome) == ["Computer Science"]
    assert outcome.not_applied_loss_count == 1 and outcome.merge_status == "partial"
    assert [c["field"] for c in _open_disputes(await _vault(db))] == ["end_date"]
    assert "field" not in _names(await _vault(db), "education", EDU)


@pytest.mark.asyncio
async def test_a_project_says_it_too_and_an_added_entry_says_nothing(db):
    pj = {**_nurse(), "projects": [{"id": "p1", "name": "Einführung Pflegedokumentation", "role": "Leitung"}]}
    await _seed(db, pj)
    ops = [_match("Nursing Records Rollout", "p1"), _match(f"{CLINIC} / {DEPUTY}"),
           {"op": "upsert_project", "ref": "n1", "name": "Ward Handbook", "role": "Author"}]
    outcome = await _doc(
        db, Reader(ops), work_experience=[{"company": CLINIC, "role": DEPUTY, "start_date": "2018-04"}],
        projects=[{"name": "Nursing Records Rollout", "role": "Lead"}, {"name": "Ward Handbook", "role": "Author"}],
    )
    assert _labels(outcome, "projects") == ["Nursing Records Rollout", "Lead"]
    assert not _labels(outcome, "work_experience")


@pytest.mark.asyncio
async def test_another_certificate_of_the_same_issuer_and_year_was_added_and_is_no_loss(db):
    await _seed(db, _held())
    outcome = await _second_cv(db, Reader([]), cert={"name": "Forklift Licence"})
    pj = await _vault(db)
    assert [c["name"] for c in pj["certifications"]][1:] == ["Forklift Licence"] and not _labels(outcome, "certifications")


@pytest.mark.asyncio
@pytest.mark.parametrize("edu", [
    {"degree": DE.upper()}, {"field": "logistik"}, {"institution": "TU  Musterstadt"}, {"degree": DE, "field": None},
])
async def test_a_spelling_or_a_shorter_name_says_nothing(db, edu):
    await _seed(db, _held(start_date="2008-10"))
    ops = [*SILENT, _match(f"{edu.get('institution', 'TU Musterstadt')} / {edu.get('degree', DE)}", EDU)]
    outcome = await _second_cv(db, Reader(ops), edu={"degree": DE, "end_date": "2015-03", **edu})
    assert not _labels(outcome)


@pytest.mark.asyncio
async def test_a_name_in_an_open_question_is_not_also_reported(db):
    await _seed(db, _held(field="Logistik", end_date="2014-03"))
    op = {**ENGLISH_DEGREE, "field": "Logistics Engineering", "end_date": "2015-03"}
    outcome = await _second_cv(db, Reader([*SILENT, op], verdict=_no_english_first),
                               edu={"field": "Logistics Engineering", "end_date": "2015-03"})
    pj = await _vault(db)
    assert EN in [c["incoming_value"] for c in _open_disputes(pj)]
    assert not _labels(outcome)


@pytest.mark.asyncio
async def test_certificates_that_got_no_english_name_each_leave_a_receipt(db):
    """The delivery case: a year on one side only, a shorter name, and a "no"."""
    stored = [
        {"id": "c-als", "name": "Erweiterte Reanimationsmaßnahmen (Advanced Life Support, ALS)", "issuing_organization": "Resuscitation Council UK"},
        {"id": "c-bls", "name": "Basismaßnahmen der Wiederbelebung (BLS)", "issuing_organization": "Resuscitation Council UK", "date_obtained": "2020"},
        {"id": "c-men", "name": "Kurs Praxisanleitung (Clinical Mentorship)", "issuing_organization": "University of Leeds", "date_obtained": "2021"},
    ]
    names = ["Advanced Life Support (ALS)", "Basic Life Support (BLS)", "Clinical Mentorship Course"]
    await _seed(db, {**_profile(), "education": [], "certifications": stored})
    ops = [_match(n, c["id"]) for n, c in zip(names, stored)]
    outcome = await _doc(db, Reader(ops, verdict=lambda a, b: (False, "de", "en")), certifications=[
        {"name": n, "issuing_organization": c["issuing_organization"], "date_obtained": c.get("date_obtained")}
        for n, c in zip(names, stored)])
    assert len((await _vault(db))["certifications"]) == 3
    told = " | ".join(_labels(outcome, "certifications"))
    assert [n for n in names if n not in told] == []


@pytest.mark.asyncio
async def test_a_name_is_not_taken_for_added_because_its_neighbour_was(db):
    """Same issuer, or same school and years: only one of the two was added."""
    stored = {"id": "c-als", "name": "Erweiterte Reanimationsmaßnahmen (Advanced Life Support, ALS)", "issuing_organization": "Resuscitation Council UK"}
    await _seed(db, {**_profile(), "certifications": [stored]})
    ops = [
        _match("Advanced Life Support (ALS)", "c-als"),
        {"op": "upsert_certification", "name": "Basic Life Support (BLS)", "issuing_organization": "Resuscitation Council UK"},
        {"op": "upsert_education", "institution": "University of Leeds", "degree": "Diploma", "field": "Law", "start_date": "2019-10", "end_date": "2021-07"},
        _match("University of Leeds / Certificate of Higher Education", EDU),
    ]
    school = {"institution": "University of Leeds", "start_date": "2019-10", "end_date": "2021-07"}
    outcome = await _doc(db, Reader(ops, verdict=lambda a, b: (False, "de", "en")), certifications=[
        {"name": n, "issuing_organization": "Resuscitation Council UK"} for n in ("Advanced Life Support (ALS)", "Basic Life Support (BLS)")
    ], education=[{**school, "degree": "Diploma", "field": "Law"}, {**school, "degree": "Certificate of Higher Education", "field": "Ethics"}])
    pj = await _vault(db)
    assert "Basic Life Support (BLS)" in [c["name"] for c in pj["certifications"]]
    assert "Law" in [e["field"] for e in pj["education"]]
    told = " | ".join([*_labels(outcome, "certifications"), *_labels(outcome, "education")])
    assert "Advanced Life Support (ALS)" in told and "Basic Life" not in told
    assert "Ethics" in told or "Ethics" in json.dumps(pj["education"]) or "Ethics" in json.dumps(pj["metadata"]["pending_conflicts"])


# ── N-4: a question the import answered is gone for good ───────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["rest", "review"])
async def test_a_question_a_later_import_answered_is_gone_and_its_answer_writes_nothing(db, door):
    await _seed(db, _held())
    await _second_cv(db, Reader([*SILENT, ENGLISH_DEGREE], verdict=_no_english_first))
    old = _open_disputes(await _vault(db))
    assert [c["field"] for c in old] == ["degree"]
    started = await _mcp("run_interview", {}, db, Reader())  # opened before the second import

    await _second_cv(db, Reader())
    before = await _vault(db)  # reloaded from the database
    assert not _open_disputes(before) and _names(before, "education", EDU)["degree"] == {"de": DE, "en": EN}
    if door == "rest":
        assert (await _answer(db, old[0]["conflict_id"], "incoming")).status_code == 404
    else:
        turn = await _mcp("send_message", {"session_id": started["session_id"], "outcome": "keep_both"}, db, Reader())
        assert turn["interpreted"]["already_answered"] is True and turn["interpreted"]["outcome"] is None
    after = await _vault(db)
    assert after["education"] == before["education"] and len(after["education"]) == 1


@pytest.mark.asyncio
async def test_a_question_nothing_answered_survives_the_next_import(db):
    await _seed(db, _held())
    await _second_cv(db, Reader([*SILENT, ENGLISH_DEGREE], verdict=_no_english_first))
    old = [c["conflict_id"] for c in _open_disputes(await _vault(db))]
    await _doc(db, Reader([]), work_experience=[{"company": "Neu AG", "role": "Chefin", "start_date": "2022-01"}])
    assert [c["conflict_id"] for c in _open_disputes(await _vault(db))] == old


# ── N-5: the import job's result ───────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "linkedin"])
async def test_the_import_job_result_carries_the_kept_names(db, tmp_path, kind):
    from unittest.mock import AsyncMock, MagicMock, patch

    from sqlalchemy.ext.asyncio import async_sessionmaker

    from applire.models.import_job import CVImportJob
    from applire.services.profile.import_jobs import create_import_job, run_import_job_background
    from applire.storage.local import LocalStorageProvider

    await _seed(db, _held())
    doc = {"personal_info": {"name": "Jana Beispiel"},
           "education": [{"institution": "TU Musterstadt", "degree": EN, "field": "Logistik",
                          "start_date": "2008-10", "end_date": "2014-03"}],
           "work_experience": [{"company": "Cargonaut GmbH", "role": "Leiterin Logistik", "start_date": "2016-01"}],
           "skills": [{"name": "SAP EWM", "category": "technical"}]}
    p = "applire.services.profile."
    name, ctype, source = ("cv.pdf", "application/pdf", None) if kind == "cv" else ("me.json", "application/json", "linkedin")
    job_id = (await create_import_job(db, filename=name, user_id=HARNESS_USER_ID)).id
    with patch(p + "extract_with_fallback", AsyncMock(return_value=doc)), \
            patch(p + "review_and_refine", AsyncMock(side_effect=lambda **kw: kw["draft"])), \
            patch(p + "enrich_skills", AsyncMock(side_effect=lambda q, _: q)), \
            patch(p + "annotate_expected_fields", AsyncMock(return_value=None)), \
            patch("applire.services.cv_parser.extract_text", AsyncMock(return_value="raw cv text")), \
            patch(p + "import_jobs.get_provider", return_value=Reader([])), \
            patch(p + "import_jobs.get_storage", return_value=LocalStorageProvider(str(tmp_path))), \
            patch(p + "import_jobs.get_ocr_extractor", return_value=MagicMock()):
        await run_import_job_background(
            job_id, b'{"firstName": "Jana", "lastName": "Beispiel"}', name, ctype, user_id=HARNESS_USER_ID,
            source=source, session_factory=async_sessionmaker(db.bind, expire_on_commit=False),
        )
    db.expire_all()
    done = await db.get(CVImportJob, job_id)
    assert done.status == "ready", done.error_message
    assert [(n["field"], n["de"], n["en"], n["added"]) for n in done.result["second_names"]] == [("degree", DE, EN, "en")]

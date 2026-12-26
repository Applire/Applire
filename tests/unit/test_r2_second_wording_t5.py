# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING R2-12 (#889) — the second CV's name in the other language is kept without a
question when facts and the small call agree; else the question or a receipt stays."""
from __future__ import annotations

import copy
import json

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    CERT, CERT_DE, CERT_EN, DE, EDU, EN, ENGLISH_DEGREE, JOB, ROLE_DE, ROLE_EN, SILENT, Provider, Reader,
    _card_client, _entry, _held, _known, _mcp, _names, _open_disputes, _second_cv, _seed, _vault, db,
)

# ── kept ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("lang,ops", [("en", SILENT), ("de", _known(CERT_DE))])
async def test_names_the_merge_said_nothing_about_are_kept_and_told(db, lang, ops):
    stored = "de" if lang == "en" else "en"
    await _seed(db, _held(stored))
    provider = Reader(ops, verdict=lambda a, b: (True, stored, lang))
    outcome = await _second_cv(db, provider, lang)
    pj = await _vault(db)
    assert _names(pj, "education", EDU) == {"degree": {"de": DE, "en": EN}}
    assert _names(pj, "work_experience", JOB) == {"role": {"de": ROLE_DE, "en": ROLE_EN}}
    assert _names(pj, "certifications", CERT) == {"name": {"de": CERT_DE, "en": CERT_EN}}
    # the stored value stays, nothing is asked, nothing is reported as missing
    assert _entry(pj, "education", EDU)["degree"] == (DE if stored == "de" else EN)
    assert not _open_disputes(pj) and len(pj["education"]) == len(pj["certifications"]) == 1
    assert outcome.merge_status == "applied" and not outcome.not_applied
    assert {(n.field, n.added, n.came_from) for n in outcome.second_names} == {
        ("role", lang, lang), ("degree", lang, lang), ("name", lang, lang)}

    async with await _card_client(db) as ac:
        summary = (await ac.get("/api/profile/import-summary")).json()
    assert {n["entry_label"] for n in summary["second_names"]} >= {
        _entry(pj, "certifications", CERT)["name"]}
    # told in their own block, counted once
    assert not [f for f in summary["facts"] if "names_by_language" in str(f) or "'de'" in str(f)]
    assert not summary["facts"] and summary["added_total"] == len(summary["second_names"]) == 3


@pytest.mark.asyncio
async def test_a_question_that_is_only_the_name_is_answered_and_its_facts_arrive(db):
    await _seed(db, _held())
    await _second_cv(db, Reader([ENGLISH_DEGREE]))
    pj = await _vault(db)
    assert not _open_disputes(pj)
    entry = _entry(pj, "education", EDU)
    assert entry["names_by_language"]["degree"]["en"] == EN and entry["bullets"] == ENGLISH_DEGREE["bullets"]


@pytest.mark.asyncio
@pytest.mark.parametrize("more", [{"end_date": "2014-09"}, {"grade": "2,0"}])
async def test_a_question_that_also_covers_another_field_stays(db, more):
    await _seed(db, _held(grade="1,3"))
    await _second_cv(db, Reader([{**ENGLISH_DEGREE, **more}]), edu=more)
    pj = await _vault(db)
    assert [c["incoming_value"] for c in _open_disputes(pj) if c["field"] == "degree"] == [EN]
    assert "degree" not in _names(pj, "education", EDU)


# ── not kept ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [
    lambda a, b: (False, "de", "en"), lambda a, b: (True, "de", "de"), lambda a, b: (True, None, "en"),
    lambda a, b: ("yes", "de", "en"), None,
])
async def test_anything_but_a_clear_yes_stores_nothing_and_leaves_a_receipt(db, verdict):
    await _seed(db, _held())
    outcome = await _second_cv(db, Reader(verdict=verdict))
    pj = await _vault(db)
    assert not any(e.get("names_by_language") for s in ("education", "work_experience", "certifications") for e in pj[s])
    said = " | ".join(i.label for i in outcome.not_applied)
    assert EN in said and ROLE_EN in said and CERT_EN in said
    assert all(said.count(x) == 1 for x in (EN, ROLE_EN, CERT_EN))  # each told once
    assert not outcome.second_names


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [lambda a, b: (False, "de", "en"), None])
async def test_the_question_of_the_merge_stays_when_the_call_does_not_say_yes(db, verdict):
    await _seed(db, _held())
    outcome = await _second_cv(db, Reader([ENGLISH_DEGREE], verdict=verdict))
    assert [c["incoming_value"] for c in _open_disputes(await _vault(db))] == [EN]
    assert not [i for i in outcome.not_applied if i.section == "education"]


@pytest.mark.asyncio
@pytest.mark.parametrize("pair,known", [({"de": DE, "en": "Industrial Engineer (Diploma)"}, 1), ({"en": "Dipl. Eng."}, 1)])
async def test_a_recorded_name_never_moves(db, pair, known):
    await _seed(db, _held(names_by_language={"degree": pair}))
    await _second_cv(db, Reader())
    assert _names(await _vault(db), "education", EDU) == {"degree": pair}


@pytest.mark.asyncio
async def test_a_wording_that_says_no_more_is_not_asked_about(db):
    await _seed(db, _held(degree="Master of Science Logistik"))
    provider = Reader()
    await _second_cv(db, provider, edu={"degree": "Master"})
    assert provider.asked and "Master" not in [b for _a, b in provider.asked]


# ── which entry: exactly one, by facts ─────────────────────────────────────

def _pairs(stored: dict, incoming: dict):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.second_wording import matched_entries

    a, b = MasterProfileData.model_validate(stored), MasterProfileData.model_validate(incoming)
    return [(s, e.id) for s, e, _i in matched_entries(a, a, b)]


def _edu(i, **kw):
    return {"id": i, "institution": "TU Musterstadt", "degree": "X", "start_date": "2008-10", "end_date": "2014-03", **kw}


def _job(i, **kw):
    return {"id": i, "company": "Cargonaut GmbH", "role": "X", "start_date": "2016-01", **kw}


def _cert(i, **kw):
    return {"id": i, "name": "X", "issuing_organization": "IHK", "date_obtained": "2020", **kw}


@pytest.mark.parametrize("section,stored,incoming,hit", [
    ("education", [_edu("a")], [_edu("z")], True),
    ("education", [_edu("a")], [_edu("z", start_date=None)], True),
    ("education", [_edu("a")], [_edu("z", start_date="2009-10")], False),
    ("education", [_edu("a")], [_edu("z", start_date=None, end_date=None)], False),
    ("education", [_edu("a")], [_edu("z", institution="Hochschule Nordstadt")], False),
    ("education", [_edu("a"), _edu("b")], [_edu("z")], False),
    ("education", [_edu("a")], [_edu("z"), _edu("y")], False),
    ("work_experience", [_job("a")], [_job("z")], True),
    ("work_experience", [_job("a")], [_job("z", company="Cargonaut")], True),
    ("work_experience", [_job("a")], [_job("z", start_date="2016-02")], False),
    ("work_experience", [_job("a", start_date=None)], [_job("z", start_date=None)], False),
    ("work_experience", [_job("a"), _job("b", role="Y")], [_job("z")], False),
    ("certifications", [_cert("a")], [_cert("z", date_obtained="2020-05")], True),
    ("certifications", [_cert("a")], [_cert("z", date_obtained="2021")], False),
    ("certifications", [_cert("a")], [_cert("z", issuing_organization=None)], False),
    ("certifications", [_cert("a"), _cert("b", name="Y")], [_cert("z")], False),
    ("certifications", [_cert("a", credential_id="K-1", date_obtained=None)],
     [_cert("z", credential_id="k-1", issuing_organization=None)], True),
    ("certifications", [_cert("a", credential_id="K-1")], [_cert("z", credential_id="K-2")], False),
])
def test_the_entry_is_found_by_facts_and_only_when_it_is_the_one(section, stored, incoming, hit):
    assert _pairs({section: stored}, {section: incoming}) == ([(section, "a")] if hit else [])


@pytest.mark.asyncio
async def test_an_entry_the_merge_added_as_its_own_is_left_alone(db):
    await _seed(db, _held())
    second = {**ENGLISH_DEGREE, "institution": "TU Musterstadt", "start_date": "2008-10", "end_date": "2014-03"}
    provider = Reader([second])
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.second_wording import matched_entries

    stored = MasterProfileData.model_validate(_held())
    merged = MasterProfileData.model_validate({**_held(), "education": [*_held()["education"], _edu("new", degree=EN)]})
    incoming = MasterProfileData.model_validate({"education": [_edu("z", degree=EN)]})
    assert matched_entries(stored, merged, incoming) == [] and provider.asked == []


# ── swap, remove, undo ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_remove_takes_the_wording_and_its_alias_and_the_next_import_does_not_add_it(db):
    await _seed(db, _held())
    await _second_cv(db, Reader())
    async with await _card_client(db) as ac:
        body = {"section": "education", "entry_id": EDU, "field": "degree"}
        assert (await ac.post("/api/profile/names/remove", json=body)).status_code == 200
        assert (await ac.post("/api/profile/names/remove", json=body)).status_code == 404
        fields = {n["field"] for n in (await ac.get("/api/profile/import-summary")).json()["second_names"]}
    assert fields == {"role", "name"}
    entry = _entry(await _vault(db), "education", EDU)
    assert entry["degree"] == DE and not entry.get("names_by_language") and EN not in entry.get("degree_aliases", [])

    provider = Reader()
    outcome = await _second_cv(db, provider)
    # the merge step's own "nothing to add" receipt may stay; no loss is reported
    assert EN not in [b for _a, b in provider.asked]
    assert outcome.merge_status == "applied" and outcome.not_applied_loss_count == 0
    assert "degree" not in _names(await _vault(db), "education", EDU)


@pytest.mark.asyncio
async def test_a_removed_name_leaves_no_alias_and_the_merge_does_not_bring_it_back_as_one(db):
    """`match_existing` records the document's name as an alias, and the writer could
    still print a name that stands there."""
    ops = [*SILENT, {"op": "match_existing", "target": JOB, "incoming": ROLE_EN, "existing": ROLE_DE}]
    await _seed(db, _held())
    await _second_cv(db, Reader(ops))
    assert ROLE_EN in _entry(await _vault(db), "work_experience", JOB)["role_aliases"]
    async with await _card_client(db) as ac:
        body = {"section": "work_experience", "entry_id": JOB, "field": "role"}
        assert (await ac.post("/api/profile/names/remove", json=body)).status_code == 200
    assert ROLE_EN not in json.dumps(_entry(await _vault(db), "work_experience", JOB))
    await _second_cv(db, Reader(ops))
    assert ROLE_EN not in json.dumps(_entry(await _vault(db), "work_experience", JOB))


@pytest.mark.asyncio
async def test_a_removed_employer_name_does_not_return_through_a_targeted_upsert(db):
    from applire.schemas.profile import FieldChange, MasterProfileData, ProfileMetadata
    from applire.services.profile.reconcile.alias_writer import record_bound_aliases
    from applire.services.profile.reconcile.ops import UpsertWork
    from applire.services.profile.reconcile.second_wording import REMOVED

    pj = _held()
    merged = MasterProfileData.model_validate(pj)
    incoming = MasterProfileData.model_validate({"work_experience": [_job("z", company="Cargonaut Ltd.", role=ROLE_DE)]})
    op = UpsertWork(ref="n1", target=JOB, company="Cargonaut Ltd.", role=ROLE_DE)
    record_bound_aliases(incoming, merged, [op], [], [])
    assert merged.work_experience[0].company_aliases == ["Cargonaut Ltd."]

    merged.work_experience[0].company_aliases = []
    merged.metadata = ProfileMetadata(enrichment_history=[_removal(
        FieldChange(section="work_experience", field="company", action="removed", rationale_key=REMOVED, entity_id=JOB,
                    old_value={"de": "Cargonaut GmbH", "en": "Cargonaut Ltd."}))])
    record_bound_aliases(incoming, merged, [op], [], [])
    assert merged.work_experience[0].company_aliases == []

    # the no was about the employer, not about any other field of the entry
    merged.metadata.enrichment_history[0].changes[0].field = "role"
    record_bound_aliases(incoming, merged, [op], [], [])
    assert merged.work_experience[0].company_aliases == ["Cargonaut Ltd."]


def _removal(change):
    from datetime import datetime, timezone

    from applire.schemas.profile import EnrichmentRecord

    return EnrichmentRecord(id="r", timestamp=datetime.now(timezone.utc), source="manual_edit", changes=[change])


@pytest.mark.asyncio
async def test_a_name_the_person_cleared_in_the_editor_stays_away_too(db):
    await _seed(db, _held())
    await _second_cv(db, Reader())
    rows = copy.deepcopy((await _vault(db))["certifications"])
    rows[0]["names_by_language"] = {}
    await _mcp("update_profile", {"section": "certifications", "data": rows}, db, Provider())
    await _second_cv(db, Reader())
    assert _names(await _vault(db), "certifications", CERT) == {}


@pytest.mark.asyncio
async def test_swap_shows_in_the_summary_and_undo_takes_the_import_back(db):
    await _seed(db, _held())
    before = {s: (await _vault(db))[s] for s in ("education", "work_experience", "certifications")}
    await _second_cv(db, Reader())
    async with await _card_client(db) as ac:
        body = {"section": "education", "entry_id": EDU, "field": "degree"}
        assert (await ac.post("/api/profile/names/swap", json=body)).status_code == 200
        degree = next(n for n in (await ac.get("/api/profile/import-summary")).json()["second_names"]
                      if n["field"] == "degree")
    assert (degree["de"], degree["en"], degree["added"], degree["came_from"]) == (EN, DE, "de", "en")
    assert (await _mcp("undo_last_merge", {}, db, Provider()))["restored"] is True
    after = await _vault(db)
    assert not any(e.get("names_by_language") for s in before for e in after[s])


# ── the agent's doors ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_import_cv_names_the_new_wording_and_no_stored_label(db):
    from datetime import datetime, timezone
    from unittest.mock import AsyncMock, patch
    import uuid

    from applire.schemas.profile import MasterProfileData, ProfileImportResponse, StagedResolveResponse

    await _seed(db, _held())
    outcome = await _second_cv(db, Reader())
    now = datetime.now(timezone.utc)
    response = ProfileImportResponse(
        id=uuid.uuid4(), profile=MasterProfileData.model_validate(await _vault(db)), completeness=0.5,
        created_at=now, updated_at=now, merge_status="applied",
    )
    with patch("applire.mcp.server.profile_svc.import_from_text", AsyncMock(return_value=response)), \
            patch("applire.mcp.server.get_storage"):
        out = await _mcp("import_cv", {"text": "CV"}, db, Provider())
    want = [{"section": "work_experience", "field": "role", "wording": ROLE_EN, "language": "en"},
            {"section": "education", "field": "degree", "wording": EN, "language": "en"},
            {"section": "certifications", "field": "name", "wording": CERT_EN, "language": "en"}]
    assert out["second_names"] == want
    blob = json.dumps(out, ensure_ascii=False)
    assert not [s for s in (ROLE_DE, DE, CERT_DE) if s in blob]

    staged = uuid.uuid4()
    result = StagedResolveResponse(staged_id=staged, action="merge", second_names=outcome.second_names)
    with patch("applire.mcp.server.profile_svc.resolve_staged_extraction", AsyncMock(return_value=result)), \
            patch("applire.mcp.server._owned", AsyncMock()):
        out = await _mcp("resolve_held_merge", {"staged_id": str(staged), "decision": "merge"}, db, Provider())
    assert out["second_names"] == want


@pytest.mark.asyncio
async def test_a_long_import_split_into_parts_keeps_them_too(db, monkeypatch):
    from applire.exceptions import LLMTruncatedError
    from applire.services.profile.reconcile import import_bridge

    real, seen = import_bridge.reconcile, []

    async def first_truncates(*a, **k):
        seen.append(1)
        if len(seen) == 1:
            raise LLMTruncatedError("cut")
        return await real(*a, **k)

    monkeypatch.setattr(import_bridge, "reconcile", first_truncates)
    await _seed(db, _held())
    await _second_cv(db, Reader())
    assert _names(await _vault(db), "education", EDU) == {"degree": {"de": DE, "en": EN}} and len(seen) > 1


# ── a receipt belongs to its entry ─────────────────────────────────────────

def test_receipts_are_compared_per_entry_never_by_the_wording_alone():
    from applire.schemas.profile import FieldChange, ImportNotApplied, MasterProfileData
    from applire.services.profile.reconcile import second_wording as sw
    from applire.services.profile.reconcile.op_receipt import entry_label, receipt

    profile = MasterProfileData.model_validate({
        "work_experience": [_job("a", role=ROLE_DE), _job("b", role=ROLE_DE, company="Nordlicht AG")]})
    a, b = profile.work_experience
    lost = [receipt("work_experience", entry_label("work_experience", e), f"role = {ROLE_EN}", "field_populated")
            for e in (a, b)]
    kept = [FieldChange(section="work_experience", field="role", action="updated", old_value=ROLE_DE,
                        new_value={"de": ROLE_DE, "en": ROLE_EN}, rationale_key=sw.KEPT, entity_id="a")]
    assert sw.drop_taken(lost, kept, profile) == [lost[1]]

    def unkept(entry, field="role", section="work_experience", source=None):
        w = sw.Wording(section, entry, field, ROLE_EN, source or entry)
        return receipt(section, entry_label(section, entry), ROLE_EN, "field_populated"), w

    one, two = unkept(a), unkept(b)
    assert sw.not_said([one, two], [lost[0]], []) == [two[0]]

    degree = MasterProfileData.model_validate({"education": [_edu("e", degree="Master")]}).education[0]
    listed = [ImportNotApplied(section="education", label="TU Musterstadt / Master", reason="no_op_carried_entry")]
    named, subject = unkept(degree, "degree", "education"), unkept(degree, "field", "education")
    # the listed label names the degree, not the subject
    assert sw.not_said([named, subject], [], listed) == [subject[0]]

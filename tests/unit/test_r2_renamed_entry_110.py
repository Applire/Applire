# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-110 (am. 2026-12-26) — a changed name takes the wordings recorded for the old
one with it, at every door. Only a new wording or the person's "keep" stays."""
from __future__ import annotations

import copy

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401
from tests.support.r2_profile_doors import (  # noqa: F401
    DE, EDU, EN, JOB, Provider, _card_client, _entry, _import, _mcp, _open_disputes, _profile, _seed, _vault, db,
)

CERT = "74444444-4444-4444-8444-444444444444"
OLD, OLD_EN, NEW = "Gefahrgutbeauftragte", "Dangerous Goods Safety Adviser", "Ersthelfer"


def _held(pair=None) -> dict:
    return _profile(certifications=[
        {"id": CERT, "name": OLD, "issuing_organization": "IHK", "names_by_language": {"name": pair or {"en": OLD_EN}}}])


async def _save(db, door, change, section="certifications", drop=()):
    rows = copy.deepcopy((await _vault(db))[section])
    rows[0].update(change)
    for key in drop:
        del rows[0][key]
    if door == "agent":
        await _mcp("update_profile", {"section": section, "data": rows}, db, Provider())
    else:
        async with await _card_client(db) as ac:
            out = await ac.patch(f"/api/profile/{section}", json=rows)
        assert out.status_code == 200, out.text
    return (await _vault(db))[section][0]


def _names(entry) -> dict:
    return entry.get("names_by_language") or {}


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["page", "agent"])
@pytest.mark.parametrize("lang,pair", [
    ("en", {"en": OLD_EN}), ("de", {"de": "Gefahrgutbeauftragte (IHK)"}), ("both", {"de": OLD, "en": OLD_EN})])
@pytest.mark.parametrize("payload", ["repeats_it", "leaves_it_out"])
async def test_a_renamed_certificate_loses_the_old_wording_in_documents_and_checks(db, door, lang, pair, payload):
    from applire.services.oracle.matchers.vault import build_vault_index
    from applire.services.profile.names import for_document

    await _seed(db, _held(pair))
    cert = await _save(db, door, {"name": NEW}, drop=["names_by_language"] if payload == "leaves_it_out" else [])
    assert cert["name"] == NEW and _names(cert) == {}
    pj = await _vault(db)
    for doc in ("de", "en"):
        assert for_document(pj, doc)["certifications"][0]["name"] == NEW
    index = str(build_vault_index(pj))
    assert NEW in index and not any(w in index for w in pair.values())
    last = pj["metadata"]["enrichment_history"][-1]["changes"]
    assert [c["old_value"] for c in last if c["rationale_key"] == "names_wording_removed"] == list(pair.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["page", "agent"])
@pytest.mark.parametrize("change,want", [
    ({"names_by_language": {"name": {"en": "First Aider"}}}, {"en": "First Aider"}),
    ({"names_by_language": {"name": {"de": OLD, "en": "First Aider"}}}, {"en": "First Aider"}),
    ({"keep_names": ["name"]}, {"de": NEW, "en": OLD_EN}),
])
async def test_a_new_wording_or_the_persons_keep_stays(db, door, change, want):
    await _seed(db, _held({"de": OLD, "en": OLD_EN}))
    cert = await _save(db, door, {"name": NEW, **change})
    assert _names(cert) == {"name": want} and "keep_names" not in cert


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["gefahrgutbeauftragte", "Gefahrgut-Beauftragte", "Gefahrgut Beauftragte", OLD_EN])
async def test_another_spelling_or_the_recorded_wording_itself_is_no_rename(db, name):
    await _seed(db, _held({"en": OLD_EN}))
    assert _names(await _save(db, "page", {"name": name})) == {"name": {"en": OLD_EN}}


@pytest.mark.asyncio
async def test_a_respelled_name_is_what_the_german_document_prints(db):
    await _seed(db, _held({"de": OLD, "en": OLD_EN}))
    assert _names(await _save(db, "page", {"name": "Gefahrgut-Beauftragte"})) == {
        "name": {"de": "Gefahrgut-Beauftragte", "en": OLD_EN}}


@pytest.mark.asyncio
async def test_a_renamed_entry_sent_without_its_id_does_not_carry_the_old_wording_over(db):
    await _seed(db, _held())
    assert _names(await _save(db, "agent", {"name": NEW}, drop=["id"])) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("section,field,pair", [
    ("certifications", "issuing_organization", {"en": "Chamber of Commerce"}),
    ("education", "degree", {"en": EN}), ("education", "field", {"en": "Logistics"}),
    ("education", "institution", {"en": "Sample City University"}),
    ("work_experience", "role", {"en": "Head of Logistics"}), ("work_experience", "company", {"en": "Cargonaut Ltd"}),
    ("volunteer_activities", "role", {"en": "Treasurer"}), ("volunteer_activities", "organization", {"en": "Food Bank"}),
    ("projects", "name", {"en": "New Warehouse"}), ("projects", "role", {"en": "Lead"}),
])
async def test_every_name_field_and_the_alias_its_wording_left(db, section, field, pair):
    from applire.services.profile.reconcile.aliases import ALIAS_FIELDS

    p = _profile(certifications=[{"id": CERT, "name": OLD, "issuing_organization": "IHK"}],
                 volunteer_activities=[{"id": "v1", "organization": "Tafel", "role": "Kassenwart"}],
                 projects=[{"id": "p1", "name": "Neues Lager", "role": "Leitung"}])
    alias = ALIAS_FIELDS.get(section, {}).get(field)
    p[section][0]["names_by_language"] = {field: pair}
    if alias:
        p[section][0][alias] = [*pair.values(), "Anderer Name"]
    await _seed(db, p)
    entry = await _save(db, "agent", {field: "Etwas ganz anderes"}, section)
    assert entry[field] == "Etwas ganz anderes" and _names(entry) == {}
    if alias:
        assert entry[alias] == ["Anderer Name"]


@pytest.mark.asyncio
async def test_a_merge_that_changes_the_name_and_its_undo(db):
    await _seed(db, _held())
    from applire.services.profile import resolve_conflict
    from tests.support.profile_factory import HARNESS_USER_ID

    await _import(db, Provider([{"op": "flag_conflict", "target": CERT, "field": "name", "existing": OLD, "incoming": NEW}]))
    (c,) = _open_disputes(await _vault(db))  # an import never renames: it asks
    await resolve_conflict(c["conflict_id"], "incoming", None, db, user_id=HARNESS_USER_ID)
    cert = (await _vault(db))["certifications"][0]
    assert cert["name"] == NEW and _names(cert) == {}
    assert (await _mcp("undo_last_merge", {}, db, Provider()))["restored"] is True
    cert = (await _vault(db))["certifications"][0]
    assert cert["name"] == OLD and _names(cert) == {"name": {"en": OLD_EN}}


@pytest.mark.asyncio
@pytest.mark.parametrize("incoming,want", [("Meister Lagerlogistik", {}), (EN, {"degree": {"en": EN}})])
async def test_a_resolved_dispute(db, incoming, want):
    from applire.services.profile import resolve_conflict
    from tests.support.profile_factory import HARNESS_USER_ID

    p = _profile()
    p["education"][0]["names_by_language"] = {"degree": {"en": EN}}
    p["metadata"] = {"pending_conflicts": [{
        "conflict_id": "c", "section": "education", "field": "degree", "entity_id": EDU,
        "existing_value": DE, "incoming_value": incoming, "source": "cv_upload"}]}
    await _seed(db, p)
    await resolve_conflict("c", "incoming", None, db, user_id=HARNESS_USER_ID)
    entry = _entry(await _vault(db), "education", EDU)
    assert entry["degree"] == incoming and _names(entry) == want


def test_a_merge_op_cannot_rename_so_the_wording_stays():
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import SetField

    act = SetField(target=CERT, field="name", value=NEW)
    cert = apply_ops(MasterProfileData.model_validate(_held()), [act], "cv_upload").profile.certifications[0]
    assert cert.name == OLD and cert.names_by_language == {"name": {"en": OLD_EN}}

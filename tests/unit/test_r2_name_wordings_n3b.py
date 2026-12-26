# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING N-3b (ADR-110 am. 2026-12-26) — ``SetNameWordings``: the person's own wording
of a name for each language, as one op of a batch."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from applire.schemas.profile import MasterProfileData
from applire.services.profile.reconcile.apply import apply_ops
from applire.services.profile.reconcile.ops import ReplaceSection, SetNameWordings
from applire.services.profile.reconcile.second_wording import open_wordings, refused_wording
from tests.support.r2_profile_doors import DE, EDU, EN, _profile

BETTER = "Diploma in Industrial Engineering"


def _degree(**over) -> dict:
    pj = _profile()
    pj["education"][0].update({"names_by_language": {"degree": {"de": DE, "en": EN}}, "degree_aliases": [EN, "Dipl.-Ing."], **over})
    return pj


def _apply(pj, *ops):
    return apply_ops(MasterProfileData.model_validate(pj), list(ops), "manual_edit")


def _set(pair, section="education", entry=EDU, field="degree"):
    return SetNameWordings(section=section, entry_id=entry, field=field, pair=pair)


def test_one_wording_is_corrected_and_the_other_stays():
    out = _apply(_degree(), _set({"de": DE, "en": BETTER}))
    e = out.profile.education[0]
    assert (e.degree, e.names_by_language["degree"]) == (DE, {"de": DE, "en": BETTER})
    assert e.degree_aliases == ["Dipl.-Ing.", BETTER], "the replaced wording leaves no alias"
    (change,) = out.changes
    assert (change.rationale_key, change.entity_id) == ("names_set", EDU)
    assert (change.old_value, change.new_value) == ({"de": DE, "en": EN}, {"de": DE, "en": BETTER})


def test_the_name_and_its_wording_change_together_in_one_batch():
    rows = [{**_degree()["education"][0], "degree": "Diplom-Ingenieurin"}]
    out = _apply(_degree(), ReplaceSection(section="education", value=rows), _set({"de": "Diplom-Ingenieurin", "en": EN}))
    e = out.profile.education[0]
    assert (e.degree, e.names_by_language["degree"]) == ("Diplom-Ingenieurin", {"de": "Diplom-Ingenieurin", "en": EN})
    assert not [c for c in out.changes if c.rationale_key in ("names_removed", "names_wording_removed")]


def test_undo_brings_lost_wordings_and_their_alias_back():
    old = _degree()
    rows = [{**old["education"][0], "degree": "MBA"}]
    gone = _apply(old, ReplaceSection(section="education", value=rows)).profile
    assert gone.education[0].names_by_language == {} and EN not in gone.education[0].degree_aliases
    back = _apply(
        gone.model_dump(mode="json"), ReplaceSection(section="education", value=[{**rows[0], "degree": DE}]),
        SetNameWordings(section="education", entry_id=EDU, field="degree", pair={"de": DE, "en": EN}, aliases=[EN]),
    ).profile.education[0]
    assert (back.degree, back.names_by_language["degree"]) == (DE, {"de": DE, "en": EN})
    assert sorted(back.degree_aliases) == sorted([EN, "Dipl.-Ing."])


def test_setting_what_is_recorded_changes_nothing():
    out = _apply(_degree(), _set({"de": DE, "en": EN}))
    assert out.changes == [] and out.profile.education[0].degree_aliases == [EN, "Dipl.-Ing."]


def test_a_corrected_wording_is_not_one_the_person_removed():
    """``refused_wording`` reads ``names_removed`` at the next import."""
    out = _apply(_degree(), _set({"de": DE, "en": BETTER}))
    profile = out.profile
    from datetime import datetime, timezone

    from applire.schemas.profile import EnrichmentRecord, ProfileMetadata

    profile.metadata = profile.metadata or ProfileMetadata()
    profile.metadata.enrichment_history.append(
        EnrichmentRecord(timestamp=datetime.now(timezone.utc), source="manual_edit", changes=out.changes))
    assert not refused_wording(profile, EDU, "degree", EN) and not refused_wording(profile, EDU, "degree", BETTER)
    # the control: a wording that is only taken away is refused
    taken = _apply(_degree(), ReplaceSection(section="education", value=[{**_degree()["education"][0], "names_by_language": {}}]))
    assert [c.rationale_key for c in taken.changes if c.rationale_key] .count("names_removed") == 1


@pytest.mark.asyncio
async def test_a_later_import_with_the_old_wording_never_replaces_the_persons(monkeypatch):
    from applire.services.profile import decisions
    from applire.services.profile.reconcile.second_wording import keep_second_wordings

    existing = _apply(_degree(), _set({"de": DE, "en": BETTER})).profile
    incoming = MasterProfileData.model_validate({"education": [
        {"institution": "TU Musterstadt", "degree": EN, "start_date": "2008-10", "end_date": "2014-03"}]})
    applied = _apply(existing.model_dump(mode="json"))
    assert [w.incoming for w in open_wordings(existing, applied.profile, incoming)] == [EN], "the import does offer it"

    async def same(_provider, pairs):
        return {i: {"same": True, "a": "de", "b": "en"} for i in range(len(pairs))}

    monkeypatch.setattr(decisions, "judge_second_wordings", same)
    await keep_second_wordings(existing, incoming, applied, object(), "cv_upload")
    assert applied.profile.education[0].names_by_language["degree"] == {"de": DE, "en": BETTER}


@pytest.mark.parametrize("over", [
    {"pair": {"en": EN}}, {"pair": {"de": DE, "en": "  "}}, {"pair": {}}, {"pair": {"de": DE, "fr": "Diplôme"}},
    {"pair": {"de": DE, "en": EN, "fr": "x"}}, {"pair": {"de": "MBA", "en": "mba "}},
    {"field": "start_date"}, {"field": "bullets"}, {"section": "skills", "field": "name"}, {"section": "nowhere"},
    {"pair": {"en": EN}, "aliases": ["Another degree"]},
])
def test_only_a_german_and_an_english_wording_of_a_name(over):
    good = {"section": "education", "entry_id": EDU, "field": "degree", "pair": {"de": DE, "en": EN}}
    SetNameWordings(**good)
    with pytest.raises(ValidationError):
        SetNameWordings(**{**good, **over})


def test_aliases_alone_come_back_with_a_receipt_and_never_another_entrys_name():
    pj = _degree(degree_aliases=[], names_by_language={})
    pj["education"].append({"institution": "FH Beispiel", "degree": "MBA"})
    op = SetNameWordings(section="education", entry_id=EDU, field="degree", aliases=["Dipl.-Ing.", "MBA"])
    out = _apply(pj, op)
    assert out.profile.education[0].degree_aliases == ["Dipl.-Ing."]
    (change,) = out.changes
    assert (change.field, change.rationale_key, change.new_value) == ("degree_aliases", "names_back", ["Dipl.-Ing."])


def test_aliases_alone_do_not_hold_the_old_names_wordings():
    rows = [{**_degree()["education"][0], "degree": "MBA"}]
    op = SetNameWordings(section="education", entry_id=EDU, field="degree", aliases=["Master"])
    e = _apply(_degree(), ReplaceSection(section="education", value=rows), op).profile.education[0]
    assert e.names_by_language == {} and "Master" in e.degree_aliases


def test_an_unknown_entry_changes_nothing():
    out = _apply(_degree(), _set({"de": DE, "en": BETTER}, entry="gone"))
    assert out.changes == [] and out.profile.education[0].names_by_language["degree"]["en"] == EN


def test_a_model_reply_can_never_carry_it():
    from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT
    from applire.services.profile.reconcile import engine

    raw = [{"op": "set_name_wordings", "section": "education", "entry_id": EDU, "field": "degree", "pair": {"de": DE, "en": EN}}]
    rejected: list[str] = []
    assert engine._parse_ops(raw, rejected=rejected) == [] and len(rejected) == 1
    from applire.services.profile.reconcile import ops

    assert SetNameWordings in ops._ADAPTER_ONLY and SetNameWordings not in ops._MODEL_EMITTABLE
    assert "set_name_wordings" not in RECONCILE_SYSTEM_PROMPT


@pytest.mark.parametrize("language", ["de", "en"])
def test_the_history_says_it_in_words(language):
    text = (Path(__file__).parents[2] / f"frontend/messages/{language}.json").read_text(encoding="utf-8")
    assert '"names_set":' in text and '"names_back":' in text and json.loads(text)

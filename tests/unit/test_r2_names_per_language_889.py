# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-110 (#889) — "the same, just in two languages" for names, titles and degrees.

Driven at the doors: the import's real writer, the review session (REST service and
MCP tool), the swap route, the section PATCH; the documents through the view every
writer reads."""
from __future__ import annotations

import copy
import json
from unittest.mock import MagicMock

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    DE, EDU, EN, ENGLISH_DEGREE, JOB, Provider, _entry, _import, _mcp, _open_disputes, _profile, _seed, _vault, db,
)


async def _asked(db, provider=None):
    """The vault with the degree question open."""
    await _seed(db, _profile())
    provider = provider or Provider([ENGLISH_DEGREE])
    await _import(db, provider)
    return provider


# ── the question ───────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_two_degree_texts_at_one_school_are_one_question_with_language_tags(db):
    provider = await _asked(db)
    pj = await _vault(db)
    (c,) = _open_disputes(pj)
    assert (c["section"], c["field"], c["entity_id"], c["existing_value"], c["incoming_value"]) == (
        "education", "degree", EDU, DE, EN)
    assert c["languages"] == {"existing": "de", "incoming": "en"}
    assert len(pj["education"]) == 1 and pj["education"][0]["degree"] == DE
    # nothing is stored as "the same" before the person says so
    assert "names_by_language" not in pj["education"][0]
    assert provider.calls.count("names") == 1


def test_the_answer_is_offered_for_names_only_never_for_dates_or_figures():
    from applire.services.profile.decisions import conflict_shape

    def outcomes(section, field):
        return conflict_shape(section, field, "x")[1]

    for section, field in [("education", "degree"), ("education", "field"), ("work_experience", "role"),
                           ("work_experience", "company"), ("certifications", "name"), ("projects", "name")]:
        assert outcomes(section, field)[0] == "same_two_languages", (section, field)
    for section, field in [("education", "start_date"), ("education", "grade"), ("work_experience", "end_date"),
                           ("work_experience", "team_size"), ("work_experience", "budget_managed"),
                           ("languages", "level"), ("certifications", "date_obtained"),
                           ("work_experience", "responsibilities"), ("personal_info", "email")]:
        assert "same_two_languages" not in outcomes(section, field), (section, field)


# ── the answer, at both doors ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_agent_answers_same_then_swaps_then_undoes(db):
    provider = await _asked(db)
    started = await _mcp("run_interview", {}, db, provider)
    cc = started["current_conflict"]
    assert cc["outcomes"] == ["same_two_languages", "keep_current", "take_new", "keep_both"]
    assert (cc["existing_language"], cc["incoming_language"]) == ("de", "en")

    turn = await _mcp("send_message", {"session_id": started["session_id"], "outcome": "same_two_languages"}, db, provider)
    assert turn["interpreted"]["outcome"] == "same_two_languages"
    assert turn["interpreted"]["saved_names"] == {
        "section": "education", "entry_id": EDU, "field": "degree", "de": DE, "en": EN,
        "other": None, "other_kept": False}
    pj = await _vault(db)
    entry = _entry(pj, "education", EDU)
    assert entry["names_by_language"] == {"degree": {"de": DE, "en": EN}} and entry["degree"] == DE
    # the second document's own facts came along with the answer
    assert entry["bullets"] == ["Semester abroad in Gothenburg"]
    assert not _open_disputes(pj) and len(pj["education"]) == 1

    swapped = await _mcp("swap_name_languages", {"section": "education", "entry_id": EDU, "field": "degree"}, db, provider)
    assert (swapped["de"], swapped["en"]) == (EN, DE)
    assert _entry(await _vault(db), "education", EDU)["names_by_language"] == {"degree": {"de": EN, "en": DE}}

    assert (await _mcp("undo_last_merge", {}, db, provider))["restored"] is True
    pj = await _vault(db)
    assert "names_by_language" not in _entry(pj, "education", EDU)
    assert [c["incoming_value"] for c in _open_disputes(pj)] == [EN]


@pytest.mark.asyncio
async def test_an_outcome_the_question_does_not_offer_is_refused_and_writes_nothing(db):
    from mcp.server.fastmcp.exceptions import ToolError

    await _seed(db, _profile())
    grade = {**ENGLISH_DEGREE, "degree": DE, "bullets": [], "end_date": "2015-03"}
    provider = Provider([grade])
    await _import(db, provider, grade)
    started = await _mcp("run_interview", {}, db, provider)
    assert "same_two_languages" not in started["current_conflict"]["outcomes"]
    before = await _vault(db)
    with pytest.raises(ToolError):
        await _mcp("send_message", {"session_id": started["session_id"], "outcome": "same_two_languages"}, db, provider)
    assert (await _vault(db))["education"] == before["education"]


@pytest.mark.asyncio
@pytest.mark.parametrize("resolution,degrees", [
    ("existing", [DE]), ("incoming", [EN]), ("both", [DE, EN]), ("same_two_languages", [DE]),
])
async def test_the_four_answers_over_rest(db, resolution, degrees):
    from applire.services.profile import resolve_conflict

    provider = await _asked(db)
    (c,) = _open_disputes(await _vault(db))
    await resolve_conflict(c["conflict_id"], resolution, None, db, user_id=HARNESS_USER_ID)
    pj = await _vault(db)
    assert [e["degree"] for e in pj["education"]] == degrees and not _open_disputes(pj)
    assert ("names_by_language" in pj["education"][0]) is (resolution == "same_two_languages")
    if resolution == "both":
        assert pj["education"][1]["end_date"] == "2014-03"
        assert pj["education"][1]["bullets"] == ["Semester abroad in Gothenburg"]
    assert provider.calls.count("names") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("again", [ENGLISH_DEGREE, {**ENGLISH_DEGREE, "degree": DE}])
async def test_the_same_cv_again_asks_nothing(db, again):
    from applire.services.profile import resolve_conflict

    provider = await _asked(db)
    (c,) = _open_disputes(await _vault(db))
    await resolve_conflict(c["conflict_id"], "same_two_languages", None, db, user_id=HARNESS_USER_ID)
    before = (await _vault(db))["education"]
    await _import(db, Provider([again]), again)
    pj = await _vault(db)
    assert pj["education"] == before and not _open_disputes(pj)
    assert not [p for p in pj["metadata"].get("pending_confirmations") or [] if not p.get("resolved")]
    # and once more through a model that raises the dispute itself
    flag = {"op": "flag_conflict", "target": EDU, "field": "degree", "existing": DE, "incoming": EN}
    await _import(db, Provider([flag]), ENGLISH_DEGREE)
    assert not _open_disputes(await _vault(db))
    assert provider.calls.count("names") == 1


def test_a_model_can_never_answer_same_itself():
    """The wrong "same" case: a reconcile reply that carries the op or the mapping."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile import engine
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import UpsertEducation

    raw = [
        {"op": "resolve_field", "conflict_id": "c", "section": "education", "field": "degree", "resolution": "same"},
        {"op": "swap_name_languages", "section": "education", "entry_id": EDU, "field": "degree"},
        {"op": "record_language_hints", "read": [], "hints": []},
    ]
    rejected: list[str] = []
    parsed = engine._parse_ops(raw, rejected=rejected)
    assert parsed == [] and len(rejected) == 3
    op = UpsertEducation.model_validate({**ENGLISH_DEGREE, "names_by_language": {"degree": {"de": DE, "en": EN}}})
    out = apply_ops(MasterProfileData.model_validate(_profile()), [op], "cv_upload")
    assert out.profile.education[0].names_by_language == {} and len(out.conflicts) == 1


# ── the section door ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_section_save_keeps_the_mapping_and_cannot_invent_one(db):
    from applire.services.profile import patch_profile_section

    pair = {"degree": {"de": DE, "en": EN}}
    held = _profile()
    held["education"][0]["names_by_language"] = pair
    await _seed(db, held)

    async def save(section, change):
        rows = copy.deepcopy((await _vault(db))[section])
        rows[0].update(change)
        for k in [k for k, v in rows[0].items() if v is ...]:
            del rows[0][k]
        await patch_profile_section(section, rows, db, user_id=HARNESS_USER_ID, provider=Provider())
        return (await _vault(db))[section][0]

    # an editor that does not know the key
    assert (await save("education", {"names_by_language": ..., "grade": "1,3"}))["names_by_language"] == pair
    # a payload that writes another pair
    assert (await save("education", {"names_by_language": {"degree": {"de": DE, "en": "PhD"}}}))["names_by_language"] == pair
    # a rename makes the pair stale
    assert "names_by_language" not in await save("education", {"degree": "M.Sc."})
    # a role never gets one through this door
    assert "names_by_language" not in await save("work_experience", {"names_by_language": {"role": {"de": "a", "en": "b"}}})
    # a certificate's English name is entered here (#894 reads it), and taken away here
    cert = await save("certifications", {"names_by_language": {"name": {"en": "Occupational Safety Specialist"}}})
    assert cert["names_by_language"] == {"name": {"en": "Occupational Safety Specialist"}}
    assert "names_by_language" not in await save("certifications", {"names_by_language": {}})


# ── documents ──────────────────────────────────────────────────────────────


def _mapped() -> dict:
    p = _profile()
    p["education"][0].update(names_by_language={"degree": {"de": DE, "en": EN}, "field": {"de": "Logistik", "en": "Logistics"}}, degree_aliases=[EN])
    p["work_experience"][0].update(
        names_by_language={"role": {"de": "Leiterin Logistik", "en": "Head of Logistics"}}, role_aliases=["Head of Logistics"])
    p["certifications"][0]["names_by_language"] = {"name": {"en": "Occupational Safety Specialist"}}
    return p


def test_each_document_language_reads_its_own_wording():
    from applire.services.profile.names import for_document
    from applire.services.prompt_view import prompt_profile_view

    src = _mapped()
    kept = copy.deepcopy(src)
    for lang, degree, role, cert in [
        ("de", DE, "Leiterin Logistik", "Fachkraft für Arbeitssicherheit"),
        ("en", EN, "Head of Logistics", "Occupational Safety Specialist"),
    ]:
        view = for_document(src, lang)
        assert (view["education"][0]["degree"], view["work_experience"][0]["role"],
                view["certifications"][0]["name"]) == (degree, role, cert)
        # ONE recorded name: the other wording is no choice for the writer
        assert view["education"][0]["degree_aliases"] == [] and view["work_experience"][0]["role_aliases"] == []
        assert "names_by_language" not in json.dumps(view)
        # the view's own marker reaches no prompt
        assert "wordings_for_document" not in json.dumps(prompt_profile_view(view))
    assert src == kept
    plain = _profile()
    assert for_document(plain, "en") == plain


@pytest.mark.parametrize("lang,degree,role", [("de", DE, "Leiterin Logistik"), ("en", EN, "Head of Logistics")])
def test_the_composed_cv_prints_the_wording_of_its_language_whatever_the_model_wrote(lang, degree, role):
    from applire.services.cv_v2 import compose_v2
    from applire.services.profile.names import for_document

    pj = for_document(_mapped(), lang)
    prose = {"summary": "s", "skills": [],
             "work": [{"id": JOB, "role": "Leiterin Logistik", "company": "Cargonaut GmbH", "bullets": ["b"]}],
             "education": [{"id": EDU, "degree": DE, "institution": "TU Musterstadt", "field": "Logistik"}]}
    cv = compose_v2(prose, pj, document_language=lang)
    assert (cv.education[0].degree, cv.work_history[0].role) == (degree, role)
    assert cv.education[0].field == {"de": "Logistik", "en": "Logistics"}[lang]


def test_both_wordings_are_backed_for_the_document_checks():
    from applire.prompts.statement_check import render_statement_check_profile
    from applire.services.oracle.matchers.vault import build_vault_index

    index = build_vault_index(_mapped())
    names = {n for _loc, n in index.credential_entries}
    assert {DE, EN, "Occupational Safety Specialist"} <= names
    assert EN in render_statement_check_profile(_mapped())


# ── existing profiles ──────────────────────────────────────────────────────


def test_a_profile_from_before_is_stored_byte_for_byte_as_it_was():
    from applire.schemas.profile import MasterProfileData

    dumped = MasterProfileData.model_validate(_profile()).model_dump(mode="json")
    text = json.dumps(dumped)
    for key in ("names_by_language", '"bullets"', '"languages": {', "incoming_entry"):
        assert key not in text, key


@pytest.mark.asyncio
async def test_the_swap_route_answers_404_without_two_wordings(db):
    from fastapi import HTTPException

    from applire.routers.profile import swap_name_languages_endpoint
    from applire.schemas.profile import SwapNameLanguagesRequest

    await _seed(db, _profile())
    user = MagicMock(id=HARNESS_USER_ID)
    with pytest.raises(HTTPException) as err:
        await swap_name_languages_endpoint(
            SwapNameLanguagesRequest(section="education", entry_id=EDU, field="degree"), db=db, current_user=user)
    assert err.value.status_code == 404


# ── the requirement ledger ─────────────────────────────────────────────────


def _row(concept, **kw):
    return {"concept": concept, "surface_forms": [concept], "status": "gap", "claimable": False,
            "fit_weight": 1.0, "sources": ["required"], **kw}


def test_the_second_wording_is_a_list_entry_for_the_ledger_not_a_sentence():
    """Judged as met on the English wording: a listed item, not a sentence of the person's."""
    from applire.services import ledger_new_evidence as ne

    p, name = _mapped(), "Occupational Safety Specialist"
    unit = next(u for u in ne.new_units([], p) if u.text == name)
    judged = ne.Judgement(verdicts={name.casefold(): ("done", "N1")}, entries={"N1": unit})
    (row,), raised = ne.apply_judgement([_row(name)], judged, p)
    assert raised == [name] and row["claimable"] is True and row["listed_only"] is True


@pytest.mark.parametrize("answered", [False, True])
def test_an_unanswered_question_is_no_evidence(answered):
    """What a second CV states waits in ``Conflict.incoming_entry`` for the person: it is
    never read as new text, stands in no evidence corpus, and backs no row. Control: the same text in the entry does both."""
    from applire.services import ledger_new_evidence as ne
    from applire.services.keyword_ledger import assert_claimable_backed, profile_literal_corpus

    p, text = _profile(), "Thesis on Kubernetes operators"
    if answered:
        p["education"][0]["bullets"] = [text]
    else:
        p["metadata"] = {"pending_conflicts": [{
            "conflict_id": "c", "section": "education", "field": "degree", "entity_id": EDU, "existing_value": DE,
            "incoming_value": EN, "source": "cv_upload", "resolved": False,
            "incoming_entry": {"institution": "TU Musterstadt", "degree": EN, "bullets": [text]}}]}
    assert any("Kubernetes" in u.text for u in ne.new_units([], p)) is answered
    assert ("kubernetes" in str(profile_literal_corpus(p)).casefold()) is answered
    claimed = _row("Kubernetes", status="direct", claimable=True, evidence=text)
    (row,), violations = assert_claimable_backed([claimed], p, seam="test")
    assert row["claimable"] is answered and bool(violations) is not answered


@pytest.mark.parametrize("field,old,new,recorded", [
    ("degree", DE, EN, True),  # control: the same op writes on a name field
    ("grade", "1,7", "1,3", False), ("end_date", "2014-03", "2015-03", False),
])
def test_the_applier_itself_refuses_same_on_a_date_or_a_figure(field, old, new, recorded):
    """The last line behind every door: the question stays open, nothing is written."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import ResolveField

    p = _profile()
    p["education"][0][field] = old
    p["metadata"] = {"pending_conflicts": [{
        "conflict_id": "c", "section": "education", "field": field, "entity_id": EDU,
        "existing_value": old, "incoming_value": new, "source": "cv_upload"}]}
    op = ResolveField(conflict_id="c", target=EDU, section="education", field=field, resolution="same")
    out = apply_ops(MasterProfileData.model_validate(p), [op], "manual_edit").profile
    assert (field in out.education[0].names_by_language) is recorded and getattr(out.education[0], field) == old
    assert (not out.metadata.pending_conflicts or out.metadata.pending_conflicts[0].resolved) is recorded

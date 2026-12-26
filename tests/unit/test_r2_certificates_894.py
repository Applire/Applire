# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-112 (#894) — certificates chosen for the posting.

The real CV background task on a scripted judgement; the person's acts at the service,
the REST route and the MCP tool."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_certificates import (
    ADR_EN, ID, KEY, NAMES, VERDICTS, CertificateProvider, generate, no_audit, pin, printed, profile_with, render, seed,
)
from tests.support.r2_profile_doors import _mcp, db  # noqa: F401 — db is a fixture

ALL = list(NAMES)


def _backed(key: str, index: int, concept="Something the ad words differently") -> dict:
    return {"concept": concept, "surface_forms": [concept], "sources": ["required"], "fit_weight": 1.0,
            "status": "direct", "claimable": True, "evidence": "",
            "backing": {"quote": NAMES[key][0], "unit_path": f"certifications[{index}]", "instrument": "quote"}}


# ── what the CV prints ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_cv_prints_what_the_posting_asks_for_and_what_fits(db):
    profile, job, _ = await seed(db, profile_with())
    provider = CertificateProvider()
    loop: list[str] = [""]
    cv = await generate(db, profile, job, provider, loop=loop)
    assert printed(cv) == ["fork", "adr", "cscp"]
    assert len(provider.prompts) == 1, "one call per CV"
    # every certificate stays in what the writer's reviewers read as the person's facts
    source = json.JSONDecoder().raw_decode(loop[1])[0]
    assert len(source["certifications"]) == 6
    assert "certificates_for_document" not in loop[1]
    # the posting is quoted as foreign text (ADR-084)
    from applire.services.untrusted_text import fenced_regions

    assert any("forklift licence" in r for r in fenced_regions(provider.prompts[0]))


@pytest.mark.asyncio
async def test_names_come_from_the_profile_never_from_the_reply(db):
    profile, job, _ = await seed(db, profile_with())
    cv = await generate(db, profile, job, CertificateProvider())
    by = {KEY[c["id"]]: c for c in cv.tailored_data["certifications"]}
    assert by["adr"]["name"] == ADR_EN and by["adr"]["profile_name"] == NAMES["adr"][0]
    assert by["fork"]["name"] == NAMES["fork"][0] and "profile_name" not in by["fork"]
    assert "invented" not in json.dumps(cv.tailored_data)
    cv_de = await generate(db, profile, job, CertificateProvider(), lang="de")
    assert {c["name"] for c in cv_de.tailored_data["certifications"]} == {NAMES[k][0] for k in ("fork", "adr", "cscp")}


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", [
    CertificateProvider(raises=RuntimeError("down")), CertificateProvider(reply={"nothing": 1}),
    CertificateProvider(reply={"certificates": [{"id": "C99", "verdict": "other"}]}),
    CertificateProvider(reply={"certificates": []}),
], ids=["fails", "no list", "foreign ids", "empty"])
async def test_a_failed_judgement_keeps_every_certificate_and_says_so(db, provider):
    from applire.services.certificate_panel import certificates_of

    profile, job, _ = await seed(db, profile_with())
    cv = await generate(db, profile, job, provider)
    assert printed(cv) == ALL
    view = await certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    assert (view.state, view.shown, view.total) == ("not_judged", 6, 6)
    assert all(c.reason is None for c in view.in_cv)


@pytest.mark.asyncio
async def test_a_certificate_the_reply_forgets_is_kept(db):
    profile, job, _ = await seed(db, profile_with())
    rows = [{"id": f"C{i}", "verdict": "other"} for i in (1, 2, 3, 4)]
    cv = await generate(db, profile, job, CertificateProvider(reply={"certificates": rows}))
    assert set(printed(cv)) >= {"excel", "fire"}


@pytest.mark.asyncio
async def test_three_certificates_are_never_reduced(db):
    profile, job, _ = await seed(db, profile_with("aid", "excel", "fire"))
    cv = await generate(db, profile, job, CertificateProvider())
    assert printed(cv) == ["aid", "excel", "fire"]


@pytest.mark.asyncio
async def test_a_selection_is_filled_up_to_three_with_the_newest(db):
    from applire.services.certificate_panel import certificates_of

    profile, job, _ = await seed(db, profile_with("fork", "aid", "excel", "fire"))
    cv = await generate(db, profile, job, CertificateProvider())
    assert printed(cv) == ["fork", "aid", "fire"]
    view = await certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    assert {KEY[c.certificate_id]: c.reason for c in view.in_cv} == {"fork": "asked", "aid": "newest", "fire": "newest"}
    assert [KEY[c.certificate_id] for c in view.left_out] == ["excel"]


@pytest.mark.asyncio
async def test_a_pinned_certificate_stays_whatever_the_judgement(db):
    profile, job, _ = await seed(db, profile_with(), pins=[pin("excel")])
    assert "excel" in printed(await generate(db, profile, job, CertificateProvider()))


@pytest.mark.asyncio
async def test_a_pin_for_the_letter_only_does_not_print_in_the_cv(db):
    profile, job, _ = await seed(db, profile_with(), pins=[pin("excel", targets=["letter"])])
    cv = await generate(db, profile, job, CertificateProvider())
    assert "excel" not in printed(cv)
    # and the list does not call it pinned once the person has it in the CV by other means
    from applire.services.certificate_choice import pinned_certificate_ids

    assert pinned_certificate_ids([SimpleNamespace(**pin("excel", targets=["letter"]))]) == []


@pytest.mark.asyncio
async def test_unknown_pins_leave_nothing_out(db, monkeypatch):
    from applire.services import fact_pins

    profile, job, _ = await seed(db, profile_with(), pins=[pin("excel")])

    def boom(*a, **k):
        raise RuntimeError("pins")

    monkeypatch.setattr(fact_pins, "refresh_pin_staleness", boom)
    assert printed(await generate(db, profile, job, CertificateProvider())) == ALL


@pytest.mark.parametrize("index,expected", [(3, ["aid"]), (0, ["aid"]), (17, ["aid"])])
def test_the_proof_of_a_requirement_is_found_by_the_grades_own_evidence(index, expected):
    """The row cites the entry; its index may have moved since the comparison."""
    from applire.services.certificate_choice import backing_ids

    assert [KEY[i] for i in backing_ids([_backed("aid", index)], profile_with())] == expected


def test_a_requirement_whose_words_name_a_certificate_backs_nothing_by_itself():
    from applire.services.certificate_choice import backing_ids

    row = _backed("aid", 3, concept="Ersthelferin im Betrieb")
    for broken in ({**row, "backing": None}, {**row, "claimable": False},
                   {**row, "backing": {**row["backing"], "unit_path": "skills[3]"}}):
        assert backing_ids([broken], profile_with()) == []


@pytest.mark.asyncio
async def test_a_certificate_that_proves_a_requirement_is_kept_against_the_judgement(db):
    from applire.services.certificate_choice import choose

    choice = await choose(profile_with(), SimpleNamespace(raw_text="x"), CertificateProvider(), ledger=[_backed("aid", 3)])
    assert ID["aid"] in choice.kept and choice.rank(ID["aid"]) is None


@pytest.mark.asyncio
async def test_required_in_the_ad_needs_the_ads_own_words(db):
    from applire.services.certificate_panel import certificates_of

    profile, job, _ = await seed(db, profile_with())
    invented = {**VERDICTS, "fork": ("asked", "a crane licence", "de")}
    cv = await generate(db, profile, job, CertificateProvider(invented))
    view = await certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    assert {KEY[c.certificate_id]: c.reason for c in view.in_cv}["fork"] == "fits", "kept, but not called required"


@pytest.mark.asyncio
async def test_a_degree_and_an_unconfirmed_certificate_are_no_part_of_the_list(db):
    from applire.services.certificate_panel import certificates_of

    p = profile_with()
    p["education"][0].update(degree="Staplerschein", end_date="2015")
    p["certifications"][3]["status"] = "unconfirmed"
    profile, job, _ = await seed(db, p)
    cv = await generate(db, profile, job, CertificateProvider())
    view = await certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    named = {KEY[c.certificate_id] for c in [*view.in_cv, *view.left_out]}
    assert named == {"adr", "cscp", "excel", "fire"} and view.total == 4


# ── the page ladder ────────────────────────────────────────────────────────


def _cut(data, choice, **kw):
    from applire.services.certificate_choice import ladder_rank
    from applire.services.cv_page_ladder import ladder_steps

    key = {n: k for k, (n, _y) in NAMES.items()}
    return [key[s.cut.items[0]] for s in ladder_steps(data, None, cert_rank=ladder_rank(choice), **kw)
            if s.cut.kind == "oldest_certification"]


def test_the_ladder_cuts_the_filler_first_then_what_fits_and_never_the_promised():
    from applire.services.certificate_choice import Choice

    data = {"certifications": [{"id": ID[k], "name": NAMES[k][0], "date_obtained": NAMES[k][1]} for k in NAMES]}
    choice = Choice(judged=True, rows={ID[k]: {"verdict": v[0]} for k, v in VERDICTS.items()},
                    pinned=[ID["excel"]], backing=[ID["fire"]])
    assert _cut(data, choice) == ["aid", "adr", "cscp"]  # fork asked, excel pinned, fire backing
    assert _cut(data, Choice(judged=True, rows=choice.rows), cert_keep=2) == ["excel", "fire", "aid", "adr"]


@pytest.mark.asyncio
async def test_a_cv_far_over_its_target_keeps_the_promised_certificates_through_both_ladders(db):
    profile, job, _ = await seed(db, profile_with(), pins=[pin("excel")])
    cv = await generate(db, profile, job, CertificateProvider(), pages=9)
    assert set(printed(cv)) >= {"fork", "excel"}
    cut_data = (cv.page_overflow or {}).get("cut_data") or cv.tailored_data
    assert {KEY[c["id"]] for c in cut_data["certifications"]} >= {"fork", "excel"}

    def two_too_long(html):  # the automatic ladder: the oldest is the forklift licence, and it stays
        return 4 if sum(n in html for n in (ADR_EN, *(NAMES[k][0] for k in ("fork", "cscp", "excel")))) > 3 else 3

    cv = await generate(db, profile, job, CertificateProvider(), pages=two_too_long)
    assert set(printed(cv)) == {"fork", "cscp", "excel"}

    def by_certificates(html):  # one page too long until two are left: the person's "Kürzen"
        return 3 if sum(n in html for n in (ADR_EN, *(NAMES[k][0] for k in ("fork", "cscp", "excel")))) > 2 else 2

    cv = await generate(db, profile, job, CertificateProvider(), pages=by_certificates)
    assert set(printed(cv)) == {"fork", "adr", "cscp", "excel"}
    assert {KEY[c["id"]] for c in cv.page_overflow["cut_data"]["certifications"]} == {"fork", "excel"}


# ── no check loses its proof ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_sentence_that_rests_on_a_left_out_certificate_stays_proven(db):
    from applire.prompts.statement_check import render_statement_check_profile
    from applire.services.oracle.audit import audit_document

    profile, job, _ = await seed(db, profile_with())
    cv = await generate(db, profile, job, CertificateProvider())
    assert "excel" not in printed(cv)
    assert NAMES["excel"][0] in render_statement_check_profile(profile.profile_json)
    data = copy.deepcopy(cv.tailored_data)
    data["summary"] = f"Certified: {NAMES['excel'][0]}."
    report = (await audit_document("cv", profile.profile_json, tailored_data=data)).model_dump(mode="json")
    rows = [r for r in report["claims"] if NAMES["excel"][0] in r["claim"]["text"]]
    assert rows and all(r["verdict"]["verdict"] != "unbacked" for r in rows)
    data["summary"] = "Certified: Kranführerschein für Turmdrehkrane."
    planted = (await audit_document("cv", profile.profile_json, tailored_data=data)).model_dump(mode="json")
    assert any("Kranführerschein" in json.dumps(r, ensure_ascii=False) and r["verdict"]["verdict"] != "grounded" for r in planted["claims"])


@pytest.mark.asyncio
async def test_a_requirement_shown_under_the_english_name_counts_as_shown(db):
    """The grade quotes the German name, the English CV prints the recorded English one."""
    from applire.services.cv_gap_hints import structured_backing_delivered

    profile, job, _ = await seed(db, profile_with())
    cv = await generate(db, profile, job, CertificateProvider())
    row = _backed("adr", 1)
    assert structured_backing_delivered(row, cv.tailored_data)
    without = {**cv.tailored_data, "certifications": [c for c in cv.tailored_data["certifications"] if c["id"] != ID["adr"]]}
    assert not structured_backing_delivered(row, without)


@pytest.mark.parametrize("lang,adr", [("en", ADR_EN), ("de", NAMES["adr"][0])])
@pytest.mark.asyncio
async def test_all_seven_templates_and_the_word_file_print_the_same_list(db, lang, adr):
    import io

    from docx import Document

    from applire.ownership import owner_context
    from applire.services import cv as svc

    profile, job, _ = await seed(db, profile_with())
    cv = await generate(db, profile, job, CertificateProvider(), lang=lang)
    cv_id = cv.id
    wanted = {NAMES["fork"][0], adr, NAMES["cscp"][0]}
    absent = ({name for name, _year in NAMES.values()} | {ADR_EN}) - wanted
    assert len(svc._TEMPLATE_FILES) == 7 and len(absent) >= 4
    with owner_context(HARNESS_USER_ID):
        for template in svc._TEMPLATE_FILES:
            cv.template = template
            await db.commit()
            html = await svc.get_cv_html(cv_id, db, user_id=HARNESS_USER_ID)
            assert all(n in html for n in wanted), template
            assert not [n for n in absent if n in html], template
            assert not [i for i in ID.values() if i in html], template
        data = await svc.get_cv_docx(cv_id, db, user_id=HARNESS_USER_ID)
    text = "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
    assert all(n in text for n in wanted) and not [n for n in absent if n in text]


def test_an_old_cv_dumps_and_renders_as_before():
    from applire.schemas.cv import TailoredCVData

    old = {"contact": {"name": "x"}, "certifications": [
        {"name": "Staplerschein", "issuing_organization": "", "date_obtained": "2015", "expiry_date": ""}]}
    assert TailoredCVData.model_validate(old).model_dump()["certifications"] == old["certifications"]


# ── the person's acts ──────────────────────────────────────────────────────


async def _pins(db):
    from applire.models.application import Application

    db.expire_all()
    return (await db.execute(select(Application))).scalar_one().pinned_facts or []


async def _ready(db, **kw):
    profile, job, _ = await seed(db, profile_with(), **kw)
    return profile, job, await generate(db, profile, job, CertificateProvider())


@pytest.mark.asyncio
async def test_add_prints_it_now_and_in_the_next_version_and_take_back_restores(db):
    from applire.services import certificate_panel as cp

    profile, job, cv = await _ready(db)
    before = copy.deepcopy((cv.tailored_data, cv.content_snapshot, cv.section_overrides, cv.certificate_choice))
    with render(3), no_audit() as audit:
        view = await cp.add(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
        assert audit.await_count == 1, "audited again"
    assert printed(cv) == ["fork", "adr", "cscp", "excel"] and view.shown == 4
    row = next(c for c in view.in_cv if c.certificate_id == ID["excel"])
    assert row.pinned and row.can_undo and not row.pinned_before
    (stored,) = await _pins(db)
    assert (stored["entry_type"], stored["entry_id"], stored["targets"]) == ("certification", ID["excel"], ["cv"])

    for row in (profile, job, cv):
        await db.refresh(row)
    again = await generate(db, profile, job, CertificateProvider())
    assert "excel" in printed(again)

    with render(2), no_audit():
        view = await cp.take_back(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
    await db.refresh(cv)
    assert (cv.tailored_data, cv.content_snapshot, cv.section_overrides, cv.certificate_choice) == before
    assert await _pins(db) == [] and [KEY[c.certificate_id] for c in view.left_out] == ["aid", "excel", "fire"]


@pytest.mark.asyncio
async def test_add_twice_changes_nothing_the_second_time(db):
    from applire.services import certificate_panel as cp

    _p, _j, cv = await _ready(db)
    with render(2), no_audit() as audit:
        await cp.add(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
        await cp.add(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
        assert audit.await_count == 1
    assert printed(cv).count("excel") == 1 and len(await _pins(db)) == 1


@pytest.mark.asyncio
async def test_take_back_moves_the_edit_of_a_later_certificate_with_it(db):
    from applire.services import certificate_panel as cp
    from applire.services.cv_section_editor import apply_overrides_to_tailored
    from applire.schemas.cv import TailoredCVData

    _p, _j, cv = await _ready(db)
    with render(2), no_audit():
        await cp.add(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
        await cp.add(cv.id, ID["fire"], db, user_id=HARNESS_USER_ID)
        cv.section_overrides = {"skills": "a", "certification::0": "Forklift licence", "certification::4": "Brandschutz neu"}
        await db.commit()
        await cp.take_back(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
    await db.refresh(cv)
    assert cv.section_overrides == {"skills": "a", "certification::0": "Forklift licence", "certification::3": "Brandschutz neu"}
    shown = apply_overrides_to_tailored(TailoredCVData.model_validate(cv.tailored_data), cv.content_snapshot, cv.section_overrides)
    assert [c.name for c in shown.certifications][-1] == "Brandschutz neu" and len(shown.certifications) == 4


@pytest.mark.asyncio
async def test_a_certificate_the_person_took_off_comes_back_and_goes_again(db):
    from applire.services import certificate_panel as cp

    _p, _j, cv = await _ready(db)
    cv.section_overrides = {"certification::1": ""}
    await db.commit()
    view = await cp.certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    assert (view.shown, view.total) == (2, 6)
    assert {KEY[c.certificate_id]: c.why for c in view.left_out}["adr"] == "by_you"
    with render(2), no_audit():
        view = await cp.add(cv.id, ID["adr"], db, user_id=HARNESS_USER_ID)
        assert view.shown == 3 and cv.section_overrides is None and len(cv.tailored_data["certifications"]) == 3
        await cp.take_back(cv.id, ID["adr"], db, user_id=HARNESS_USER_ID)
    await db.refresh(cv)
    assert cv.section_overrides == {"certification::1": ""}


@pytest.mark.asyncio
async def test_taking_back_an_older_pin_leaves_this_cv_and_frees_the_next(db):
    from applire.services import certificate_panel as cp

    profile, job, cv = await _ready(db, pins=[pin("excel")])
    view = await cp.certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    assert next(c for c in view.in_cv if c.certificate_id == ID["excel"]).pinned_before
    with render(2), no_audit():
        await cp.take_back(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
    assert "excel" in printed(cv)
    row = next(c for c in (await cp.certificates_of(cv.id, db, user_id=HARNESS_USER_ID)).in_cv if c.certificate_id == ID["excel"])
    assert row.reason is None, "it stood here through the pin, not as one of the newest"
    (left,) = await _pins(db)
    assert left["targets"] == ["letter"], "the letter's half of the pin is not this panel's"
    await db.refresh(profile), await db.refresh(job)
    assert "excel" not in printed(await generate(db, profile, job, CertificateProvider()))


@pytest.mark.asyncio
async def test_the_english_name_goes_to_the_profile_and_to_this_cv(db):
    from applire.services import certificate_panel as cp
    from applire.models.profile import MasterProfile

    profile, job, cv = await _ready(db)
    view = await cp.certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    assert {KEY[c.certificate_id]: c.missing_wording for c in view.in_cv} == {"fork": "en", "adr": None, "cscp": None}
    cv.section_overrides = {"certification::0": "Staplerschein · DEKRA"}
    await db.commit()
    with render(2), no_audit():
        view = await cp.name_in_document_language(cv.id, ID["fork"], "  Forklift  operator licence ", db, user_id=HARNESS_USER_ID)
    row = next(c for c in view.in_cv if c.certificate_id == ID["fork"])
    assert (row.name, row.profile_name, row.missing_wording) == ("Forklift operator licence", "Staplerschein", None)
    assert cv.section_overrides == {"certification::0": "Forklift operator licence · DEKRA"}
    await db.refresh(profile)
    stored = profile.profile_json["certifications"][0]
    assert stored["name"] == "Staplerschein" and stored["names_by_language"] == {"name": {"en": "Forklift operator licence"}}
    # the other certificate's wording was not touched
    assert profile.profile_json["certifications"][1]["names_by_language"] == {"name": {"en": ADR_EN}}
    assert (await db.execute(select(MasterProfile))).scalars().all()
    for bad in ("", "   ", "x" * 201):
        with pytest.raises(ValueError):
            await cp.name_in_document_language(cv.id, ID["fork"], bad, db, user_id=HARNESS_USER_ID)


@pytest.mark.asyncio
async def test_a_cv_from_before_the_selection_shows_its_list_without_reasons(db):
    from applire.services import certificate_panel as cp

    _p, _j, cv = await _ready(db)
    cv.certificate_choice = None
    cv.tailored_data = {**cv.tailored_data, "certifications": [{"name": NAMES["fork"][0]}, {"name": ADR_EN}, {"name": "Gone"}]}
    cv.content_snapshot = {**cv.content_snapshot, "certifications": None}
    await db.commit()
    view = await cp.certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    assert (view.state, view.shown, view.total) == ("unknown", 3, 7)
    assert [(c.certificate_id and KEY[c.certificate_id], c.reason, c.missing_wording) for c in view.in_cv] == [
        ("fork", None, None), ("adr", None, None), (None, None, None)]
    with render(2), no_audit():
        view = await cp.add(cv.id, ID["aid"], db, user_id=HARNESS_USER_ID)
        assert (view.state, view.shown) == ("unknown", 4)
        await cp.take_back(cv.id, ID["aid"], db, user_id=HARNESS_USER_ID)
    await db.refresh(cv)
    assert cv.certificate_choice is None and len(cv.tailored_data["certifications"]) == 3


@pytest.mark.asyncio
async def test_a_renamed_certificate_keeps_its_pin(db):
    from applire.schemas.application import FactPin
    from applire.schemas.cv import TailoredCVData
    from applire.schemas.profile import MasterProfileData
    from applire.services.fact_pins import pin_resolves
    from applire.services.pin_reach import pin_present_in_cv

    p = profile_with()
    p["certifications"][0]["name"] = "Flurförderzeugschein"
    fact = FactPin.model_validate(pin("fork"))
    assert pin_resolves(fact, MasterProfileData.model_validate(p))
    p["certifications"][0]["status"] = "unconfirmed"
    assert not pin_resolves(fact, MasterProfileData.model_validate(p))
    shown = TailoredCVData.model_validate({"contact": {"name": "x"}, "certifications": [{"id": ID["fork"], "name": "Forklift"}]})
    assert pin_present_in_cv(fact, shown)
    assert not pin_present_in_cv(FactPin.model_validate(pin("adr")), shown)


# ── both doors ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_rest_door(db, monkeypatch):
    import applire.services.cv as svc
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from unittest.mock import AsyncMock, MagicMock

    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers.cv import router

    _p, _j, cv = await _ready(db, pins=[])
    audits = AsyncMock()
    monkeypatch.setattr(svc, "_update_ats_report_by_id", audits)
    app = FastAPI()
    app.include_router(router)

    async def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=HARNESS_USER_ID))
    app.dependency_overrides[get_auth_provider] = lambda: auth
    url = f"/api/cv/{cv.id}/certificates"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers={"Origin": "http://test"}) as c:
        with render(2):
            assert (await c.get(url)).json()["shown"] == 3
            r = await c.post(f"{url}/{ID['excel']}", json={"included": True})
            assert r.status_code == 200 and r.json()["shown"] == 4
            assert audits.await_count == 1, "re-checked in the background, as after a section save"
            from applire.services.audit_state import pending

            await db.refresh(cv)
            assert pending(cv), "no report of the text before is served as current"
            assert (await c.post(f"{url}/{ID['excel']}", json={"included": False})).json()["shown"] == 3
            assert (await c.post(f"{url}/nope", json={"included": True})).status_code == 404
            assert (await c.put(f"{url}/{ID['fork']}/name", json={"name": ""})).status_code == 422
            assert (await c.put(f"{url}/{ID['fork']}/name", json={"name": "Forklift licence"})).json()["in_cv"][0]["name"] == "Forklift licence"
            for i in range(10):
                await _raw_pin(db, i)
            full = await c.post(f"{url}/{ID['excel']}", json={"included": True})
            assert full.status_code == 409 and full.json()["detail"]["error_code"] == "pin_limit"
    await db.refresh(cv)
    assert "excel" not in printed(cv)


async def _raw_pin(db, i):
    from applire.models.application import Application

    app = (await db.execute(select(Application))).scalar_one()
    app.pinned_facts = [*(app.pinned_facts or []), pin("fire", entry_type="skill", entry_id=str(i), quote="q")]
    await db.commit()


@pytest.mark.asyncio
async def test_the_agent_door(db):
    from mcp.server.fastmcp.exceptions import ToolError

    _p, _j, cv = await _ready(db)
    call = {"cv_id": str(cv.id), "certificate_id": ID["excel"]}
    with render(2), no_audit():
        status = await _mcp("get_cv_status", {"cv_id": str(cv.id)}, db, CertificateProvider())
        assert status["certificates"]["shown"] == 3
        out = await _mcp("change_cv_certificate", {**call, "action": "add"}, db, CertificateProvider())
        assert out["certificates"]["shown"] == 4
        out = await _mcp("change_cv_certificate", {**call, "action": "undo"}, db, CertificateProvider())
        assert out["certificates"]["shown"] == 3
        out = await _mcp("change_cv_certificate", {**call, "certificate_id": ID["fork"], "action": "name", "name": "Forklift licence"},
                         db, CertificateProvider())
        assert out["certificates"]["in_cv"][0]["name"] == "Forklift licence"
        for bad in ({**call, "action": "drop"}, {**call, "certificate_id": "x", "action": "add"},
                    {**call, "action": "name", "name": " "}):
            with pytest.raises(ToolError):
                await _mcp("change_cv_certificate", bad, db, CertificateProvider())


@pytest.mark.asyncio
async def test_a_running_import_refuses_the_name_and_changes_nothing(db, monkeypatch):
    from applire.services import certificate_panel as cp
    from applire.services.profile import commit as commit_mod
    from applire.services.profile.import_guard import ImportInProgressError

    _p, _j, cv = await _ready(db)

    def refuse(*a, **k):
        raise ImportInProgressError("importing")

    monkeypatch.setattr(commit_mod, "refuse_if_importing", refuse)
    with render(2), no_audit():
        with pytest.raises(ImportInProgressError):
            await cp.name_in_document_language(cv.id, ID["fork"], "Forklift licence", db, user_id=HARNESS_USER_ID)
    await db.rollback()
    await db.refresh(cv)
    assert cv.tailored_data["certifications"][0]["name"] == "Staplerschein"


@pytest.mark.asyncio
async def test_the_mock_provider_answers_the_call():
    from applire.providers.llm.mock import MockLLMProvider
    from applire.services.certificate_choice import choose

    choice = await choose(profile_with(), SimpleNamespace(raw_text="x"), MockLLMProvider(), ledger=[])
    assert choice.judged and choice.kept is None and len(choice.rows) == 6


# ── what the list says about an expired, deleted or overtyped certificate ──


@pytest.mark.parametrize("expiry,today,said", [
    ("2019-06", "2019-06-30", None),       # a month counts to its last day
    ("2019-06", "2019-07-01", "2019-06"),
    ("2019-12", "2020-01-01", "2019-12"),
    ("2019", "2019-12-31", None),
    ("2019", "2020-01-01", "2019"),
    ("2019-06-15", "2019-06-15", None),    # the day itself still counts
    ("2019-06-15", "2019-06-16", "2019-06-15"),
    ("06/2019", "2026-01-01", "2019-06"),
    ("2019-13", "2026-01-01", None), ("unbefristet", "2026-01-01", None), ("", "2026-01-01", None),
    (None, "2026-01-01", None), (2019, "2026-01-01", None),
])
def test_when_a_certificate_counts_as_expired(expiry, today, said):
    from datetime import date

    from applire.services.certificate_panel import expired_since

    assert expired_since({"expiry_date": expiry}, date.fromisoformat(today)) == said


def test_today_is_the_persons_day_not_the_servers(monkeypatch):
    from datetime import datetime, timezone

    from applire.services import allowance, certificate_panel as cp

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2019, 6, 30, 22, 30, tzinfo=timezone.utc)  # 00:30 on 1 July in Berlin

    monkeypatch.setattr(allowance, "datetime", Clock)
    assert cp.expired_since({"expiry_date": "2019-06"}) == "2019-06"


async def _change_certs(db, profile, change):
    from applire.models.profile import authorized_profile_write

    await db.refresh(profile)
    data = copy.deepcopy(profile.profile_json)
    data["certifications"] = change(data["certifications"])
    with authorized_profile_write():
        profile.profile_json = data
    await db.commit()


async def _rows(db, cv):
    from applire.services import certificate_panel as cp

    view = await cp.certificates_of(cv.id, db, user_id=HARNESS_USER_ID)
    return view, {c.name: c for c in view.in_cv}, {KEY[c.certificate_id]: c for c in view.left_out}


@pytest.mark.asyncio
async def test_an_expired_certificate_stays_in_and_both_doors_say_since_when(db):
    data = profile_with()
    for c in data["certifications"]:
        if c["id"] in (ID["fork"], ID["excel"]):
            c["expiry_date"] = "2019-06"
        if c["id"] == ID["cscp"]:
            c["expiry_date"] = "2999-01"
    profile, job, _ = await seed(db, data)
    cv = await generate(db, profile, job, CertificateProvider())
    assert printed(cv) == ["fork", "adr", "cscp"], "expiry leaves nothing out"
    _view, shown, left = await _rows(db, cv)
    fork = shown["Staplerschein"]
    assert (fork.reason, fork.expired) == ("asked", "2019-06")
    assert shown[ADR_EN].expired is None and shown[NAMES["cscp"][0]].expired is None
    assert left["excel"].expired == "2019-06" and left["aid"].expired is None
    body = await _mcp("get_cv_status", {"cv_id": str(cv.id)}, db, CertificateProvider())
    assert body["certificates"]["in_cv"][0]["expired"] == "2019-06"


@pytest.mark.asyncio
async def test_a_certificate_deleted_from_the_profile_says_so_instead_of_a_reason(db):
    from applire.services import certificate_panel as cp

    profile, _job, cv = await _ready(db)
    with render(2), no_audit():
        await cp.add(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
    await _change_certs(db, profile, lambda cs: [c for c in cs if c["id"] not in (ID["fork"], ID["excel"])])
    _view, shown, left = await _rows(db, cv)
    fork, excel = shown["Staplerschein"], shown[NAMES["excel"][0]]
    assert (fork.deleted_from_profile, fork.reason, fork.can_undo) == (True, None, False)
    # added here, then deleted: no promise for later versions, but still a way back
    assert (excel.deleted_from_profile, excel.reason, excel.pinned, excel.pinned_before, excel.can_undo) == (True, None, False, False, True)
    assert not shown[ADR_EN].deleted_from_profile and shown[ADR_EN].reason == "fits" and "fork" not in left
    with render(2), no_audit():
        await cp.take_back(cv.id, ID["excel"], db, user_id=HARNESS_USER_ID)
    assert printed(cv) == ["fork", "adr", "cscp"]


@pytest.mark.asyncio
async def test_an_overtyped_name_has_no_reason_and_the_replaced_one_is_left_out_by_the_person(db):
    from applire.services import certificate_panel as cp

    _p, _j, cv = await _ready(db)
    cv.section_overrides = {"certification::0": "Kranschein · TÜV · 2015"}
    await db.commit()
    view, shown, left = await _rows(db, cv)
    crane = shown["Kranschein"]
    assert (crane.certificate_id, crane.reason, crane.profile_name, crane.deleted_from_profile) == (None, None, None, False)
    assert not crane.can_undo and crane.missing_wording is None
    assert (left["fork"].why, view.shown, view.total) == ("by_you", 3, 7)
    # taking the replaced one in again keeps what the person typed, and goes again
    with render(2), no_audit():
        await cp.add(cv.id, ID["fork"], db, user_id=HARNESS_USER_ID)
        view, shown, left = await _rows(db, cv)
        assert {"Kranschein", "Staplerschein"} <= set(shown) and "fork" not in left
        assert cv.section_overrides == {"certification::0": "Kranschein · TÜV · 2015"}
        await cp.take_back(cv.id, ID["fork"], db, user_id=HARNESS_USER_ID)
    _view, shown, left = await _rows(db, cv)
    assert "Kranschein" in shown and "Staplerschein" not in shown and left["fork"].why == "by_you"


@pytest.mark.parametrize("line,name,reason", [
    ("Staplerschein · DEKRA · 2016", "Staplerschein", "asked"),   # date and issuer only
    ("Gefahrgutbeauftragte", "Gefahrgutbeauftragte", "fits"),     # its other recorded name
])
@pytest.mark.asyncio
async def test_an_edit_that_keeps_a_recorded_name_keeps_the_reason(db, line, name, reason):
    _p, _j, cv = await _ready(db)
    cv.section_overrides = {f"certification::{0 if reason == 'asked' else 1}": line}
    await db.commit()
    _view, shown, left = await _rows(db, cv)
    assert shown[name].reason == reason and set(left) == {"aid", "excel", "fire"}


@pytest.mark.asyncio
async def test_another_certificate_of_the_profile_typed_over_one_is_not_listed_as_left_out(db):
    _p, _j, cv = await _ready(db)
    cv.section_overrides = {"certification::0": NAMES["excel"][0]}
    await db.commit()
    _view, shown, left = await _rows(db, cv)
    row = shown[NAMES["excel"][0]]
    assert KEY[row.certificate_id] == "excel" and row.reason is None
    assert set(left) == {"fork", "aid", "fire"} and left["fork"].why == "by_you"


@pytest.mark.asyncio
async def test_a_typed_over_entry_of_a_deleted_certificate_is_just_what_the_person_typed(db):
    profile, _j, cv = await _ready(db)
    await _change_certs(db, profile, lambda cs: [c for c in cs if c["id"] != ID["fork"]])
    cv.section_overrides = {"certification::0": "Kranschein"}
    await db.commit()
    _view, shown, _left = await _rows(db, cv)
    assert not shown["Kranschein"].deleted_from_profile and shown["Kranschein"].certificate_id is None

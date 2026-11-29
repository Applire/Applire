# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 fix round on the stored no-figure fact (RULING MD-GB11; adversarial
pass F-2 … F-5), through the REAL session, reconcile engine, committer and
SQLite. Only the provider and the question writer are doubles. Synthetic
persona only.

- F-2: a line that itself carries a figure is never recorded as "no figure"
  (committer op, switch, free text).
- F-3: when the switched answer wrote no line, the switch writes nothing by
  itself: whole-word, figure-free held lines are put to the person in the
  existing ``no_figure`` confirmation, and only their choice writes.
- F-4: withdrawing a confirmed free-text record lets the same answer be asked
  again; a "no" stays remembered.
- F-5: a record whose entry or work line is gone is not rendered to writers.
"""
import uuid
from unittest.mock import patch

import pytest

import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "gb_m_no_figure_fact", Path(__file__).with_name("test_gb_m_no_figure_fact.py"))
F = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("gb_m_no_figure_fact", F)
_spec.loader.exec_module(F)
db = F.db  # the fixture, by name
DOORS, HARNESS_USER_ID, W = F.DOORS, F.HARNESS_USER_ID, F.W
_Provider, _agent, _choices, _live, _meta, _q, _row, _user, _web, _writer = (
    F._Provider, F._agent, F._choices, F._live, F._meta, F._q, F._row, F._user, F._web, F._writer)
from tests.support.profile_factory import make_master_profile, retire_live_profiles

W2 = "66666666-6666-4666-8666-666666666666"
CID = "cluster-mes"
MES_LINE = "MES-Kopplung an die Laborsysteme betreut"
MEASURE_LINE = "Messung der Maschinenauslastung"
FIGURE_LINE = "Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt"
NO_FIGURE = "Dazu habe ich keine Kennzahl."
Q_LINE = f"Für „{MES_LINE}“ hast du keine Kennzahl – so festhalten?"


def _profile():
    return {
        "personal_info": {"name": "Lena Beispiel", "email": "lena@example.de"},
        "work_experience": [
            {"id": W, "company": "Beispiel Diagnostik GmbH", "role": "Leitung Labor-IT", "start_date": "2019-01",
             "responsibilities": ["Leitung der Labor-IT", MEASURE_LINE], "achievements": [FIGURE_LINE]},
            {"id": W2, "company": "Muster Logistik AG", "role": "Systemintegration", "start_date": "2014-01",
             "end_date": "2018-12", "responsibilities": ["Beratung von Kunden", MES_LINE], "achievements": []},
        ],
    }


async def _seed2(db, concepts=("MES",), profile=None):
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from tests.support.owners_3c import link_job

    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex, raw_text="Integrationsleitung Laborsysteme. MES, LIMS.",
        role_title="Integrationsleitung", required_skills=list(concepts), nice_to_have_skills=[], keywords=[],
        seniority_level="Senior", company_culture_signals=[], language_requirement="Deutsch", jd_language="de",
    )
    await retire_live_profiles(db)
    profile = make_master_profile(profile_json=profile or _profile())
    db.add_all([job, profile])
    await db.flush()
    db.add(GapAnalysis(
        job_analysis_id=job.id, profile_id=profile.id, match_score=0.4, critical_gaps=[], minor_gaps=[],
        strengths=[], keyword_gaps=[], category_a=[], category_b=[], category_c=list(concepts),
        keyword_ledger=[_row(c) for c in concepts],
        gap_clusters=[{"id": CID, "label": "Integration", "category": "C", "gaps": list(concepts),
                       "jd_skills": list(concepts), "jd_context": "", "coverage": "open",
                       "outcome": {"asked": 0, "covered": [], "declined": [], "session_ids": []}}],
    ))
    await db.commit()
    try:
        await link_job(db, job.id)
        await db.commit()
    except Exception:  # noqa: BLE001
        await db.rollback()
    return job


async def _start2(db, concepts=("MES",), profile=None):
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    job = await _seed2(db, concepts, profile)
    with patch("applire.services.session.question_generator_with_profile", new=_writer()):
        return await create_session(
            SessionCreateRequest(job_id=job.id, mode="targeted", target_gap=CID), db, _Provider({}),
            user_id=HARNESS_USER_ID,
        )


def _rec(r):
    return r["no_figure_recorded"] if isinstance(r, dict) else r.no_figure_recorded.model_dump()


def _asks(meta):
    return [c for c in meta.get("pending_confirmations") or []
            if (c.get("context") or {}).get("kind") == "no_figure" and not c.get("resolved")]


# ── F-2: a line with a figure is never "no figure" ─────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_switch_plus_a_figure_in_the_same_answer_notes_nothing(db, door):
    created = await _start2(db)
    reply = {"ops": [{"op": "add_bullets", "target": W2,
                      "achievements": ["MES gekoppelt, Durchlaufzeit um 25 % gesenkt"]}]}
    r = await door(db, created.session_id, "Ich habe das MES gekoppelt und die Durchlaufzeit um 25 % gesenkt.",
                   _Provider(reply), no_figure=True)
    rec = _rec(r)
    assert rec["recorded"] is False and rec["reason"] == "figure_in_answer", rec
    assert _live(await _meta(db)) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_switch_notes_only_the_figure_free_lines_of_the_answer(db, door):
    created = await _start2(db)
    reply = {"ops": [{"op": "add_bullets", "target": W2, "responsibilities": ["MES an die Laborsysteme gekoppelt"],
                      "achievements": ["Durchlaufzeit um 25 % gesenkt"]}]}
    r = await door(db, created.session_id, "Ich habe das MES gekoppelt. Die Durchlaufzeit sank um 25 %.",
                   _Provider(reply), no_figure=True)
    assert _rec(r)["works"] == ["MES an die Laborsysteme gekoppelt"]
    assert [x["works"] for x in _live(await _meta(db))] == [["MES an die Laborsysteme gekoppelt"]]


@pytest.mark.asyncio
async def test_the_committer_never_records_a_line_that_carries_a_figure(db):
    """The guard sits in the committer op, so every door inherits it; a year
    is not a result figure."""
    from applire.services.profile import _get_latest
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import RecordNoFigure

    await _seed2(db)
    record = await _get_latest(db, HARNESS_USER_ID)
    await commit_ops(db, [
        RecordNoFigure(entry_id=W2, works=["Durchlaufzeit um 25 % gesenkt"], statement="Keine Kennzahl."),
        RecordNoFigure(entry_id=W2, works=["Prüfplätze von 10 auf 7 reduziert"], statement="Keine Kennzahl."),
        RecordNoFigure(entry_id=W2, works=["MES 2023 eingeführt"], statement="Keine Kennzahl."),
    ], CommitProvenance(source="interview", intake="no_figure_switch", actor="candidate"),
        record=record, grounding=None, snapshot=None)
    await db.commit()
    assert [x["works"] for x in _live(await _meta(db))] == [["MES 2023 eingeführt"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_free_text_never_asks_about_a_work_that_carries_a_figure(db, door):
    created = await _start2(db)
    work = "die Durchlaufzeit um 25 % gesenkt"
    said = "Eine weitere Kennzahl dazu habe ich nicht."
    reply = {"ops": [], "no_figure": [{"target": W2, "works": [work], "words": said}]}
    r = await door(db, created.session_id, f"Ich habe {work}. {said}", _Provider(reply))
    assert "keine Kennzahl – so festhalten" not in (_q(r) or "")
    assert _asks(await _meta(db)) == []


# ── F-3: the fallback asks; only the person's choice writes ────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_switch_without_a_written_line_asks_about_whole_word_figure_free_lines(db, door):
    created = await _start2(db)
    r = await door(db, created.session_id, NO_FIGURE, _Provider({"empty_reason": "already_known"}), no_figure=True)
    rec = _rec(r)
    assert rec["recorded"] is False and rec["reason"] == "asked", rec
    assert _live(await _meta(db)) == [], "the switch alone writes nothing in the fallback"
    assert _q(r) == Q_LINE, _q(r)  # "MES" is not "Messung"; the 30 % line is not offered
    assert _choices(r) == ["Ja, festhalten", "Nein"]
    await door(db, created.session_id, "Ja, festhalten", _Provider({}))
    live = _live(await _meta(db))
    assert [(x["entry_id"], x["works"], x["statement"]) for x in live] == [(W2, [MES_LINE], NO_FIGURE)]


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_switch_fallback_no_writes_nothing(db, door):
    created = await _start2(db)
    await door(db, created.session_id, NO_FIGURE, _Provider({"empty_reason": "already_known"}), no_figure=True)
    await door(db, created.session_id, "Nein", _Provider({}))
    assert _live(await _meta(db)) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_switch_fallback_across_two_entries_records_each_line_on_its_own_entry(db, door):
    created = await _start2(db, concepts=("MES", "Messung"))
    r = await door(db, created.session_id, NO_FIGURE, _Provider({"empty_reason": "already_known"}), no_figure=True)
    assert _q(r) == "Für welche dieser Tätigkeiten hast du keine Kennzahl?"
    assert sorted(_choices(r)[:2]) == sorted([MEASURE_LINE, MES_LINE])
    assert _choices(r)[2:] == ["Für alle genannten", "Für keine davon"]
    await door(db, created.session_id, "Für alle genannten", _Provider({}))
    got = sorted((x["entry_id"], x["works"][0]) for x in _live(await _meta(db)))
    assert got == sorted([(W, MEASURE_LINE), (W2, MES_LINE)])


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_a_one_letter_concept_marks_no_line(db, door):
    """Concept "R" used to mark every held line of every entry (substring)."""
    created = await _start2(db, concepts=("R",))
    r = await door(db, created.session_id, NO_FIGURE, _Provider({"empty_reason": "already_known"}), no_figure=True)
    rec = _rec(r)
    assert rec["recorded"] is False and rec["reason"] == "no_work_in_answer", rec
    meta = await _meta(db)
    assert _live(meta) == [] and _asks(meta) == []


def test_the_candidate_lines_are_whole_word_and_figure_free():
    from applire.services.profile.reconcile.no_figure import switch_candidates

    pj = _profile()
    assert switch_candidates(pj, ["MES"]) == {W2: [MES_LINE]}
    assert switch_candidates(pj, ["R"]) == {}
    assert switch_candidates(pj, ["Durchlaufzeit"]) == {}  # the only line carries 30 %
    assert switch_candidates(pj, ["Messung"]) == {W: [MEASURE_LINE]}


# ── MD-GB11 fallback across languages: the held lines the ANSWER restates ──────
# The delivery re-probe's turn (session ef287852, synthetic names here): German
# answers, an English posting. The gap concepts are English ("API strategy",
# "Integration governance"), the held lines German, so no concept names a line.
# The answer restates two lines stored two turns earlier nearly word for word.

W3 = "77777777-7777-4777-8777-777777777777"
STRATEGY = ("Schnittstellenstrategie mit REST-Schnittstellen statt Dateiaustausch, Versionierung und einem "
            "Katalog aller Systemschnittstellen erarbeitet.")
APPROVAL = "Freigabeprozess für neue Schnittstellen mit Architekturprüfung und einer verantwortlichen Person je Schnittstelle eingeführt."
RESTATE = ("Das ist die Schnittstellenstrategie bei Nordlab, die ich oben beschrieben habe: REST-Schnittstellen statt "
           "Dateiaustausch, Versionierung, ein Katalog aller Systemschnittstellen und der Freigabeprozess mit "
           "Architekturprüfung und einer verantwortlichen Person je Schnittstelle.")
GOV = ("API strategy", "Integration governance")


def _gov_profile(extra=()):
    return {
        "personal_info": {"name": "Lena Beispiel", "email": "lena@example.de"},
        "work_experience": [
            {"id": W3, "company": "Nordlab Diagnostik GmbH", "role": "Leitung Labor-IT", "start_date": "2019-01",
             "responsibilities": ["Leitung der Labor-IT mit einem Team von sechs Mitarbeitenden an drei Standorten.",
                                  "Automatisierte End-to-End-Tests für alle Systemkopplungen aufgebaut; sie laufen vor jedem Release.",
                                  STRATEGY, APPROVAL, *extra],
             "achievements": ["Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt."]},
            {"id": W2, "company": "Muster Logistik AG", "role": "Systemintegration", "start_date": "2014-01",
             "end_date": "2018-12", "responsibilities": ["Datenstrecken in Python und SQL zwischen Lager und Buchhaltung."],
             "achievements": []},
        ],
    }


def test_the_lines_an_answer_restates_are_candidates_across_languages():
    from applire.services.profile.reconcile.no_figure import switch_candidates

    pj = _gov_profile()
    assert switch_candidates(pj, list(GOV)) == {}, "no English concept names a German line"
    assert switch_candidates(pj, list(GOV), answer=RESTATE) == {W3: [STRATEGY, APPROVAL]}


@pytest.mark.parametrize("line", [
    "Katalog aller Systemschnittstellen gepflegt.",  # 3 of 4 words: too few words shared
    ("Monitoring mit Alarmen, Dashboards, Lastprofilen und Eskalationsregeln für alle REST-Schnittstellen und "
     "Systemschnittstellen statt Dateiaustausch im Rechenzentrum aufgebaut."),  # 6 words shared, under the share
], ids=["few-words", "low-share"])
def test_a_line_the_answer_only_touches_is_not_a_candidate(line):
    from applire.services.profile.reconcile.no_figure import switch_candidates

    got = switch_candidates(_gov_profile([line]), list(GOV), answer=RESTATE)
    assert got == {W3: [STRATEGY, APPROVAL]}, got


def test_a_word_inside_a_longer_word_of_the_answer_is_not_shared():
    """Words are matched at a word start, as ``work_still_held`` reads them:
    "Katalog" is not said by "Gesamtkatalog"."""
    from applire.services.profile.reconcile.no_figure import restates

    line = "Katalog, Versionierung, Schnittstellen, Prüfung und Freigabeprozess eingeführt."
    assert restates("Katalog, Versionierung, Schnittstellen, Prüfung und Freigabeprozess habe ich eingeführt.", line)
    assert not restates("Gesamtkatalog, Teilversionierung, Fremdschnittstellen, Vorabprüfung und "
                        "Unterfreigabeprozess eingeführt.", line)


def test_a_restated_line_that_carries_a_figure_is_never_a_candidate():
    from applire.services.profile.reconcile.no_figure import switch_candidates

    figure_line = STRATEGY[:-len(" erarbeitet.")] + " in 18 Monaten erarbeitet."
    pj = _gov_profile()
    pj["work_experience"][0]["responsibilities"][2] = figure_line
    assert switch_candidates(pj, list(GOV), answer=RESTATE) == {W3: [APPROVAL]}


def test_the_concept_match_still_offers_its_lines_beside_the_restated_ones():
    from applire.services.profile.reconcile.no_figure import switch_candidates

    got = switch_candidates(_gov_profile(), ["Python"], answer=RESTATE)
    assert got == {W3: [STRATEGY, APPROVAL], W2: ["Datenstrecken in Python und SQL zwischen Lager und Buchhaltung."]}


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_the_delivered_turn_asks_which_restated_line_has_no_figure(db, door):
    created = await _start2(db, concepts=GOV, profile=_gov_profile())
    r = await door(db, created.session_id, RESTATE, _Provider({"empty_reason": "already_known"}), no_figure=True)
    rec = _rec(r)
    assert rec["recorded"] is False and rec["reason"] == "asked", rec
    assert _live(await _meta(db)) == [], "the switch alone writes nothing in the fallback"
    assert _q(r) == "Für welche dieser Tätigkeiten hast du keine Kennzahl?"
    from applire.services.profile.reconcile.no_figure import cut

    assert _choices(r)[:2] == [cut(STRATEGY), cut(APPROVAL)]
    await door(db, created.session_id, "Für alle genannten", _Provider({}))
    got = sorted((x["entry_id"], x["works"][0]) for x in _live(await _meta(db)))
    assert got == sorted([(W3, STRATEGY), (W3, APPROVAL)])


# ── F-4: a withdrawn record lets the same answer be asked again ────────────────


async def _asks_for(db, text, works):
    """The no_figure asks the engine (the asker) raises for this answer on the
    profile as it now stands — the read of the existing never-asked-again test."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _get_latest
    from applire.services.profile.reconcile.engine import reconcile
    from applire.services.profile.reconcile.ops import RequestConfirmation

    profile = MasterProfileData.model_validate((await _get_latest(db, HARNESS_USER_ID)).profile_json)
    result = await reconcile(profile, {"gap": "MES", "question": "Erzähl mir von der MES-Integration.",
                                       "answer": text}, "interview", _Provider(F._reply(works)), lang="de")
    return [o for o in result.ops if isinstance(o, RequestConfirmation)
            and (o.context or {}).get("kind") == "no_figure"]


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_withdraw_lets_the_same_free_text_answer_be_asked_again(db, door):
    from applire.services.profile import withdraw_no_figure

    created = await F._start(db)
    await door(db, created.session_id, F.ANSWER_ONE, _Provider(F._reply([F.WORK])))
    await door(db, created.session_id, "Ja, festhalten", _Provider({}))
    assert await _asks_for(db, F.ANSWER_ONE, [F.WORK]) == [], "a live record: not asked"
    rid = _live(await _meta(db))[0]["id"]
    await withdraw_no_figure(db, record_id=rid, user_id=HARNESS_USER_ID)
    assert (await _meta(db)).get("no_figure_answered") == []
    asks = await _asks_for(db, F.ANSWER_ONE, [F.WORK])
    assert len(asks) == 1 and asks[0].context["works"] == [F.WORK]


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_withdraw_keeps_a_no_answer_remembered(db, door):
    from applire.services.profile import withdraw_no_figure

    created = await F._start(db)
    await door(db, created.session_id, F.ANSWER_TWO, _Provider(F._reply([F.WORK, F.WORK2])))
    await door(db, created.session_id, F.WORK, _Provider({}))  # one of two: WORK recorded
    rid = _live(await _meta(db))[0]["id"]
    # a separate "no" on another answer stays remembered through the withdraw
    from applire.services.profile import _get_latest
    rec = await _get_latest(db, HARNESS_USER_ID)
    pj = dict(rec.profile_json)
    pj["metadata"] = {**pj["metadata"], "no_figure_answered": [*pj["metadata"]["no_figure_answered"], "nf:a-no-answer"]}
    from tests.support.profile_factory import set_profile_json
    set_profile_json(rec, pj)
    await db.commit()
    await withdraw_no_figure(db, record_id=rid, user_id=HARNESS_USER_ID)
    assert (await _meta(db)).get("no_figure_answered") == ["nf:a-no-answer"]


# ── F-5: a record whose work is gone does not reach the writers ────────────────


def test_a_record_for_a_deleted_or_reworded_work_is_not_rendered_to_writers():
    from applire.services.vault_evidence import render_no_figure_block

    pj = _profile()
    pj["metadata"] = {"unquantified_works": [
        {"id": "a", "entry_id": W2, "works": [MES_LINE], "statement": "Keine Kennzahl.", "source": "gap"},
        {"id": "b", "entry_id": W2, "works": ["das MES an die Laborsysteme betreut"], "statement": "Nicht gemessen.",
         "source": "interview"},
        {"id": "c", "entry_id": "gone", "works": ["Lagerverwaltung umgestellt"], "statement": "Keine Zahl.",
         "source": "interview"},
        {"id": "d", "entry_id": W2, "works": ["Lagerverwaltung umgestellt"], "statement": "Keine Ahnung.",
         "source": "interview"},
    ]}
    block = render_no_figure_block(pj)
    assert MES_LINE in block and "Nicht gemessen." in block  # the line, and a quote of it with an article
    assert "Keine Zahl." not in block, "entry deleted"
    assert "Keine Ahnung." not in block, "work line no longer in the entry"
    pj["work_experience"][1]["responsibilities"] = ["Beratung von Kunden", "MES-Anbindung der Labore verantwortet"]
    assert render_no_figure_block(pj) == "", "the work line was reworded"


# ── two people: neither can withdraw or answer the other's ─────────────────────


@pytest.mark.asyncio
async def test_another_person_cannot_withdraw_or_confirm_a_record(db):
    from applire.services.profile import NoFigureNotFound, resolve_confirmation, withdraw_no_figure
    
    other = uuid.uuid4()
    created = await F._start(db)
    await _web(db, created.session_id, F.ANSWER_ONE, _Provider(F._reply([F.WORK])))
    ask = _asks(await _meta(db))[0]
    db.add(make_master_profile(user_id=other, profile_json={"personal_info": {"name": "Tom Muster"},
                                                            "work_experience": []}))
    await db.commit()
    with pytest.raises(LookupError):
        await resolve_confirmation(ask["confirmation_id"], "Ja, festhalten", db, user_id=other)
    assert _live(await _meta(db)) == []
    await _web(db, created.session_id, "Ja, festhalten", _Provider({}))
    rid = _live(await _meta(db))[0]["id"]
    with pytest.raises((NoFigureNotFound, LookupError)):
        await withdraw_no_figure(db, record_id=rid, user_id=other)
    assert [x["id"] for x in _live(await _meta(db))] == [rid]


# ── the chip's own request: the JSON body over the real route ─────────────────


@pytest.mark.asyncio
async def test_the_chip_request_over_the_http_route_asks_and_says_nothing_was_noted(db):
    """The browser chip is ``no_figure: true`` on POST /api/session/{id}/message;
    the request goes through FastAPI's body parsing, dependencies and response
    model (the web-door tests above call the route function directly)."""
    from unittest.mock import AsyncMock, MagicMock

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers import session as session_router

    created = await _start2(db)
    app = FastAPI()
    app.include_router(session_router.router)
    app.dependency_overrides[get_db] = lambda: db
    provider = _Provider({"empty_reason": "already_known"})
    app.dependency_overrides[session_router._get_provider] = lambda: provider
    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=HARNESS_USER_ID))
    app.dependency_overrides[get_auth_provider] = lambda: auth
    with (
        patch("applire.services.session.question_generator_with_profile", new=_writer()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.post(f"/api/session/{created.session_id}/message",
                              json={"message": NO_FIGURE, "no_figure": True})
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["no_figure_recorded"] == {"recorded": False, "works": [], "reason": "asked"}
            assert body["question"] == Q_LINE
            assert _live(await _meta(db)) == []
            r2 = await ac.post(f"/api/session/{created.session_id}/message",
                               json={"message": "Ja, festhalten", "no_figure": True})
            assert r2.status_code == 422 and r2.json()["detail"] == "no_figure_not_offered"
            r3 = await ac.post(f"/api/session/{created.session_id}/message", json={"message": "Ja, festhalten"})
            assert r3.status_code == 200, r3.text
    assert [x["works"] for x in _live(await _meta(db))] == [[MES_LINE]]

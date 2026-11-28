# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""#856 (ADR-101 amended 2026-11-27; RULINGS M-5a…e) — the stored "no figure"
fact, through the REAL session, reconcile engine, committer and SQLite.

Only the provider (a scripted reconcile reply) and the question writer are
doubles. Doors: the web door (``routers.session.post_message``) and the agent
door (``mcp.server.send_message``). Synthetic persona only.
"""
import copy
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from tests.support.profile_factory import HARNESS_USER_ID, make_master_profile, retire_live_profiles  # noqa: E402

W = "55555555-5555-4555-8555-555555555555"
CID = "cluster-mes"
WORK = "das MES an die Laborsysteme gekoppelt"
WORK2 = "die Schnittstellentests automatisiert"
SAID = "Eine Kennzahl dazu habe ich nicht."
ANSWER_ONE = f"Ich habe {WORK}. {SAID}"
ANSWER_TWO = f"Ich habe {WORK} und {WORK2}. {SAID}"
Q_ONE_DE = f"Für „{WORK}“ hast du keine Kennzahl – so festhalten?"
Q_MANY_DE = "Für welche dieser Tätigkeiten hast du keine Kennzahl?"


@pytest_asyncio.fixture
async def db():
    import importlib
    import pkgutil

    import applire.models  # noqa: F401

    for _m in pkgutil.iter_modules(applire.models.__path__):
        importlib.import_module(f"applire.models.{_m.name}")
    from applire.db.session import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _row(concept, status="gap"):
    return {"concept": concept, "surface_forms": [concept], "sources": ["required"], "fit_weight": 1.0,
            "status": status, "evidence": "", "claimable": False}


async def _seed(db):
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from tests.support.owners_3c import link_job

    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex, raw_text="Integrationsleitung Laborsysteme. MES, LIMS.",
        role_title="Integrationsleitung", required_skills=["MES"], nice_to_have_skills=[], keywords=[],
        seniority_level="Senior", company_culture_signals=[], language_requirement="Deutsch",
        jd_language="de",
    )
    await retire_live_profiles(db)
    profile = make_master_profile(profile_json={
        "personal_info": {"name": "Lena Beispiel", "email": "lena@example.de"},
        "work_experience": [{
            "id": W, "company": "Beispiel Diagnostik GmbH", "role": "Leitung Labor-IT",
            "start_date": "2019-01", "responsibilities": ["Leitung der Labor-IT"],
            "achievements": ["Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt"],
        }],
    })
    db.add_all([job, profile])
    await db.flush()
    db.add(GapAnalysis(
        job_analysis_id=job.id, profile_id=profile.id, match_score=0.4, critical_gaps=[], minor_gaps=[],
        strengths=[], keyword_gaps=[], category_a=[], category_b=[], category_c=["MES"],
        keyword_ledger=[_row("MES")],
        gap_clusters=[{"id": CID, "label": "MES-Integration", "category": "C", "gaps": ["MES"],
                       "jd_skills": ["MES"], "jd_context": "", "coverage": "open",
                       "outcome": {"asked": 0, "covered": [], "declined": [], "session_ids": []}}],
    ))
    await db.commit()
    try:
        await link_job(db, job.id)
        await db.commit()
    except Exception:  # noqa: BLE001 — older helper shape; the session owns the job either way
        await db.rollback()
    return job


class _Provider:
    """The reconcile call answers ``reply``; every other call a harmless default."""

    def __init__(self, reply):
        self.reply = {"ops": [], "ambiguities": [], "denials": [], **reply}
        self.reconcile_calls = 0

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            self.reconcile_calls += 1
            return copy.deepcopy(self.reply)
        return {"approved": True}

    async def acomplete(self, prompt, **kw):
        return "unused"


def _reply(works, *, bullet=True):
    ops = [{"op": "add_bullets", "target": W, "achievements": [w[0].upper() + w[1:] for w in works]}] if bullet else []
    return {"ops": ops, "no_figure": [{"target": W, "works": list(works), "words": SAID}]}


def _writer():
    async def _gen(state, profile, provider, **kwargs):
        return {"question": "Erzähl mir von der MES-Integration.", "choices": []}
    return AsyncMock(side_effect=_gen)


async def _start(db, job=None):
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    job_id = job or (await _seed(db)).id
    _start.job = job_id
    with patch("applire.services.session.question_generator_with_profile", new=_writer()):
        return await create_session(
            SessionCreateRequest(job_id=job_id, mode="targeted", target_gap=CID), db, _Provider({}),
            user_id=HARNESS_USER_ID,
        )


def _user():
    u = MagicMock()
    u.id = HARNESS_USER_ID
    return u


async def _web(db, sid, text, provider, *, no_figure=False):
    from applire.routers.session import post_message
    from applire.schemas.session import SessionMessageRequest

    with (
        patch("applire.services.session.question_generator_with_profile", new=_writer()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        return await post_message(sid, SessionMessageRequest(message=text, no_figure=no_figure), db, provider, _user())


async def _agent(db, sid, text, provider, *, no_figure=False):
    from applire.mcp import server

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider", return_value=provider),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=HARNESS_USER_ID)),
        patch("applire.services.session.question_generator_with_profile", new=_writer()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        return await server.send_message(session_id=str(sid), message=text, no_figure=no_figure)


def _q(resp):
    return resp["question"] if isinstance(resp, dict) else resp.question


def _choices(resp):
    return (resp.get("choices") if isinstance(resp, dict) else resp.choices) or []


async def _meta(db):
    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    live = [r for r in rows if (r.profile_json or {}).get("work_experience")]
    return (live[-1].profile_json or {}).get("metadata") or {}


def _live(meta):
    return [r for r in meta.get("unquantified_works") or [] if not r.get("withdrawn_at")]


DOORS = [_web, _agent]


# ── the free-text path: one question, only a yes writes (M-5d / M-5e) ──────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_one_work_asks_the_ruled_question_and_yes_writes_one_record(db, door):
    created = await _start(db)
    r1 = await door(db, created.session_id, ANSWER_ONE, _Provider(_reply([WORK])))
    assert _q(r1) == Q_ONE_DE
    assert _choices(r1) == ["Ja, festhalten", "Nein"]
    assert _live(await _meta(db)) == [], "nothing is written before the person's yes"
    await door(db, created.session_id, "Ja, festhalten", _Provider({}))
    live = _live(await _meta(db))
    assert len(live) == 1
    assert live[0]["works"] == [WORK] and live[0]["statement"] == SAID and live[0]["entry_id"] == W


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_all_writes_one_record_per_named_work_with_the_persons_sentence(db, door):
    created = await _start(db)
    r1 = await door(db, created.session_id, ANSWER_TWO, _Provider(_reply([WORK, WORK2])))
    assert _q(r1) == Q_MANY_DE
    assert _choices(r1) == [WORK, WORK2, "Für alle genannten", "Für keine davon"]
    await door(db, created.session_id, "Für alle genannten", _Provider({}))
    live = _live(await _meta(db))
    assert sorted(r["works"][0] for r in live) == sorted([WORK, WORK2])
    assert all(r["statement"] == SAID and len(r["works"]) == 1 for r in live)


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_one_of_several_works_writes_only_that_work(db, door):
    created = await _start(db)
    await door(db, created.session_id, ANSWER_TWO, _Provider(_reply([WORK, WORK2])))
    await door(db, created.session_id, WORK2, _Provider({}))
    assert [r["works"] for r in _live(await _meta(db))] == [[WORK2]]


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
@pytest.mark.parametrize("answer,works", [("Nein", [WORK]), ("Für keine davon", [WORK, WORK2])],
                         ids=["no", "none"])
async def test_no_and_none_write_nothing_and_the_answer_is_never_asked_again(db, door, answer, works):
    created = await _start(db)
    text = ANSWER_ONE if len(works) == 1 else ANSWER_TWO
    await door(db, created.session_id, text, _Provider(_reply(works)))
    await door(db, created.session_id, answer, _Provider({}))
    meta = await _meta(db)
    assert _live(meta) == []
    assert len(meta.get("no_figure_answered") or []) == 1
    # the same answer again, on the profile that now holds the answer: the
    # reconciler's identical reply raises no question (the engine is the asker)
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _get_latest
    from applire.services.profile.reconcile.engine import reconcile
    from applire.services.profile.reconcile.ops import RequestConfirmation

    profile = MasterProfileData.model_validate((await _get_latest(db, HARNESS_USER_ID)).profile_json)
    result = await reconcile(profile, {"gap": "MES", "question": "Erzähl mir von der MES-Integration.",
                                       "answer": text}, "interview", _Provider(_reply(works)), lang="de")
    asks = [o for o in result.ops if isinstance(o, RequestConfirmation)
            and (o.context or {}).get("kind") == "no_figure"]
    assert asks == []


@pytest.mark.asyncio
async def test_a_reworded_work_fails_the_code_check_and_nothing_is_asked(db):
    created = await _start(db)
    reworded = {"ops": [], "no_figure": [{"target": W, "works": ["die Kopplung des MES"], "words": SAID}]}
    r = await _web(db, created.session_id, ANSWER_ONE, _Provider(reworded))
    assert _q(r) != Q_ONE_DE
    assert (await _meta(db)).get("pending_confirmations") in (None, [])


# ── the switch (M-5a) ─────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_the_switch_notes_the_lines_the_answer_wrote(db, door):
    created = await _start(db)
    assert created.no_figure_allowed is not False
    reply = {"ops": [{"op": "add_bullets", "target": W, "achievements": ["MES an die Laborsysteme gekoppelt"]}]}
    r = await door(db, created.session_id, f"Ich habe {WORK}.", _Provider(reply), no_figure=True)
    rec = r["no_figure_recorded"] if isinstance(r, dict) else r.no_figure_recorded.model_dump()
    assert rec["recorded"] is True and rec["works"] == ["MES an die Laborsysteme gekoppelt"]
    live = _live(await _meta(db))
    assert len(live) == 1 and live[0]["entry_id"] == W and live[0]["statement"] == f"Ich habe {WORK}."
    assert live[0]["source"] == ("agent" if door is _agent else "gap")


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_the_switch_with_the_same_words_in_the_answer_asks_nothing_more(db, door):
    """The switch is the person's yes: an answer that also SAYS it has no
    figure is noted once and is never asked about again in the same turn
    (found on the real walk, M-9 step 4: the record was written and the next
    turn asked "… so festhalten?" about the same work)."""
    created = await _start(db)
    reply = _reply([WORK])
    reply["ops"] = [{"op": "add_bullets", "target": W, "responsibilities": ["MES an die Laborsysteme gekoppelt"]}]
    r = await door(db, created.session_id, ANSWER_ONE, _Provider(reply), no_figure=True)
    rec = r["no_figure_recorded"] if isinstance(r, dict) else r.no_figure_recorded.model_dump()
    assert rec["recorded"] is True
    assert _q(r) != Q_ONE_DE
    meta = await _meta(db)
    assert [c for c in meta.get("pending_confirmations") or [] if (c.get("context") or {}).get("kind") == "no_figure"] == []
    assert len(_live(meta)) == 1


@pytest.mark.asyncio
async def test_the_switch_falls_back_to_the_held_lines_the_question_names(db):
    created = await _start(db)
    # the answer adds nothing (the work is already held); the concept "MES" names no held line here
    r = await _web(db, created.session_id, "Das kennst du schon.", _Provider({"empty_reason": "already_known"}),
                   no_figure=True)
    assert r.no_figure_recorded.recorded is False and r.no_figure_recorded.reason == "no_work_in_answer"
    assert _live(await _meta(db)) == []


@pytest.mark.asyncio
async def test_the_switch_is_refused_on_a_confirmation_turn_at_both_doors(db):
    from fastapi import HTTPException

    created = await _start(db)
    await _web(db, created.session_id, ANSWER_ONE, _Provider(_reply([WORK])))
    with pytest.raises(HTTPException) as web_exc:
        await _web(db, created.session_id, "Ja, festhalten", _Provider({}), no_figure=True)
    assert web_exc.value.status_code == 422 and web_exc.value.detail == "no_figure_not_offered"
    with pytest.raises(Exception) as agent_exc:
        await _agent(db, created.session_id, "Ja, festhalten", _Provider({}), no_figure=True)
    assert "no_figure applies to a gap question only" in str(agent_exc.value)
    assert _live(await _meta(db)) == [], "a refused turn writes nothing"


# ── the schema seam: committer → load → dump → the MCP profile read ───────


@pytest.mark.asyncio
async def test_a_record_written_by_the_committer_survives_load_dump_and_the_mcp_read(db):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _get_latest
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import RecordNoFigure

    await _seed(db)
    record = await _get_latest(db, HARNESS_USER_ID)
    await commit_ops(
        db, [RecordNoFigure(entry_id=W, works=[WORK], statement=SAID, source="interview")],
        CommitProvenance(source="interview", intake="no_figure_switch", actor="candidate"),
        record=record, grounding=None, snapshot=None,
    )
    await db.commit()
    loaded = MasterProfileData.model_validate((await _get_latest(db, HARNESS_USER_ID)).profile_json)
    assert [r.works for r in loaded.metadata.unquantified_works] == [[WORK]]
    again = MasterProfileData.model_validate(loaded.model_dump(mode="json"))
    assert again.metadata.unquantified_works[0].statement == SAID

    from applire.mcp import server

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=HARNESS_USER_ID)),
    ):
        out = await server.get_profile()
    works = [r["works"] for r in out["profile"]["metadata"]["unquantified_works"]]
    assert works == [[WORK]]


# ── the profile card's withdraw (M-5c) ────────────────────────────────────


@pytest.mark.asyncio
async def test_withdraw_marks_the_record_and_no_reader_sees_it_again(db):
    from applire.routers.profile import withdraw_no_figure_endpoint
    from applire.schemas.profile import WithdrawNoFigureRequest
    from applire.services.figure_placement import _no_figure_records
    from applire.services.vault_evidence import render_no_figure_block

    created = await _start(db)
    await _web(db, created.session_id, ANSWER_ONE, _Provider(_reply([WORK])))
    await _web(db, created.session_id, "Ja, festhalten", _Provider({}))
    rid = _live(await _meta(db))[0]["id"]
    out = await withdraw_no_figure_endpoint(WithdrawNoFigureRequest(id=rid), db, _user())
    pj = out.profile.model_dump(mode="json")
    rec = pj["metadata"]["unquantified_works"][0]
    assert rec["withdrawn_at"], "kept in the history, marked"
    assert render_no_figure_block(pj) == ""
    assert _no_figure_records(pj, {W}) == []
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await withdraw_no_figure_endpoint(WithdrawNoFigureRequest(id=rid), db, _user())
    assert exc.value.status_code == 409


# ── the no-example slot never asks its follow-up about a figure (Lead I's note) ──


def test_a_missing_figure_named_as_no_example_item_is_not_an_item():
    from applire.services.profile.reconcile.no_figure import is_missing_figure_item

    for figure in ("Kennzahl als Ergebnis", "messbares Ergebnis", "eine genaue Zahl", "a measured result"):
        assert is_missing_figure_item(figure)
    for item in ("Lieferantenbewertung", "Kennzahlensysteme", "KPI-Reporting", "Make-or-buy-Entscheidungen"):
        assert not is_missing_figure_item(item)


def test_the_ruled_wording_in_both_languages():
    from applire.services.profile.reconcile.confirmations import no_figure_confirmation

    one = no_figure_confirmation(context={"kind": "no_figure", "works": [WORK]})
    assert one.question_i18n == {"de": Q_ONE_DE, "en": f"You have no figure for “{WORK}” – shall I note that?"}
    assert one.options_i18n == [{"de": "Ja, festhalten", "en": "Yes, note it"}, {"de": "Nein", "en": "No"}]
    assert one.option_keys == ["yes", "no"]
    many = no_figure_confirmation(context={"kind": "no_figure", "works": [WORK, WORK2]})
    assert many.question_i18n == {"de": Q_MANY_DE, "en": "Which of these do you have no figure for?"}
    assert [o["en"] for o in many.options_i18n][-2:] == ["For all of them", "None of these"]
    assert many.option_keys == ["work:0", "work:1", "all", "none"]
    long = "x" * 200
    cut = no_figure_confirmation(context={"kind": "no_figure", "works": [long, WORK]}).options_i18n[0]["de"]
    assert len(cut) <= 82


@pytest.mark.asyncio
async def test_a_figure_listed_as_no_example_gets_no_follow_up(db):
    """Lead I's note on #853: the model sometimes lists the missing figure
    itself under ``no_example``; the session never asks "Hast du damit
    gearbeitet …?" about it (the engine drops it; the session skips it too)."""
    created = await _start(db)
    reply = {"ops": [{"op": "add_bullets", "target": W, "achievements": ["MES an die Laborsysteme gekoppelt"]}],
             "no_example": ["Kennzahl als Ergebnis"]}
    r = await _web(db, created.session_id, ANSWER_ONE, _Provider(reply))
    # RULING I-6: the line may carry the item in front — match its ruled ending.
    assert not (r.question or "").endswith("Hast du damit gearbeitet, auch ohne konkretes Beispiel?")

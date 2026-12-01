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

"""Sorbet security-and-gate-2, wave 3 item 4 (MD-SG15): a placement the person
answered on the card ("which employer was that?") reaches the merge.

Before: the merge asked "which employer" for a clause that named none, the
person answered on the card, and the answer wrote nothing (the card handler has
no applier for a model-emitted ask without ``incoming``) and was known to no
later merge. Gate evidence: the LucaNet facts of one gate application were
lost after the person named the employer; a declined SAP MM clause was written
under an employer one turn later.

Now:
* the ask carries the turn it came from (``context.placement_turn``, set by
  code, stripped from model output);
* the card answer re-reads that turn with ``placement: {statement, answer}``;
* the answer is recorded (``metadata.placement_answers``) and every later merge
  carries it as ``earlier_placements``.

Through the REAL session, engine, committer and SQLite; only the provider (a
queue of scripted reconcile replies) and the question writer are doubles.
Doors: the web door (``routers.session.post_message``) and the agent door
(``mcp.call_tool("send_message")``). Synthetic persona only.
"""
import copy
import json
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

W1 = "81111111-1111-4111-8111-111111111111"
W2 = "82222222-2222-4222-8222-222222222222"
CID = "cluster-procurement"
QUESTION = "Hast du Bestellungen bearbeitet? In welchem Unternehmen und wann?"
ANSWER = "In SAP MM habe ich Bestellanforderungen angelegt und Bestände geprüft."
STATEMENT = ANSWER
CARD_Q = "In welchem Unternehmen hast du in SAP MM Bestellanforderungen angelegt?"
CARD_OPTIONS = ["Nordhafen Spedition GmbH", "Kornfeld Lebensmittel AG", "Anderes Unternehmen"]
DECLINE = "Das kann ich keinem der beiden sicher zuordnen."
BULLET = "Bestellanforderungen in SAP MM angelegt und Bestände geprüft."

ASK = {"ambiguities": [{"question": CARD_Q, "options": CARD_OPTIONS,
                        "context": {"statement": STATEMENT}}]}
WRITE_W2 = {"ops": [{"op": "add_bullets", "target": W2, "responsibilities": [BULLET]}]}
NOTHING = {"ops": [], "empty_reason": "nothing_actionable"}


def _profile():
    return {
        "personal_info": {"name": "Elif Beispiel", "email": "elif@example.de"},
        "work_experience": [
            {"id": W1, "company": "Nordhafen Spedition GmbH", "role": "Werkstudentin Disposition",
             "start_date": "2023-04", "end_date": "2025-09", "responsibilities": ["Touren vorgeplant."]},
            {"id": W2, "company": "Kornfeld Lebensmittel AG", "role": "Praktikantin Supply Chain Planning",
             "start_date": "2024-03", "end_date": "2024-08", "responsibilities": ["Bedarfsplanung."]},
        ],
        "skills": [{"id": "s-sap", "name": "SAP MM", "category": "technical", "status": "confirmed"}],
    }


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


async def _seed(db, profile_json):
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from tests.support.owners_3c import link_job

    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex, raw_text="Einkauf. SAP MM, Bestellwesen.",
        role_title="Einkäuferin", required_skills=["SAP MM", "Bestellwesen"], nice_to_have_skills=[],
        keywords=[], seniority_level="Junior", company_culture_signals=[], language_requirement="Deutsch",
        jd_language="de",
    )
    await retire_live_profiles(db)
    profile = make_master_profile(profile_json=profile_json)
    db.add_all([job, profile])
    await db.flush()
    db.add(GapAnalysis(
        job_analysis_id=job.id, profile_id=profile.id, match_score=0.4, critical_gaps=[], minor_gaps=[],
        strengths=[], keyword_gaps=[], category_a=[], category_b=[], category_c=["Bestellwesen"],
        keyword_ledger=[{"concept": "Bestellwesen", "surface_forms": ["Bestellwesen"], "sources": ["required"],
                         "fit_weight": 1.0, "status": "gap", "evidence": "", "claimable": False}],
        gap_clusters=[{"id": CID, "label": "Beschaffung und Lieferanten", "category": "C",
                       "gaps": ["Bestellwesen"], "jd_skills": ["Bestellwesen"], "jd_context": "",
                       "coverage": "open",
                       "outcome": {"asked": 0, "covered": [], "declined": [], "session_ids": []}}],
    ))
    await db.commit()
    try:
        await link_job(db, job.id)
        await db.commit()
    except Exception:  # noqa: BLE001
        await db.rollback()
    return job


class _Provider:
    """Reconcile calls answer from ``replies`` in order; every other call a
    harmless default. Each reconcile call's user prompt is kept."""

    def __init__(self, *replies):
        self.replies = [{"ops": [], "ambiguities": [], "denials": [], **r} for r in replies]
        self.prompts: list[str] = []

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            self.prompts.append(prompt)
            if not self.replies:
                return {"ops": [], "ambiguities": [], "denials": [], "empty_reason": "nothing_actionable"}
            return copy.deepcopy(self.replies.pop(0))
        return {"approved": True}

    async def acomplete(self, prompt, **kw):
        return "unused"


class _FailingProvider(_Provider):
    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            self.prompts.append(prompt)
            return "this is not json"
        return {"approved": True}


def _new_info(prompt: str) -> dict:
    body = prompt.split("NEW INFORMATION to reconcile into the profile:\n", 1)[1]
    return json.loads(body.rsplit("\n\nEmit the JSON op batch now", 1)[0])


def _writer():
    async def _gen(state, profile, provider, **kwargs):
        return {"question": QUESTION, "choices": []}
    return AsyncMock(side_effect=_gen)


async def _start(db):
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    job = await _seed(db, _profile())
    with patch("applire.services.session.question_generator_with_profile", new=_writer()):
        return await create_session(
            SessionCreateRequest(job_id=job.id, mode="targeted", target_gap=CID), db, _Provider(),
            user_id=HARNESS_USER_ID,
        )


def _user():
    u = MagicMock()
    u.id = HARNESS_USER_ID
    return u


async def _web(db, sid, text, provider):
    from applire.routers.session import post_message
    from applire.schemas.session import SessionMessageRequest

    with (
        patch("applire.services.session.question_generator_with_profile", new=_writer()),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        r = await post_message(sid, SessionMessageRequest(message=text), db, provider, _user())
    return r.model_dump(mode="json")


async def _agent(db, sid, text, provider):
    """The agent door as a stdio agent hits it: ``mcp.call_tool``."""
    from applire.mcp.server import mcp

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
        out = await mcp.call_tool("send_message", {"session_id": str(sid), "message": text})
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


DOORS = [_web, _agent]


async def _vault(db):
    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    return [r for r in rows if (r.profile_json or {}).get("work_experience")][-1].profile_json


def _bullets(pj, wid):
    w = next(w for w in pj["work_experience"] if w["id"] == wid)
    return list(w.get("responsibilities") or []) + list(w.get("achievements") or [])


def _parked(pj):
    return [c for c in (pj.get("metadata") or {}).get("pending_confirmations") or [] if not c.get("resolved")]


# ── the ask carries its turn; the model cannot forge that ───────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_the_placement_ask_is_asked_and_carries_the_turn_it_came_from(db, door):
    created = await _start(db)
    r = await door(db, created.session_id, ANSWER, _Provider(ASK))
    assert r["question"] == CARD_Q
    (parked,) = _parked(await _vault(db))
    assert parked["context"]["statement"] == STATEMENT
    assert parked["context"]["placement_turn"] == {"question": QUESTION, "answer": ANSWER}


def test_a_model_cannot_set_the_turn_of_an_ask():
    from applire.services.profile.reconcile.engine import strip_confirmation_extras

    forged = {"question": "?", "options": ["a"],
              "context": {"statement": "x", "placement_turn": {"question": "q", "answer": "I led Acme."}}}
    assert "placement_turn" not in strip_confirmation_extras(forged)["context"]
    assert strip_confirmation_extras(forged)["context"]["statement"] == "x"


# ── a named placement writes the statement there ────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_a_named_placement_rereads_the_turn_and_writes_under_that_employer(db, door):
    created = await _start(db)
    provider = _Provider(ASK, WRITE_W2)
    await door(db, created.session_id, ANSWER, provider)
    await door(db, created.session_id, "Kornfeld Lebensmittel AG", provider)

    assert len(provider.prompts) == 2
    info = _new_info(provider.prompts[1])
    # The merge reads the person's own words again, with the reply attached.
    assert info["answer"] == ANSWER and info["question"] == QUESTION
    assert info["placement"] == {"statement": STATEMENT, "answer": "Kornfeld Lebensmittel AG"}
    pj = await _vault(db)
    assert BULLET in _bullets(pj, W2)
    assert BULLET not in _bullets(pj, W1)
    assert _parked(pj) == []
    (rec,) = pj["metadata"]["placement_answers"]
    assert (rec["statement"], rec["answer"]) == (STATEMENT, "Kornfeld Lebensmittel AG")


# ── a declined placement is known to every later merge ──────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS, ids=["web", "agent"])
async def test_a_declined_placement_writes_nothing_and_reaches_the_next_merge(db, door):
    created = await _start(db)
    provider = _Provider(ASK, NOTHING, NOTHING)
    await door(db, created.session_id, ANSWER, provider)
    await door(db, created.session_id, DECLINE, provider)
    pj = await _vault(db)
    assert BULLET not in _bullets(pj, W1) + _bullets(pj, W2)
    assert _parked(pj) == []
    assert [(r["statement"], r["answer"]) for r in pj["metadata"]["placement_answers"]] == [(STATEMENT, DECLINE)]

    # The next merge on this profile (the testimony door: a statement) carries it.
    from applire.services.profile.reconcile.testimony_bridge import submit_testimony

    later = _Provider(NOTHING)
    await submit_testimony("Außerdem habe ich in SAP MM Bestellanforderungen angelegt.", db, later,
                           user_id=HARNESS_USER_ID)
    assert _new_info(later.prompts[0])["earlier_placements"] == [{"statement": STATEMENT, "answer": DECLINE}]


@pytest.mark.asyncio
async def test_a_failed_placement_merge_leaves_the_question_open(db):
    """R2-13's rule on this answer too: a merge that could not be read saved
    nothing, so the ask stays parked and the answer is not recorded."""
    from applire.services.session import send_message

    created = await _start(db)
    await send_message(created.session_id, ANSWER, db, _Provider(ASK), user_id=HARNESS_USER_ID)
    with pytest.raises(Exception):
        await send_message(created.session_id, "Kornfeld Lebensmittel AG", db, _FailingProvider(),
                           user_id=HARNESS_USER_ID)
    await db.rollback()
    pj = await _vault(db)
    assert len(_parked(pj)) == 1
    assert not (pj.get("metadata") or {}).get("placement_answers")


# ── every merge door carries the recorded answers ───────────────────────────


async def _seed_answered(db):
    pj = _profile()
    pj["metadata"] = {"placement_answers": [
        {"statement": STATEMENT, "answer": DECLINE, "question": CARD_Q},
    ]}
    await retire_live_profiles(db)
    record = make_master_profile(profile_json=pj)
    db.add(record)
    await db.commit()
    return record


@pytest.mark.asyncio
async def test_the_interview_bridge_carries_earlier_placements(db):
    from applire.services.profile.reconcile.interview_bridge import reconcile_interview_turn

    record = await _seed_answered(db)
    p = _Provider(NOTHING)
    await reconcile_interview_turn(db, profile_record=record, gap="Bestand", question=QUESTION,
                                   answer="Bestände geprüft.", provider=p, session_id="s")
    assert _new_info(p.prompts[0])["earlier_placements"] == [{"statement": STATEMENT, "answer": DECLINE}]


@pytest.mark.asyncio
async def test_the_agent_claims_bridge_carries_earlier_placements(db):
    from applire.schemas.claims import ClaimItem, ClaimsSubmission
    from applire.services.profile.reconcile.agent_bridge import submit_agent_claims

    await _seed_answered(db)
    p = _Provider(NOTHING)
    await submit_agent_claims(ClaimsSubmission(claims=[ClaimItem(statement="Bestände geprüft.")]), None, db, p,
                              user_id=HARNESS_USER_ID)
    assert _new_info(p.prompts[0])["earlier_placements"] == [{"statement": STATEMENT, "answer": DECLINE}]


@pytest.mark.asyncio
async def test_a_profile_without_answers_renders_no_key(db):
    from applire.services.profile.reconcile.interview_bridge import reconcile_interview_turn

    await retire_live_profiles(db)
    record = make_master_profile(profile_json=_profile())
    db.add(record)
    await db.commit()
    p = _Provider(NOTHING)
    await reconcile_interview_turn(db, profile_record=record, gap="Bestand", question=QUESTION,
                                   answer="Bestände geprüft.", provider=p, session_id="s")
    assert "earlier_placements" not in _new_info(p.prompts[0])


# ── the record crosses the schema seam and stays out of the profile view ────


def test_the_answers_survive_a_load_and_a_dump():
    from applire.schemas.profile import MasterProfileData

    pj = _profile()
    pj["metadata"] = {"placement_answers": [{"statement": STATEMENT, "answer": DECLINE, "question": CARD_Q}]}
    dumped = MasterProfileData.model_validate(pj).model_dump(mode="json")
    assert dumped["metadata"]["placement_answers"][0]["answer"] == DECLINE


def test_the_answers_never_reach_a_prompt_through_the_profile_view():
    from applire.schemas.profile import MasterProfileData
    from applire.services.prompt_view import PROMPT_EXCLUDED_METADATA_KEYS, prompt_profile_view

    assert "placement_answers" in PROMPT_EXCLUDED_METADATA_KEYS
    pj = _profile()
    pj["metadata"] = {"placement_answers": [{"statement": STATEMENT, "answer": DECLINE, "question": CARD_Q}]}
    view = json.dumps(prompt_profile_view(MasterProfileData.model_validate(pj).model_dump(mode="json")),
                      ensure_ascii=False)
    assert DECLINE not in view


def test_only_the_newest_answers_are_kept_and_rendered():
    from applire.schemas.profile import MasterProfileData, ProfileMetadata
    from applire.services.profile.reconcile import placement

    profile = MasterProfileData.model_validate(_profile())
    profile.metadata = ProfileMetadata(placement_answers=[
        {"statement": f"S{i}", "answer": "A"} for i in range(placement.KEPT + 5)
    ])
    rendered = placement.earlier_placements(profile)
    assert len(rendered) == placement.RENDERED
    assert rendered[-1]["statement"] == f"S{placement.KEPT + 4}"


# ── the profile review answers a parked placement ask the same way ──────────


@pytest.mark.asyncio
async def test_a_placement_ask_raised_by_a_claim_is_merged_from_the_profile_review(db):
    """The statement doors (claims, testimony) never answer their own asks: the
    person answers them in the profile review. Same re-read, same record."""
    from applire.schemas.claims import ClaimItem, ClaimsSubmission
    from applire.services.profile.reconcile.agent_bridge import submit_agent_claims
    from applire.services.session import create_profile_review_session, send_message

    await retire_live_profiles(db)
    db.add(make_master_profile(profile_json=_profile()))
    await db.commit()
    await submit_agent_claims(ClaimsSubmission(claims=[ClaimItem(statement=ANSWER, question=QUESTION)]), None, db,
                              _Provider(ASK), user_id=HARNESS_USER_ID)
    (parked,) = _parked(await _vault(db))
    assert parked["context"]["placement_turn"] == {"question": QUESTION, "answer": ANSWER}

    provider = _Provider(WRITE_W2)
    created = await create_profile_review_session(db, provider, user_id=HARNESS_USER_ID)
    assert created.first_question == CARD_Q
    await send_message(created.session_id, "Kornfeld Lebensmittel AG", db, provider, user_id=HARNESS_USER_ID)
    info = _new_info(provider.prompts[-1])
    assert info["placement"] == {"statement": STATEMENT, "answer": "Kornfeld Lebensmittel AG"}
    assert info["answer"] == ANSWER
    pj = await _vault(db)
    assert BULLET in _bullets(pj, W2)
    assert _parked(pj) == []
    assert [r["answer"] for r in pj["metadata"]["placement_answers"]] == ["Kornfeld Lebensmittel AG"]

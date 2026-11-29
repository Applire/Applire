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

"""#853 shape 1 + 2 at the interview session (real ``send_message`` path).

The reconciler is a faithful double (``test_gap_followups_session`` pattern)
that can report ``no_example`` / ``refused_denials`` and records its kwargs.

Run:
    LLM_PROVIDER=mistral DATABASE_URL=sqlite+aiosqlite:///:memory: PYTHONPATH=backend \\
      python3 -m pytest tests/unit/test_853_no_example_session.py -q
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

from tests.support.profile_factory import make_master_profile, retire_live_profiles  # noqa: E402

_INFRA = "cluster-infra"
_API = "cluster-api"
_PER_GAP = 2  # INTERVIEW_MAX_QUESTIONS_PER_GAP default — asserted below


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base
    import applire.models.application  # noqa: F401
    import applire.models.color_profile  # noqa: F401
    import applire.models.company  # noqa: F401
    import applire.models.cover_letter  # noqa: F401
    import applire.models.cv  # noqa: F401
    import applire.models.flow  # noqa: F401
    import applire.models.gap  # noqa: F401
    import applire.models.job  # noqa: F401
    import applire.models.profile  # noqa: F401
    import applire.models.session  # noqa: F401
    import applire.models.user  # noqa: F401
    import applire.models.user_settings  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _row(concept: str, status: str = "gap", *, claimable: bool = False, sources=("required",)):
    return {
        "concept": concept, "surface_forms": [concept], "sources": list(sources),
        "fit_weight": 1.0, "status": status, "evidence": "" if not claimable else "cv",
        "claimable": claimable,
    }


def _cluster(cid: str, label: str, members: list[str], *, category: str = "C", outcome=None,
             coverage: str = "open") -> dict:
    return {
        "id": cid, "label": label, "category": category, "gaps": list(members),
        "jd_skills": list(members), "jd_context": "",
        "outcome": outcome or {"asked": 0, "covered": [], "declined": [], "session_ids": []},
        "coverage": coverage,
    }


async def _seed(db, *, clusters=None, ledger=None, jd_language="en"):
    """Job + profile + ONE analysis row carrying a keyword ledger and clusters."""
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis

    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex,
        raw_text="Platform Engineer. Requirements: Kubernetes, Terraform, FastAPI.",
        role_title="Platform Engineer",
        required_skills=["Kubernetes", "Terraform", "FastAPI"],
        nice_to_have_skills=[], keywords=[], seniority_level="Senior",
        company_culture_signals=[], language_requirement="English", jd_language=jd_language,
    )
    await retire_live_profiles(db)  # one live vault per owner (ADR-092 cl. 2)
    profile = make_master_profile(profile_json={
        "personal_info": {"name": "Mara Test", "email": "mara@example.de"},
        "skills": [{"name": "Python", "category": "technical"}],
        "work_experience": [{"company": "Acme GmbH", "role": "Engineer", "start_date": "2020-01"}],
    })
    db.add_all([job, profile])
    await db.flush()
    row = GapAnalysis(
        job_analysis_id=job.id, profile_id=profile.id, match_score=0.4,
        critical_gaps=[], minor_gaps=[], strengths=["Python"], keyword_gaps=[],
        category_a=["Python"], category_b=[], category_c=["Kubernetes", "Terraform", "FastAPI"],
        keyword_ledger=ledger if ledger is not None else [
            _row("Python", "direct", claimable=True),
            _row("Kubernetes"), _row("Terraform"), _row("FastAPI"),
        ],
        gap_clusters=clusters if clusters is not None else [
            _cluster(_INFRA, "Cloud infrastructure", ["Kubernetes", "Terraform"]),
            _cluster(_API, "API development", ["FastAPI"]),
        ],
    )
    db.add(row)
    await db.commit()
    return job, profile, row


def _writing_bridge(*, add_skills=(), deny=(), addressed=None, no_example=(), refused_denials=(),
                    no_write_receipt=None, replace_proposals=(), confirm=False):
    """A faithful ``reconcile_interview_turn`` double: it WRITES the vault it
    reports (skills added / denials recorded), returns the turn result and
    records every call's kwargs on ``.calls``."""
    from applire.models.profile import authorized_profile_write
    from applire.schemas.profile import FieldChange
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

    calls: list[dict] = []

    async def _run(db, *, profile_record, **kwargs):
        calls.append(kwargs)
        pj = copy.deepcopy(profile_record.profile_json)
        changes = []
        for name in add_skills:
            pj.setdefault("skills", []).append({"name": name, "category": "technical"})
            changes.append(FieldChange(section="skills", field=name, action="added", new_value=name))
        if deny:
            meta = pj.setdefault("metadata", {})
            meta.setdefault("denied_concepts", [])
            for concept in deny:
                meta["denied_concepts"].append({
                    "concept": concept, "statement": f"I have never used {concept}.",
                    "source": "interview", "date": "2026-09-23", "denial_level": "direct",
                })
        with authorized_profile_write():
            profile_record.profile_json = pj
        await db.flush()
        return InterviewTurnResult(
            profile_dict=pj,
            changes=changes,
            addressed=bool(changes) if addressed is None else addressed,
            denial_recorded=bool(deny),
            denied_concepts=list(deny),
            refused_denials=list(refused_denials),
            no_example=list(no_example),
            no_write_receipt=no_write_receipt,
            replace_proposals=[dict(p) for p in replace_proposals],
            pending_confirmations=[_CONFIRMATION()] if confirm else [],
        )

    mock = AsyncMock(side_effect=_run)
    mock.calls = calls
    return mock


def _CONFIRMATION():
    """A skill-merge confirmation, as the reconciler raises one (delivery danielw)."""
    from applire.services.profile.reconcile.ops import RequestConfirmation

    return RequestConfirmation(
        question="Add 'Offset bookkeeping' as a separate skill?",
        options=["Add it as a separate skill", "Neither — don't add it"],
        context={"incoming": "Offset bookkeeping"},
    )


#: A bullet-replace proposal the turn queues right after its cluster (delivery daniel3).
_REPLACE = {"entry_id": "w-1", "field": "responsibilities", "held": "Ran the Kafka pipeline.",
            "new": "Ran the Kafka pipeline with 6 topics.", "proposal": "Ran the Kafka pipeline with 6 topics.",
            "absorbs": True, "path": "reviewer"}


def _writer(*questions):
    """The question writer double: returns the given questions in order and
    records every call's kwargs."""
    seq = list(questions) or ["Next question?"]
    calls: list[dict] = []

    async def _gen(state, profile, provider, **kwargs):
        calls.append({"gap": state["critical_gaps"][state["current_gap_index"]], **kwargs})
        q = seq.pop(0) if len(seq) > 1 else seq[0]
        return {"question": q, "choices": [f"choice for {q}"]}

    mock = AsyncMock(side_effect=_gen)
    mock.calls = calls
    return mock


def _provider():
    provider = MagicMock()
    provider.acomplete = AsyncMock(return_value="unused")
    provider.aparse_json = AsyncMock(return_value={"approved": True})
    return provider


async def _latest_cluster(db, job_id, cid):
    from applire.models.gap import GapAnalysis

    rows = (await db.execute(
        select(GapAnalysis).where(GapAnalysis.job_analysis_id == job_id)
        .order_by(GapAnalysis.created_at.desc())
    )).scalars().all()
    for row in rows:
        await db.refresh(row)
        for c in row.gap_clusters or []:
            if c.get("id") == cid:
                return c
    return None


async def _gap_click(db, job, cid, writer):
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    with patch("applire.services.session.question_generator_with_profile", new=writer):
        return await create_session(
            SessionCreateRequest(job_id=job.id, mode="targeted", target_gap=cid), db, _provider()
        )


async def _answer(db, session_id, text, bridge, writer, recompute=None, door="interview"):
    from applire.services.session import send_message

    with (
        patch("applire.services.session.reconcile_interview_turn", new=bridge),
        patch("applire.services.session.question_generator_with_profile", new=writer),
        patch("applire.services.session.analyze_gaps", new=recompute or AsyncMock()),
    ):
        return await send_message(session_id, text, db, _provider(), door=door)


# RULING I-6: the item in front, the ruled sentence unchanged.
_EN = "About Kubernetes: have you worked with it, even without a specific example?"
_DE = "Zu Kubernetes: Hast du damit gearbeitet, auch ohne konkretes Beispiel?"


def _ruled(question) -> bool:
    """Any form of the ruled line, whatever item stands in front."""
    q = question or ""
    return q.endswith("auch ohne konkretes Beispiel?") or q.endswith("even without a specific example?")
_ANSWER = "I can't give a concrete example for Kubernetes."


async def _leave_open(db, job_id, cid):
    from applire.services.gap import set_cluster_left_open

    await set_cluster_left_open(job_id, cid, True, db)


async def _session(db, **seed):
    job, _p, _r = await _seed(db, **seed)
    writer = _writer("Tell me about Kubernetes and Terraform.", "And Terraform?")
    created = await _gap_click(db, job, _INFRA, writer)
    return job, created, writer


@pytest.mark.asyncio
async def test_no_example_asks_the_ruled_line_in_english_without_the_writer(db):
    job, created, writer = await _session(db)
    n = len(writer.calls)
    resp = await _answer(db, created.session_id, _ANSWER,
                         _writing_bridge(no_example=["Kubernetes"], addressed=False), writer)
    assert resp.question == _EN
    assert resp.choices is None
    assert resp.complete is False
    assert len(writer.calls) == n, "the ruled line is fixed copy, the writer is not called"


@pytest.mark.asyncio
async def test_no_example_asks_the_ruled_line_in_german(db):
    job, created, writer = await _session(db, jd_language="de")
    resp = await _answer(db, created.session_id, "Zu Kubernetes kann ich kein Beispiel nennen.",
                         _writing_bridge(no_example=["Kubernetes"], addressed=False), writer)
    assert resp.question == _DE
    assert resp.choices is None


@pytest.mark.asyncio
async def test_the_reply_is_reconciled_about_the_item_and_never_asks_twice(db):
    job, created, writer = await _session(db)
    await _answer(db, created.session_id, _ANSWER,
                  _writing_bridge(no_example=["Kubernetes"], addressed=False), writer)
    reply_bridge = _writing_bridge(no_example=["Kubernetes"], addressed=False)
    resp = await _answer(db, created.session_id, "Ja, schon.", reply_bridge, writer)
    assert reply_bridge.calls[-1]["answer_about"] == "Kubernetes"
    assert not _ruled(resp.question), "the reply turn never raises a second ruled line"


@pytest.mark.asyncio
async def test_the_first_turn_is_not_about_an_item(db):
    job, created, writer = await _session(db)
    first = _writing_bridge(addressed=False)
    await _answer(db, created.session_id, "Hmm.", first, writer)
    assert first.calls[-1]["answer_about"] is None


@pytest.mark.asyncio
async def test_asked_once_per_session_even_on_a_later_gap_with_the_same_item(db):
    """A full interview: gap 1 asks the line about Kubernetes, its reply spends
    the budget and moves on; on gap 2 the same item (other case/spacing) is
    never asked about again."""
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    job, _p, _r = await _seed(db)
    writer = _writer("Kubernetes and Terraform - where?", "FastAPI?")
    with patch("applire.services.session.question_generator_with_profile", new=writer):
        full = await create_session(SessionCreateRequest(job_id=job.id, mode="targeted"), db, _provider())
    first = await _answer(db, full.session_id, _ANSWER,
                          _writing_bridge(no_example=["Kubernetes"], addressed=False), writer)
    assert first.question == _EN
    moved = await _answer(db, full.session_id, "Ja, schon.",
                          _writing_bridge(addressed=False), writer)
    assert moved.current_gap_id == _API, "the reply settles gap 1 (no retry); the interview moved on"
    later = await _answer(db, full.session_id, "No example for kubernetes either.",
                          _writing_bridge(no_example=["  kubernetes "], addressed=False), writer)
    assert not _ruled(later.question)


@pytest.mark.asyncio
async def test_a_spent_budget_still_gets_the_ruled_line(db):
    """Delivery 2026-11-29 B4: the follow-up is a question of its own — the gap's
    budget neither gates it nor pays for it (it was gated here before)."""
    from applire.constants import INTERVIEW_MAX_QUESTIONS_PER_GAP

    spent = _cluster(_INFRA, "Cloud infrastructure", ["Kubernetes", "Terraform"],
                     outcome={"asked": INTERVIEW_MAX_QUESTIONS_PER_GAP - 1, "covered": [],
                              "declined": [], "session_ids": []})
    job, created, writer = await _session(db, clusters=[spent, _cluster(_API, "API", ["FastAPI"])])
    resp = await _answer(db, created.session_id, _ANSWER,
                         _writing_bridge(no_example=["Kubernetes"], addressed=False), writer)
    assert resp.question == _EN


@pytest.mark.asyncio
async def test_a_gap_left_open_gets_no_ruled_line(db):
    job, created, writer = await _session(db)
    await _leave_open(db, job.id, _INFRA)
    resp = await _answer(db, created.session_id, _ANSWER,
                         _writing_bridge(no_example=["Kubernetes"], addressed=False), writer)
    assert not _ruled(resp.question)
    assert resp.complete is True


@pytest.mark.asyncio
async def test_a_refused_denial_records_no_decline_and_keeps_the_topic_open(db):
    job, created, writer = await _session(db)
    resp = await _answer(
        db, created.session_id, "We ran ISO 9001 audits every quarter.",
        _writing_bridge(refused_denials=["Kubernetes"], addressed=False), writer)
    assert resp.denial_recorded is False
    assert resp.complete is False, "an unsaid denial does not close the topic"
    persisted = await _latest_cluster(db, job.id, _INFRA)
    assert persisted["outcome"]["declined"] == []


# ---------------------------------------------------------------------------
# Delivery run 2026-11-28 finding 12 — the turn that asks the follow-up never
# carries the "nothing was taken over — say it again" receipt (Katrin, web:
# the restated Investitionsrechnungen sentence wrote nothing, and the notice
# above the ruled line told her to repeat it). Both doors share this turn: the
# web router passes ``door="interview"``, the MCP tool ``door="agent"``.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["interview", "agent"])
async def test_the_follow_up_turn_never_says_nothing_was_taken_over(db, door):
    job, created, writer = await _session(db, jd_language="de")
    resp = await _answer(db, created.session_id,
                         "Investitionsrechnungen habe ich erstellt. Zu Kubernetes kann ich kein Beispiel nennen.",
                         _writing_bridge(no_example=["Kubernetes"], addressed=False, no_write_receipt="no_write"),
                         writer, door=door)
    assert resp.question == _DE
    assert resp.no_write_receipt is None


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["interview", "agent"])
async def test_the_follow_up_turn_keeps_a_truthful_already_known_receipt(db, door):
    job, created, writer = await _session(db)
    resp = await _answer(db, created.session_id, _ANSWER,
                         _writing_bridge(no_example=["Kubernetes"], addressed=False,
                                         no_write_receipt="no_write_already_known"),
                         writer, door=door)
    assert resp.question == _EN
    assert resp.no_write_receipt == "no_write_already_known"


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["interview", "agent"])
async def test_a_turn_without_the_follow_up_still_says_nothing_was_taken_over(db, door):
    job, created, writer = await _session(db)
    resp = await _answer(db, created.session_id, "Hmm.",
                         _writing_bridge(addressed=False, no_write_receipt="no_write"), writer, door=door)
    assert not _ruled(resp.question)
    assert resp.no_write_receipt == "no_write"


# ---------------------------------------------------------------------------
# Delivery re-probe 2026-11-29, B4 — the ruled follow-up reached the person in 1
# of 4 no-example answers. An owed follow-up is a question of its own: it
# spends no gap budget, survives a turn a confirmation takes (asked right after
# the confirmation is resolved), is asked once per item and session, and a turn
# whose only content was "no example" does not mark the gap addressed.
# The three delivered shapes, synthetic names.
# ---------------------------------------------------------------------------

_NO_EX_EN = "I can't give you a concrete example of Terraform."
_NO_EX_DE = "Zu Terraform kann ich kein konkretes Beispiel nennen."
_TF_EN = "About Terraform: have you worked with it, even without a specific example?"
_TF_DE = "Zu Terraform: Hast du damit gearbeitet, auch ohne konkretes Beispiel?"


@pytest.mark.asyncio
async def test_b4_agent_no_example_on_the_gaps_last_turn_beside_a_replace_proposal(db):
    """daniel3 (agent): the gap's follow-up answered with "no example", ops [],
    and a bullet-replace proposal queued on the same turn. Before: budget 1 -> 0,
    the replace question came next, the gap was marked addressed, no follow-up."""
    job, created, writer = await _session(db)
    first = await _answer(db, created.session_id, "I ran Kubernetes clusters at Acme.",
                          _writing_bridge(add_skills=["Kubernetes"]), writer, door="agent")
    assert first.question == "And Terraform?", "fixture: the partial-coverage follow-up spends the budget"
    assert (await _latest_cluster(db, job.id, _INFRA))["outcome"]["asked"] == 1

    owed = await _answer(db, created.session_id, _NO_EX_EN,
                         _writing_bridge(no_example=["Terraform"], addressed=False,
                                         replace_proposals=[_REPLACE]), writer, door="agent")
    assert owed.question == _TF_EN, "the follow-up comes first, the replace question waits"
    assert owed.current_gap_id == _INFRA
    assert _INFRA not in (owed.addressed_gap_ids or []), "'no example' alone does not address the gap"

    reply = _writing_bridge(add_skills=["Terraform"])
    after = await _answer(db, created.session_id, "Yes, but without a specific example.", reply, writer,
                          door="agent")
    assert reply.calls[-1]["answer_about"] == "Terraform"
    assert after.current_gap_id == "bullet-replace-1", "then the queued replace question"
    assert (await _latest_cluster(db, job.id, _INFRA))["outcome"]["asked"] == _PER_GAP, \
        "the follow-up's reply spent no gap budget"


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["interview", "agent"])
async def test_b4_web_no_example_beside_a_confirmation_is_asked_after_it(db, door):
    """danielw (web), first try: other content + "no example" + a skill-merge
    confirmation. Before: the confirmation, then a writer question; the item was
    lost. Now: the confirmation (one question), then the ruled follow-up."""
    job, created, writer = await _session(db, jd_language="de")
    conf = await _answer(db, created.session_id, "Kubernetes betreibe ich bei Acme. " + _NO_EX_DE,
                         _writing_bridge(add_skills=["Kubernetes"], no_example=["Terraform"], confirm=True),
                         writer, door=door)
    assert conf.question == "Add 'Offset bookkeeping' as a separate skill?", "one question: the confirmation"
    n = len(writer.calls)
    owed = await _answer(db, created.session_id, "Neither — don't add it", _writing_bridge(), writer,
                         door=door)
    assert owed.question == _TF_DE
    assert len(writer.calls) == n, "the earned partial-coverage follow-up is not asked beside it"
    reply = _writing_bridge(add_skills=["Terraform"])
    await _answer(db, created.session_id, "Ja, aber ohne Beispiel.", reply, writer, door=door)
    assert reply.calls[-1]["answer_about"] == "Terraform"


@pytest.mark.asyncio
async def test_b4_web_no_example_alone_after_the_budget_went_to_a_confirmation_and_a_follow_up(db):
    """danielw (web), second try: the confirmation and the writer's follow-up
    spent the budget; "no example" alone then moved the interview on. Now the
    follow-up is asked, and the gap is not marked addressed by that turn."""
    job, created, writer = await _session(db, jd_language="de")
    await _answer(db, created.session_id, "Kubernetes betreibe ich bei Acme.",
                  _writing_bridge(add_skills=["Kubernetes"], confirm=True), writer)
    follow = await _answer(db, created.session_id, "Neither — don't add it", _writing_bridge(), writer)
    assert follow.question == "And Terraform?", "fixture: the writer's follow-up after the confirmation"
    owed = await _answer(db, created.session_id, _NO_EX_DE,
                         _writing_bridge(no_example=["Terraform"], addressed=False), writer)
    assert owed.question == _TF_DE  # (the gap was addressed by the Kubernetes answer, not this turn)
    done = await _answer(db, created.session_id, "Nein, nie.", _writing_bridge(deny=["Terraform"]), writer)
    assert done.complete is True
    assert (await _latest_cluster(db, job.id, _INFRA))["outcome"]["asked"] == _PER_GAP


@pytest.mark.asyncio
async def test_b4_the_reply_turn_gets_no_retry_and_no_second_ruled_line(db):
    """The reply settles the item by the normal rules; a reply that wrote
    nothing is not asked for "a more specific example" — the interview moves on."""
    job, created, writer = await _session(db)
    await _answer(db, created.session_id, _NO_EX_EN,
                  _writing_bridge(no_example=["Terraform"], addressed=False), writer)
    n = len(writer.calls)
    resp = await _answer(db, created.session_id, "Hm.", _writing_bridge(addressed=False), writer)
    assert not _ruled(resp.question)
    assert resp.complete is True and len(writer.calls) == n


@pytest.mark.asyncio
async def test_b4_once_per_item_then_a_no_example_only_turn_does_not_address_the_gap(db):
    """Full interview: gap 1 asks the line about Terraform; on gap 2 (last
    budgeted ask) the same item again gets no second line, and that turn —
    whose only content was "no example" — leaves gap 2 unaddressed."""
    from sqlalchemy import select

    from applire.models.session import InterviewSession
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    api = _cluster(_API, "API development", ["FastAPI"],
                   outcome={"asked": _PER_GAP - 1, "covered": [], "declined": [], "session_ids": []})
    job, _p, _r = await _seed(db, clusters=[_cluster(_INFRA, "Cloud infrastructure", ["Kubernetes", "Terraform"]), api])
    writer = _writer("Kubernetes and Terraform - where?", "FastAPI?")
    with patch("applire.services.session.question_generator_with_profile", new=writer):
        full = await create_session(SessionCreateRequest(job_id=job.id, mode="targeted"), db, _provider())
    first = await _answer(db, full.session_id, _NO_EX_EN,
                          _writing_bridge(no_example=["Terraform"], addressed=False), writer)
    assert first.question == _TF_EN
    moved = await _answer(db, full.session_id, "Hm.", _writing_bridge(addressed=False), writer)
    assert moved.current_gap_id == _API
    last = await _answer(db, full.session_id, "No example for terraform there either.",
                         _writing_bridge(no_example=[" terraform"], addressed=False), writer)
    assert not _ruled(last.question) and last.complete is True
    row = (await db.execute(select(InterviewSession).where(InterviewSession.id == full.session_id))).scalar_one()
    await db.refresh(row)
    assert _API not in row.state.get("addressed_gaps", [])


@pytest.mark.asyncio
async def test_b4_the_follow_up_adds_one_question_to_the_ceiling(db):
    from sqlalchemy import select

    from applire.models.session import InterviewSession

    job, created, writer = await _session(db)
    row = (await db.execute(select(InterviewSession).where(InterviewSession.id == created.session_id))).scalar_one()
    before = int(row.state["hard_ceiling"])
    await _answer(db, created.session_id, _NO_EX_EN,
                  _writing_bridge(no_example=["Terraform"], addressed=False), writer)
    await db.refresh(row)
    assert row.state["hard_ceiling"] == before + 1


@pytest.mark.asyncio
async def test_b4_a_gap_left_open_while_the_confirmation_was_on_screen_gets_no_owed_line(db):
    job, created, writer = await _session(db, jd_language="de")
    await _answer(db, created.session_id, "Kubernetes betreibe ich bei Acme. " + _NO_EX_DE,
                  _writing_bridge(add_skills=["Kubernetes"], no_example=["Terraform"], confirm=True), writer)
    await _leave_open(db, job.id, _INFRA)
    resp = await _answer(db, created.session_id, "Neither — don't add it", _writing_bridge(), writer)
    assert not _ruled(resp.question)


def test_b4_an_owed_line_is_for_its_own_gap_only_and_once():
    from applire.services.interview import no_example as ne

    state: dict = {}
    ne.owe(state, "g1", "Terraform")
    assert ne.take_owed(state, "g2") is None and ne.OWED_KEY not in state
    ne.owe(state, "g1", "Terraform")
    ne.mark_asked(state, "g1", "terraform")
    assert ne.take_owed(state, "g1") is None, "asked meanwhile: not owed any more"
    fresh: dict = {}
    ne.owe(fresh, "g1", "Terraform")
    assert ne.take_owed(fresh, "g1") == "Terraform"


# --- Delivery run 3 (cross3, agent door): the I-5 re-ask came back as a NEW
# writer question because a bullet-replace ask queued after the refusal was
# inserted in front of the queued re-ask and moved it off its stored index. ---


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["agent", "interview"])
async def test_i5_the_reask_survives_a_replace_ask_inserted_in_front_of_it(db, door):
    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    job, _p, _r = await _seed(db)
    writer = _writer("Q1 infra?", "Q2 api?", "Q3 fresh?")
    with patch("applire.services.session.question_generator_with_profile", new=writer):
        created = await create_session(SessionCreateRequest(job_id=job.id, mode="targeted"), db, _provider())
    assert created.question == "Q1 infra?"
    # T1 infra: a named denial moves on, a refused one queues the re-ask
    t1 = await _answer(db, created.session_id, "Kubernetes nie. Terraform-Module schreibt bei uns ein anderes Team.",
                       _writing_bridge(deny=["Kubernetes"], refused_denials=["Terraform"]), writer, door=door)
    assert t1.question == "Q2 api?"
    # T2 api: content plus a bullet-replace proposal, queued right after the
    # current cluster, i.e. IN FRONT of the queued re-ask
    t2 = await _answer(db, created.session_id, "I built FastAPI services at Acme.",
                       _writing_bridge(add_skills=["FastAPI"], replace_proposals=[_REPLACE]), writer, door=door)
    assert t2.current_gap_id == "bullet-replace-1"
    n = len(writer.calls)
    t3 = await _answer(db, created.session_id, "Replace", _writing_bridge(), writer, door=door)
    assert t3.current_gap_id == _INFRA
    assert t3.question == "Q1 infra?", "the re-ask is the stored question, word for word"
    assert len(writer.calls) == n, "no writer call for the re-ask"

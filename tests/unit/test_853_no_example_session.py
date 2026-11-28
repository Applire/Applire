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
                    no_write_receipt=None):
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
        )

    mock = AsyncMock(side_effect=_run)
    mock.calls = calls
    return mock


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
    assert moved.current_gap_id == _API, "the reply spent gap 1; the interview moved on"
    later = await _answer(db, full.session_id, "No example for kubernetes either.",
                          _writing_bridge(no_example=["  kubernetes "], addressed=False), writer)
    assert not _ruled(later.question)


@pytest.mark.asyncio
async def test_a_spent_budget_gets_no_ruled_line(db):
    from applire.constants import INTERVIEW_MAX_QUESTIONS_PER_GAP

    spent = _cluster(_INFRA, "Cloud infrastructure", ["Kubernetes", "Terraform"],
                     outcome={"asked": INTERVIEW_MAX_QUESTIONS_PER_GAP - 1, "covered": [],
                              "declined": [], "session_ids": []})
    job, created, writer = await _session(db, clusters=[spent, _cluster(_API, "API", ["FastAPI"])])
    resp = await _answer(db, created.session_id, _ANSWER,
                         _writing_bridge(no_example=["Kubernetes"], addressed=False), writer)
    assert not _ruled(resp.question)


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

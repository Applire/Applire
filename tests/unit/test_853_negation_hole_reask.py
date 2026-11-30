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

"""RULING I-4 (founder 2026-11-28, option A): a true denial with other content
is refused and its topic asked again. The re-ask has to END.

Walks the REAL ``send_message`` → interview bridge → ``engine.reconcile`` →
gate → committer with a scripted reconciler reply. The person answers every
question about the gap with the same cross-language sentence (the captured
"keinerlei Erfahrung mit … Krypto" shape, denial "crypto"). Each turn's denial is refused again.
The interview has to move on within the gap's question budget
(``INTERVIEW_MAX_QUESTIONS_PER_GAP``), and it must store no denial and no claim
for the topic. Synthetic data only.
"""

import copy  # noqa: F401
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.constants import INTERVIEW_MAX_QUESTIONS_PER_GAP  # noqa: E402
from tests.support.profile_factory import make_master_profile, retire_live_profiles  # noqa: E402


# --- the session harness of ``test_853_no_example_session`` (copied: test modules do not import each other) ---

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


async def _seed(db, *, clusters=None, ledger=None, jd_language="en", skills=None):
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
        "skills": skills if skills is not None else [{"name": "Python", "category": "technical"}],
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


_CRYPTO = "cluster-crypto"
_API = "cluster-api"
ANSWER = (
    "Nein — ich habe keinerlei Erfahrung mit Blockchain oder Krypto und habe nicht mit "
    "On-Chain-Settlement-Rails gearbeitet. Meine Zahlungserfahrung stammt von einem "
    "Stripe-basierten Checkout bei Acme."
)


class _Reconciler:
    """Scripted provider: the reconcile call always denies ``crypto`` (unnamed,
    cross-language) and the named ``Blockchain``; every other call gets a
    neutral reply."""

    def __init__(self, denials=("crypto",), ops=(), script=None):
        self.reconcile_calls = 0
        self.denials, self.ops = list(denials), list(ops)
        #: per reconcile call, the denials to emit (the last one repeats)
        self.script = [list(d) for d in script] if script else None

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            self.reconcile_calls += 1
            denials = (self.script[min(self.reconcile_calls, len(self.script)) - 1]
                       if self.script else self.denials)
            reply = {"ops": list(self.ops), "ambiguities": [], "denials": list(denials)}
            if not self.ops:
                reply["empty_reason"] = "nothing_actionable"
            return reply
        return {}

    async def acomplete(self, prompt, **kw):
        return ""


async def _seed_crypto(db, *, api_first=False):
    ledger = [_row("Python", "direct", claimable=True), _row("crypto"), _row("FastAPI")]
    clusters = [_cluster(_CRYPTO, "Crypto payments", ["crypto"]), _cluster(_API, "API development", ["FastAPI"])]
    if api_first:
        clusters.reverse()
    return await _seed(db, clusters=clusters, ledger=ledger)


async def _walk(db, created, writer, provider, turns, answers=None, door="interview"):
    from unittest.mock import AsyncMock, patch

    from applire.services.session import send_message

    out = []
    for i in range(turns):
        answer = (answers[min(i, len(answers) - 1)] if answers else ANSWER)
        with (
            patch("applire.services.session.question_generator_with_profile", new=writer),
            patch("applire.services.session.analyze_gaps", new=AsyncMock()),
        ):
            resp = await send_message(created.session_id, answer, db, provider, door=door)
        out.append(resp)
        if resp.complete:
            break
    return out


async def _denied(db):
    from sqlalchemy import select

    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    live = [r for r in rows if (r.profile_json or {}).get("metadata") is not None] or rows
    meta = (live[-1].profile_json or {}).get("metadata") or {}
    history = meta.get("enrichment_history") or []
    return ([d["concept"] for d in meta.get("denied_concepts") or []],
            [[r["concept"] for r in h.get("refused_denials") or []] for h in history])


async def _start(db, *, gap_click=False, api_first=False):
    from unittest.mock import patch

    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    job, _p, _r = await _seed_crypto(db, api_first=api_first)
    writer = _writer("Q1?", "Q2?", "Q3?", "Q4?")
    req = SessionCreateRequest(job_id=job.id, mode="targeted", **({"target_gap": _CRYPTO} if gap_click else {}))
    with patch("applire.services.session.question_generator_with_profile", new=writer):
        created = await create_session(req, db, _provider())
    return created, writer


async def _crypto_cluster(db):
    from sqlalchemy import select

    from applire.models.gap import GapAnalysis

    for row in (await db.execute(select(GapAnalysis))).scalars().all():
        await db.refresh(row)
        for c in row.gap_clusters or []:
            if c["id"] == _CRYPTO:
                return c, [x["status"] for x in row.keyword_ledger or [] if x["concept"] == "crypto"]
    raise AssertionError("cluster not found")


@pytest.mark.asyncio
@pytest.mark.parametrize("ops", [[], [{"op": "upsert_skill", "name": "Stripe", "said": "Stripe",
                                        "category": "technical", "status": "confirmed"}]],
                         ids=["no_op", "with_op"])
async def test_the_repeated_true_denial_is_asked_at_most_the_gap_budget_then_the_interview_moves_on(db, ops):
    created, writer = await _start(db)
    out = await _walk(db, created, writer, _Reconciler(denials=["crypto"], ops=ops), 6)
    gaps = [c.get("gap") for c in writer.calls]
    assert gaps.count(_CRYPTO) == INTERVIEW_MAX_QUESTIONS_PER_GAP == 2, gaps
    assert gaps[:2] == [_CRYPTO, _CRYPTO] and _CRYPTO not in gaps[2:], "no loop: the next gap follows"
    assert out[-1].complete
    denied, refused = await _denied(db)
    assert denied == [] and all(r == ["crypto"] for r in refused), "refused on every turn, never stored"
    cluster, ledger = await _crypto_cluster(db)
    assert cluster["outcome"]["asked"] == 2 and cluster["coverage"] == "open" and ledger == ["gap"]


# --- RULING I-5 (founder 2026-11-28): the refused topic is asked ONCE more,
# later in the same session, also when a named denial on the same turn moved
# the interview on (all 19 captured cases). Then it ends. ---

BARE_NO = "Nein."
OTHER = "DeFi-Protokolle"  # refused, names no member: its topic is the current gap
API_NO = "Mit GraphQL habe ich nie gearbeitet."  # a named denial outside the cluster: no probe


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["interview", "agent"])
@pytest.mark.parametrize("refused", ["crypto", OTHER])
async def test_a_named_co_denial_queues_one_reask_and_a_bare_no_on_it_is_stored(db, door, refused):
    created, writer = await _start(db)
    # T1 crypto: refused + Blockchain stored; T2 API: a named denial (advances);
    # T3 the re-ask: a bare no.
    out = await _walk(db, created, writer,
                      _Reconciler(script=[[refused, "Blockchain"], ["GraphQL"], [refused]]), 6,
                      answers=[ANSWER, API_NO, BARE_NO], door=door)
    gaps = [c.get("gap") for c in writer.calls]
    assert gaps == [_CRYPTO, _API], gaps  # the re-ask reuses Q1: no writer call
    assert out[1].question == "Q1?", "the re-ask is the crypto question, word for word"
    assert len(out) == 3 and not out[0].complete and not out[1].complete and out[2].complete
    denied, refused_log = await _denied(db)
    assert refused in denied and "Blockchain" in denied
    assert refused_log[0] == [refused]
    cluster, _ledger = await _crypto_cluster(db)
    assert cluster["outcome"]["asked"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["interview", "agent"])
async def test_the_same_cross_language_answer_on_the_reask_leaves_it_open_with_no_third_ask(db, door):
    created, writer = await _start(db)
    out = await _walk(db, created, writer,
                      _Reconciler(script=[["crypto", "Blockchain"], ["GraphQL"], ["crypto"]]), 6,
                      answers=[ANSWER, API_NO, ANSWER], door=door)
    gaps = [c.get("gap") for c in writer.calls]
    assert gaps == [_CRYPTO, _API], gaps  # the re-ask reuses Q1: no writer call
    assert out[1].question == "Q1?", "the re-ask is the crypto question, word for word"
    assert len(out) == 3 and out[-1].complete
    denied, refused_log = await _denied(db)
    assert "crypto" not in denied and refused_log[0] == ["crypto"] and refused_log[-1] == ["crypto"]
    cluster, ledger = await _crypto_cluster(db)
    assert cluster["outcome"]["asked"] == 2 and cluster["coverage"] == "open" and ledger == ["gap"]


@pytest.mark.asyncio
async def test_the_gap_click_asks_the_refused_topic_once_more_then_ends(db):
    created, writer = await _start(db, gap_click=True)
    out = await _walk(db, created, writer, _Reconciler(denials=["crypto", "Blockchain"]), 6)
    assert [c.get("gap") for c in writer.calls] == [_CRYPTO]
    assert len(out) == 2 and out[0].question == "Q1?" and not out[0].complete and out[1].complete
    denied, _r = await _denied(db)
    assert "crypto" not in denied


@pytest.mark.asyncio
async def test_a_refused_item_of_a_topic_not_asked_in_this_session_never_queues(db):
    # API is asked first; its answer refuses "crypto" (a member of the crypto
    # cluster, not yet asked): no API re-ask, and crypto is asked once, in turn.
    created, writer = await _start(db, api_first=True)
    out = await _walk(db, created, writer,
                      _Reconciler(script=[["crypto", "Blockchain"], ["crypto"]]), 6,
                      answers=[ANSWER, BARE_NO])
    assert [c.get("gap") for c in writer.calls] == [_API, _CRYPTO]
    assert out[-1].complete


@pytest.mark.asyncio
async def test_a_lone_refused_denial_is_still_asked_at_most_twice(db):
    created, writer = await _start(db)
    await _walk(db, created, writer, _Reconciler(denials=["crypto"]), 6)
    gaps = [c.get("gap") for c in writer.calls]
    assert gaps.count(_CRYPTO) == 2 and gaps[-1] == _API, gaps


@pytest.mark.asyncio
async def test_the_reask_is_one_question_even_with_budget_left(db, monkeypatch):
    # With a per-gap budget of 3 the re-ask turn (asked 2) still has budget: it
    # gets no follow-up, no retry — the interview ends after it.
    import applire.services.session as session_mod

    monkeypatch.setattr(session_mod, "INTERVIEW_MAX_QUESTIONS_PER_GAP", 3)
    created, writer = await _start(db)
    out = await _walk(db, created, writer,
                      _Reconciler(script=[["crypto", "Blockchain"], ["GraphQL"], ["crypto"]]), 6,
                      answers=[ANSWER, API_NO, ANSWER])
    assert [c.get("gap") for c in writer.calls] == [_CRYPTO, _API]
    assert out[1].question == "Q1?" and len(out) == 3 and out[-1].complete


@pytest.mark.asyncio
async def test_the_gap_click_ends_after_the_budget_too(db):
    created, writer = await _start(db, gap_click=True)
    out = await _walk(db, created, writer, _Reconciler(denials=["crypto"]), 6)
    assert len(out) == 2 and out[-1].complete
    assert [c.get("gap") for c in writer.calls] == [_CRYPTO, _CRYPTO]


# --- Delivery run 3 (2026-11-29): naming is not denying. The delivered answer
# named Django as context; the reconciler denied it; the profile lists Django.
# Now: refused by the clause rule, the topic stays open, a plain "No." is
# asked once before anything is written (GB-22; was #485: stored and demoted). ---

_BACKEND = "cluster-backend"
DJANGO_DELIVERED = (
    "I migrated two internal Frachtwerk services from Flask to FastAPI in 2024: async endpoints "
    "for webhook fan-out, with pydantic models shared with the consumer contract tests. Not the "
    "whole platform, the Django monolith remains, but I've shipped and operated FastAPI in production."
)


async def _django_skill_status(db):
    from sqlalchemy import select

    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    live = [r for r in rows if (r.profile_json or {}).get("metadata") is not None] or rows
    return [s.get("status") for s in (live[-1].profile_json or {}).get("skills") or [] if s.get("name") == "Django"]


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["interview", "agent"])
async def test_the_delivered_django_answer_is_refused_the_topic_stays_open_and_a_plain_no_is_asked(db, door):
    from unittest.mock import patch

    from applire.schemas.session import SessionCreateRequest
    from applire.services.session import create_session

    # the gap is Django testing (the profile's Django skill does not cover it)
    ledger = [_row("Django testing"), _row("FastAPI")]
    clusters = [_cluster(_BACKEND, "Backend Engineering", ["Django testing"]),
                _cluster(_API, "API development", ["FastAPI"])]
    job, _p, _r = await _seed(db, clusters=clusters, ledger=ledger,
                              skills=[{"name": "Django", "category": "technical", "status": "confirmed"}])
    writer = _writer("Q1?", "Q2?", "Q3?")
    with patch("applire.services.session.question_generator_with_profile", new=writer):
        created = await create_session(SessionCreateRequest(job_id=job.id, mode="targeted"), db, _provider())
    out = await _walk(db, created, writer, _Reconciler(script=[["Django"], ["Django"]]), 2,
                      answers=[DJANGO_DELIVERED, "No."], door=door)
    assert [c.get("gap") for c in writer.calls][:2] == [_BACKEND, _BACKEND], "the topic stays open"
    assert not out[0].complete
    denied, refused_log = await _denied(db)
    assert refused_log[0] == ["Django"], "T1: naming Django as context is no denial of it"
    # GB-22: the plain no names a HELD skill, so it is asked once, not written
    # on its turn (was #485: stored and demoted at once). The answer to the
    # question is pinned in test_gb22_denial_check.py at both doors.
    assert denied == []
    assert await _django_skill_status(db) == ["confirmed"]
    assert await _open_denial_checks(db) == ["Django"]


async def _open_denial_checks(db):
    from sqlalchemy import select

    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    live = [r for r in rows if (r.profile_json or {}).get("metadata") is not None] or rows
    pending = ((live[-1].profile_json or {}).get("metadata") or {}).get("pending_confirmations") or []
    return [(c.get("context") or {}).get("concept") for c in pending
            if (c.get("context") or {}).get("kind") == "denial_check" and not c.get("resolved")]

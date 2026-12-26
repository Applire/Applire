# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two documents and an interview turn on one requirement ledger, on a real PostgreSQL
(issue 859, ADR-048 amended 2026-12-25). SQLite ignores ``FOR UPDATE``, so the unit tests
cannot show the lock.

* A CV and a letter generated at the same time both judge the new profile text: the first
  to finish stores its result, the second waits for the row, sees that the same entries
  are read, and takes the stored ledger.
* A turn that writes the ledger while the call runs is kept.
* The row is not locked while the model call runs, and not after the refresh returns.

Runs only against a throwaway ``..._test`` database (DROPS the public schema)::

    docker run -d --rm --name ledger-pg -e POSTGRES_PASSWORD=proof \\
        -e POSTGRES_DB=ledger_test -p 55495:5432 pgvector/pgvector:pg16
    APPLIRE_PG_TEST_URL=postgresql+asyncpg://postgres:proof@127.0.0.1:55495/ledger_test \\
        LLM_PROVIDER=mistral PYTHONPATH=backend \\
        python3 -m pytest tests/integration/test_ledger_new_evidence_pg.py --noconftest -q
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

PG_URL = os.environ.get("APPLIRE_PG_TEST_URL", "")
if PG_URL:
    os.environ.setdefault("DATABASE_URL", PG_URL)
BACKEND = Path(__file__).resolve().parents[2] / "backend"

pytestmark = pytest.mark.skipif(
    not PG_URL or not PG_URL.rsplit("/", 1)[-1].endswith("_test"),
    reason="APPLIRE_PG_TEST_URL (a throwaway ..._test PostgreSQL DB) not set",
)

_NEW = "Wrote the settlement service in Rust and ran it in production."


def _profile(*bullets):
    return {"personal_info": {"name": "Test Person"}, "skills": [], "metadata": {"denied_concepts": []},
            "work_experience": [{"id": "11111111-1111-1111-1111-111111111111", "company": "Example GmbH",
                                 "role": "Engineer", "start_date": "2020-01", "is_current": True,
                                 "responsibilities": ["Built services in Python.", *bullets]}]}


def _row(concept):
    return {"concept": concept, "surface_forms": [concept], "sources": ["required"], "fit_weight": 1.0,
            "status": "gap", "evidence": "", "claimable": False}


@pytest.fixture(scope="module")
def migrated():
    from sqlalchemy.ext.asyncio import create_async_engine

    async def _reset():
        eng = create_async_engine(PG_URL)
        async with eng.begin() as conn:
            await conn.execute(sa.text("DROP SCHEMA public CASCADE"))
            await conn.execute(sa.text("CREATE SCHEMA public"))
        await eng.dispose()

    asyncio.run(_reset())
    env = {**os.environ, "DATABASE_URL": PG_URL, "PYTHONPATH": str(BACKEND)}
    env.setdefault("LLM_PROVIDER", "mistral")
    # up, one step down and up again: the column goes and comes back
    for args in (("upgrade", "head"), ("downgrade", "-1"), ("upgrade", "head")):
        proc = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                              capture_output=True, text=True)
        assert proc.returncode == 0, proc.stdout + proc.stderr


async def _seed(factory):
    from applire import ownership
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from applire.models.profile import MasterProfile, authorized_profile_write
    from applire.models.user import User
    from applire.services.ledger_new_evidence import evidence_fingerprints

    user = User(id=uuid.uuid4(), email=f"ledger-{uuid.uuid4().hex[:6]}@example.org")
    job = JobAnalysis(raw_text_hash=uuid.uuid4().hex, raw_text="Engineer", role_title="Engineer",
                      required_skills=["Rust", "Go"], seniority_level="senior", language_requirement="en")
    with ownership.unscoped("tooling"):
        async with factory() as s:
            s.add_all([user, job])
            await s.flush()
            with authorized_profile_write():
                profile = MasterProfile(user_id=user.id, profile_json=_profile(_NEW))
                s.add(profile)
            await s.flush()
            gap = GapAnalysis(user_id=user.id, job_analysis_id=job.id, profile_id=profile.id, match_score=0.0,
                              keyword_ledger=[_row("Rust"), _row("Go")],
                              evidence_seen=evidence_fingerprints(_profile()))
            s.add(gap)
            await s.commit()
    return user.id, gap.id


class _Provider:
    """Waits for *gate* (the call is running), then raises the one requirement *name*."""

    def __init__(self, name, gate=None):
        self.name, self.gate, self.started = name, gate, asyncio.Event()

    async def aparse_json(self, prompt, **_kw):
        self.started.set()
        if self.gate:
            await self.gate.wait()
        return {"verdicts": [{"requirement": r, "kind": "done" if r == self.name else "none", "entry": "N1"}
                             for r in ("Rust", "Go")]}


async def _refresh(factory, gap_id, provider, seam):
    from applire.models.gap import GapAnalysis
    from applire.services.keyword_ledger import refresh_persist_and_rescore

    async with factory() as s:
        gap = (await s.execute(sa.select(GapAnalysis).where(GapAnalysis.id == gap_id))).scalar_one()
        ledger = await refresh_persist_and_rescore(gap, _profile(_NEW), s, seam=seam, provider=provider)
        # the caller's long model work comes next: the row must be free for others now
        async with factory() as other:
            await other.execute(sa.text("SET LOCAL lock_timeout = '500ms'"))
            await other.execute(sa.select(GapAnalysis.id).where(GapAnalysis.id == gap_id).with_for_update())
        return {r["concept"]: r["status"] for r in ledger}


async def _stored(factory, gap_id):
    from applire.models.gap import GapAnalysis

    async with factory() as s:
        row = (await s.execute(sa.select(GapAnalysis).where(GapAnalysis.id == gap_id))).scalar_one()
        return {r["concept"]: r["status"] for r in row.keyword_ledger}, row.match_score


def _run(body):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from applire.ownership import owner_context

    async def _main():
        eng = create_async_engine(PG_URL)
        factory = async_sessionmaker(eng, expire_on_commit=False)
        try:
            user_id, gap_id = await _seed(factory)
            with owner_context(user_id):
                await body(factory, gap_id)
        finally:
            await eng.dispose()

    asyncio.run(_main())


def test_a_cv_and_a_letter_at_the_same_time_are_written_from_one_judgement(migrated):
    async def body(factory, gap_id):
        gate = asyncio.Event()
        cv, letter = _Provider("Rust", gate), _Provider("Go", gate)
        tasks = [asyncio.create_task(_refresh(factory, gap_id, p, s))
                 for p, s in ((cv, "cv generation"), (letter, "letter generation"))]
        await asyncio.gather(cv.started.wait(), letter.started.wait())  # both calls run at once
        gate.set()
        first, second = await asyncio.gather(*tasks)
        assert first == second and sorted(first.values()) == ["direct", "gap"]
        assert await _stored(factory, gap_id) == (first, 0.5)

    _run(body)


def test_a_turn_that_writes_while_the_call_runs_is_kept(migrated):
    from applire.models.gap import GapAnalysis

    async def body(factory, gap_id):
        gate = asyncio.Event()
        prov = _Provider("Rust", gate)
        task = asyncio.create_task(_refresh(factory, gap_id, prov, "cv generation"))
        await prov.started.wait()
        async with factory() as s:  # not blocked: no lock is held during the call
            await s.execute(sa.text("SET LOCAL lock_timeout = '500ms'"))
            row = (await s.execute(sa.select(GapAnalysis).where(GapAnalysis.id == gap_id).with_for_update())).scalar_one()
            row.keyword_ledger = [_row("Rust"), {**_row("Go"), "status": "denied", "evidence": "said no"}]
            await s.flush()
            gate.set()
            await asyncio.sleep(0.5)
            assert not task.done()  # the refresh waits for the turn's transaction
            await s.commit()
        assert await task == {"Rust": "direct", "Go": "denied"}
        assert (await _stored(factory, gap_id))[0] == {"Rust": "direct", "Go": "denied"}

    _run(body)


def test_a_document_that_finishes_while_a_turn_is_judged_is_kept(migrated):
    """Ruling R2-5: the turn judges without a lock, re-reads the row under it, and adds its
    own raise to what the document stored meanwhile. The turn's transaction stays open."""
    from applire.models.gap import GapAnalysis
    from applire.services.keyword_ledger import judge_turn_evidence

    async def body(factory, gap_id):
        gate = asyncio.Event()
        turn = _Provider("Go", gate)
        session = factory()
        row = (await session.execute(sa.select(GapAnalysis).where(GapAnalysis.id == gap_id))).scalar_one()
        task = asyncio.create_task(
            judge_turn_evidence(row, _profile(_NEW, "Runs a Go service."), session, turn, session_id="s-1"))
        await turn.started.wait()
        async with factory() as s:  # a document stores its raise of Rust, not having seen the answer
            other = (await s.execute(sa.select(GapAnalysis).where(GapAnalysis.id == gap_id).with_for_update())).scalar_one()
            other.keyword_ledger = [{**_row("Rust"), "status": "direct", "claimable": True, "evidence": _NEW,
                                     "backing": {"quote": _NEW, "instrument": "quote"}}, _row("Go")]
            await s.commit()
        gate.set()
        assert (await task)["go"] == "done"
        await session.commit()
        await session.close()
        assert await _stored(factory, gap_id) == ({"Rust": "direct", "Go": "direct"}, 1.0)

    _run(body)

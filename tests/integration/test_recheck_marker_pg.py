# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A re-check settles only the pending marker it started under — two connections on
a real PostgreSQL (Sorbet F-9, adversarial F2; ``audit_state.claim_settle``).

The section save takes no document lock. Save 1's background re-check (connection
A) must not stamp "done" over save 2's pending marker (connection B): its result
describes text that is no longer the document's. The settle step claims the row
with ONE conditional UPDATE on the marker it started under (``basis`` + ``at``),
never read-then-write. Under READ COMMITTED that UPDATE waits on a concurrent
writer's row lock and re-evaluates its WHERE on the committed row. Three orders,
for the CV and the cover letter:

* **save committed first** — A's claim matches 0 rows; the row keeps B's marker;
* **save open** — B has written, not committed: A's claim WAITS, and after B's
  commit it matches 0 rows;
* **claim first** — A holds the row; B's save waits, and B's marker lands after
  A's result (B's re-check is then still to come).

And the whole settle step (``_update_ats_report`` / ``_update_ats_report_letter``)
with save 2 committed while the re-check renders, and with save 2 arriving during
the statement check (whichever of the two waits, the row ends on save 2's text,
pending).

Runs only against a throwaway ``…_test`` database named by
``APPLIRE_PG_TEST_URL`` (DROPS the public schema), with ``--noconftest``::

    docker run -d --rm --name recheck-pg -e POSTGRES_PASSWORD=proof \\
        -e POSTGRES_DB=recheck_test -p 55494:5432 pgvector/pgvector:pg16
    APPLIRE_PG_TEST_URL=postgresql+asyncpg://postgres:proof@127.0.0.1:55494/recheck_test \\
        LLM_PROVIDER=mistral PYTHONPATH=backend \\
        python3 -m pytest tests/integration/test_recheck_marker_pg.py --noconftest -q
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import sqlalchemy as sa

PG_URL = os.environ.get("APPLIRE_PG_TEST_URL", "")
if PG_URL:
    os.environ.setdefault("DATABASE_URL", PG_URL)
BACKEND = Path(__file__).resolve().parents[2] / "backend"

pytestmark = pytest.mark.skipif(
    not PG_URL or not PG_URL.rsplit("/", 1)[-1].endswith("_test"),
    reason="APPLIRE_PG_TEST_URL (a throwaway …_test PostgreSQL DB) not set",
)

WAIT = 1.0  # seconds a blocked transaction is observed to stay blocked
KINDS = ["cv", "cover_letter"]

TAILORED = {
    "contact": {"name": "Jonas Beispiel", "email": "jonas@example.org", "phone": "", "location": "Köln",
                "linkedin": "", "photo_url": None},
    "summary": "Produktionsleiter mit Schwerpunkt Serienfertigung.",
    "work_history": [{"company": "Beispielwerk GmbH", "role": "Produktionsleiter", "start_date": "2018-03",
                      "end_date": None, "bullets": ["Führte 38 Mitarbeitende im Dreischichtbetrieb."]}],
    "education": [], "skills": ["Lean Management"], "languages": [], "show_photo": False,
}
LETTER = {"body": {"paragraphs": ["Sehr geehrte Damen und Herren,", "ich bewerbe mich.", "Mit freundlichen Grüßen"]},
          "signature": {"name": "Jonas Beispiel"}}


def _alembic_head() -> None:
    env = {**os.environ, "DATABASE_URL": PG_URL, "PYTHONPATH": str(BACKEND)}
    env.setdefault("LLM_PROVIDER", "mistral")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND, env=env, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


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
    _alembic_head()


def _model(kind):
    if kind == "cv":
        from applire.models.cv import GeneratedCV

        return GeneratedCV
    from applire.models.cover_letter import GeneratedCoverLetter

    return GeneratedCoverLetter


def _edit(kind, text):
    return {"summary": text} if kind == "cv" else {"body": text}


async def _seed(factory, kind):
    """A user with one ready document whose save 1 is pending; returns (user, doc id)."""
    from applire import ownership
    from applire.models.job import JobAnalysis
    from applire.models.profile import MasterProfile, authorized_profile_write
    from applire.models.user import User
    from applire.services import audit_state

    user = User(id=uuid.uuid4(), email=f"recheck-{uuid.uuid4().hex[:6]}@example.org")
    job = JobAnalysis(raw_text_hash=uuid.uuid4().hex, raw_text="Produktionsleiter (m/w/d).",
                      role_title="Produktionsleiter", seniority_level="senior", language_requirement="de")
    with ownership.unscoped("tooling"):
        async with factory() as s:
            s.add_all([user, job])
            await s.flush()
            with authorized_profile_write():
                profile = MasterProfile(user_id=user.id, profile_json={"personal_info": {"name": "Jonas Beispiel"}})
                s.add(profile)
            await s.flush()
            common = dict(id=uuid.uuid4(), user_id=user.id, job_analysis_id=job.id, profile_id=profile.id,
                          status="ready", document_language="de")
            if kind == "cv":
                doc = _model(kind)(template="classic_german", tailored_data=TAILORED, **common)
            else:
                doc = _model(kind)(template="classic_german", letter_data=LETTER, pre_gen_inputs={}, **common)
            doc.section_overrides = _edit(kind, "first edit")
            audit_state.mark_pending(doc)  # save 1, committed with its content
            s.add(doc)
            await s.commit()
            return user.id, doc.id


async def _load(factory, kind, doc_id):
    from applire import ownership

    with ownership.unscoped("tooling"):
        async with factory() as s:
            return await s.get(_model(kind), doc_id)


async def _open_save(factory, kind, doc_id, text):
    """Save 2 written (and flushed: the row lock is held) but not committed."""
    from applire import ownership
    from applire.services import audit_state

    s = factory()
    with ownership.unscoped("tooling"):
        rec = await s.get(_model(kind), doc_id)
        rec.section_overrides = _edit(kind, text)
        audit_state.mark_pending(rec)
        await s.flush()
    return s


async def _save(factory, kind, doc_id, text):
    s = await _open_save(factory, kind, doc_id, text)
    await s.commit()
    await s.close()


def _assert_pending_on(rec, kind, text):
    from applire.services import audit_state

    assert rec.section_overrides == _edit(kind, text)
    assert rec.audit_state["state"] == "pending"
    assert rec.audit_state["basis"] == audit_state.fingerprint(rec)
    assert audit_state.pending(rec) is True, rec.audit_state


async def _engine():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    eng = create_async_engine(PG_URL, pool_size=4)
    return eng, async_sessionmaker(eng, expire_on_commit=False)


# ── the claim, three orders ──


@pytest.mark.parametrize("kind", KINDS)
def test_save_committed_first_the_claim_matches_nothing(migrated, kind):
    from applire import ownership
    from applire.services import audit_state

    async def main():
        eng, factory = await _engine()
        _, doc_id = await _seed(factory, kind)
        recheck = factory()
        with ownership.unscoped("tooling"):
            rec = await recheck.get(_model(kind), doc_id)
            started = audit_state.started_marker(rec)
            assert started is not None
            await _save(factory, kind, doc_id, "second edit")
            assert await audit_state.claim_settle(recheck, rec, started) is False
        await recheck.rollback()
        await recheck.close()
        _assert_pending_on(await _load(factory, kind, doc_id), kind, "second edit")
        await eng.dispose()

    asyncio.run(main())


@pytest.mark.parametrize("kind", KINDS)
def test_save_open_the_claim_waits_then_matches_nothing(migrated, kind):
    from applire import ownership
    from applire.services import audit_state

    async def main():
        eng, factory = await _engine()
        _, doc_id = await _seed(factory, kind)
        recheck = factory()
        with ownership.unscoped("tooling"):
            rec = await recheck.get(_model(kind), doc_id)
            started = audit_state.started_marker(rec)
        await recheck.commit()  # the re-check's read is done; its write comes later
        saver = await _open_save(factory, kind, doc_id, "second edit")

        async def _claim():
            with ownership.unscoped("tooling"):
                return await audit_state.claim_settle(recheck, rec, started)

        task = asyncio.create_task(_claim())
        await asyncio.sleep(WAIT)
        assert not task.done(), "the claim did not wait for the open save's row lock"
        await saver.commit()
        await saver.close()
        assert await asyncio.wait_for(task, timeout=30) is False
        await recheck.rollback()
        await recheck.close()
        _assert_pending_on(await _load(factory, kind, doc_id), kind, "second edit")
        await eng.dispose()

    asyncio.run(main())


@pytest.mark.parametrize("kind", KINDS)
def test_claim_first_the_save_waits_and_its_marker_lands_after(migrated, kind):
    from applire import ownership
    from applire.services import audit_state

    async def main():
        eng, factory = await _engine()
        _, doc_id = await _seed(factory, kind)
        recheck = factory()
        with ownership.unscoped("tooling"):
            rec = await recheck.get(_model(kind), doc_id)
            started = audit_state.started_marker(rec)
            assert await audit_state.claim_settle(recheck, rec, started) is True

        task = asyncio.create_task(_save(factory, kind, doc_id, "second edit"))
        await asyncio.sleep(WAIT)
        assert not task.done(), "the save did not wait for the claim's row lock"
        audit_state.record_audit(rec, ran=True)  # the re-check's own result for save 1
        await recheck.commit()
        await recheck.close()
        await asyncio.wait_for(task, timeout=30)
        _assert_pending_on(await _load(factory, kind, doc_id), kind, "second edit")
        await eng.dispose()

    asyncio.run(main())


# ── the whole settle step ──


def _settle_patches(kind, *, on_render=None, on_truth=None):
    """Hermetic re-check: no browser, no model. ``on_render`` / ``on_truth`` run
    inside the render / the statement check (the moments a save can arrive)."""

    async def render(*a, **k):
        if on_render is not None:
            await on_render()
        return "<html></html>" if kind == "cv" else b"%PDF"

    async def truth(*a, **k):
        if on_truth is not None:
            await on_truth()
        return None  # the check could not run: the re-check records "not run"

    extract = patch("applire.services.ats_audit.extract_text_and_pages", new=MagicMock(return_value=("text", 1)))
    if kind == "cv":
        from applire.services import cv as cv_mod

        return [
            patch.object(cv_mod, "get_cv_html", new=AsyncMock(side_effect=render)),
            patch.object(cv_mod, "_html_to_pdf", new=AsyncMock(return_value=b"%PDF")),
            patch.object(cv_mod, "_truth_audit", new=AsyncMock(side_effect=truth)),
            extract,
        ]
    from applire.services import cover_letter as cl_mod

    return [
        patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(side_effect=render)),
        patch.object(cl_mod, "_letter_truth_audit", new=AsyncMock(side_effect=truth)),
        extract,
    ]


async def _run_settle(factory, kind, user_id, doc_id, **hooks):
    from contextlib import ExitStack

    from applire import ownership

    with ExitStack() as stack:
        for p in _settle_patches(kind, **hooks):
            stack.enter_context(p)
        with ownership.owner_context(user_id):
            async with factory() as db:
                rec = await db.get(_model(kind), doc_id)
                if kind == "cv":
                    from applire.services.cv import _update_ats_report

                    return await _update_ats_report(rec, db, critic=False)
                from applire.services.cover_letter import _update_ats_report_letter

                return await _update_ats_report_letter(rec, db, critic=False)


@pytest.mark.parametrize("kind", KINDS)
def test_a_save_committed_while_the_recheck_renders_stays_pending(migrated, kind):
    async def main():
        eng, factory = await _engine()
        user_id, doc_id = await _seed(factory, kind)

        async def second_save():
            await _save(factory, kind, doc_id, "second edit")

        settled = await _run_settle(factory, kind, user_id, doc_id, on_render=second_save)
        assert settled is False
        _assert_pending_on(await _load(factory, kind, doc_id), kind, "second edit")
        await eng.dispose()

    asyncio.run(main())


@pytest.mark.parametrize("kind", KINDS)
def test_a_save_arriving_during_the_statement_check_ends_pending(migrated, kind):
    """Whichever waits — the save on a row the re-check already wrote to, or the
    re-check's claim on the committed save — the row ends on save 2's text, pending."""

    async def main():
        eng, factory = await _engine()
        user_id, doc_id = await _seed(factory, kind)
        tasks: list[asyncio.Task] = []

        async def second_save():
            tasks.append(asyncio.create_task(_save(factory, kind, doc_id, "second edit")))
            await asyncio.sleep(WAIT)  # the check runs on; the save commits or waits meanwhile

        settled = await _run_settle(factory, kind, user_id, doc_id, on_truth=second_save)
        await asyncio.wait_for(tasks[0], timeout=30)
        assert settled in (True, False)
        _assert_pending_on(await _load(factory, kind, doc_id), kind, "second edit")
        await eng.dispose()

    asyncio.run(main())

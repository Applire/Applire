# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""T-7 at the delivery point: a letter sentence that states a lack of an item the
profile holds ("Django is new to me", Django a technology of a position) is an open
point on EVERY door that audits the delivered text, and every reader names it — the card
row (the T-7 line), the documents list and the agent's status. ADR-107 (DL-1): the PDF
and Word download are served (200) all the same; the person is informed, never refused.

The audit doors, one named seam test each (``PATH_*``): generation, "Jetzt prüfen"
(``/review/recheck``), the section editor's save ("Selbst bearbeiten", its background
re-audit), a take-out, and the agent's ``render_document``. Each drives the real route
or tool with 0 provider calls (the model work is faked at the provider seam).

A report stored before the field (``held_item_limits`` None) is not held by it until an
audit reads the text (``PRECEDENT_*``) — the ADR-099 / MD-G9 rule for a NEW control
and an old row (``audit_state`` NULL: "no audit-state hold, exactly as before").
The CV carries no such sentence and is not wired (``test_a_cv_has_no_held_limit_points``).
Personas are synthetic."""
from __future__ import annotations

import copy
import json
import sys
import uuid
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, str(Path(__file__).parent))

from applire.services import review_signals  # noqa: E402
from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse: the door signs its links
from test_gb_t_contradicted_denial import DJANGO_SENTENCE, PSD2_SENTENCE, profile  # noqa: E402
from test_mcp_render_document import _db_cm, db  # noqa: E402,F401
from test_sorbet_l_letter_open_points import _ats, _claim, _truth  # noqa: E402

TRACKING = "I own the tracking API."
UNBACKED = "I led the payments platform team of twelve engineers."
SIGNATURE = {"name": "Daniel Beispiel"}


def _body(*paragraphs):
    return {"body": {"paragraphs": ["Dear Hiring Manager,", *paragraphs, "Kind regards"]},
            "signature": dict(SIGNATURE)}


LACK = _body(f"{TRACKING} {DJANGO_SENTENCE}", PSD2_SENTENCE)
NO_LACK = _body(TRACKING, PSD2_SENTENCE)
CLEAN_TRUTH = _truth(_claim(TRACKING, "grounded"))


@pytest_asyncio.fixture
async def stored(db):  # noqa: F811
    """daniel5's case: the profile lists Django as a technology of his position AND
    records his "no hands-on Django"; the delivered letter (from before this version)
    says "Django is new to me", its stored report is clean."""
    from applire.models.cover_letter import GeneratedCoverLetter
    from applire.models.job import JobAnalysis
    from tests.support.profile_factory import make_master_profile

    job = JobAnalysis(
        id=uuid.uuid4(), raw_text_hash=uuid.uuid4().hex, raw_text="Senior Backend Engineer",
        role_title="Senior Backend Engineer", company_name="Payments Platform GmbH",
        required_skills=["Django"], nice_to_have_skills=[], keywords=[], seniority_level="senior",
        company_culture_signals=[], language_requirement="en",
    )
    prof = make_master_profile(id=uuid.uuid4(), profile_json=profile())
    db.add_all([job, prof])
    await db.flush()
    from tests.support.owners_3c import link_job

    await link_job(db, job.id)
    await db.commit()
    cl = GeneratedCoverLetter(
        id=uuid.uuid4(), job_analysis_id=job.id, profile_id=prof.id, template="classic_german",
        status="ready", document_language="en", pre_gen_inputs={}, origin="pipeline",
        letter_data=copy.deepcopy(LACK), ats_report=_ats(), truthfulness_report=copy.deepcopy(CLEAN_TRUTH),
    )
    db.add(cl)
    await db.commit()
    return SimpleNamespace(db=db, cl=cl, job=job, profile=prof)


@pytest_asyncio.fixture
async def client(db):  # noqa: F811
    from applire.auth import get_auth_provider
    from applire.auth.deps import admit_model_work, try_admit_model_work
    from applire.auth.no_auth import NoAuthProvider
    from applire.db.session import get_db
    from applire.routers import review as review_router
    from applire.routers.cover_letter import router as cl_router

    async def _get_db():
        yield db

    app = FastAPI()
    app.include_router(review_router.router)
    app.include_router(cl_router)
    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_auth_provider] = lambda: NoAuthProvider()
    app.dependency_overrides[review_router._get_provider] = lambda: object()
    app.dependency_overrides[admit_model_work] = lambda: None
    app.dependency_overrides[try_admit_model_work] = lambda: None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


def _audit_patches(db, truth=None):  # noqa: F811
    """The letter audit's model work and render, faked: the PDF, the ATS engine (its
    report carries the stored terminal-review row, as the carry-forward does), the
    truth self-audit (clean) and the outcome critic (not run). 0 provider calls."""
    from applire.schemas.ats import ATSReport

    return (
        patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(return_value=b"%PDF")),
        patch("applire.services.ats_audit.audit_cover_letter",
              side_effect=lambda *a, **k: ATSReport.model_validate(_ats())),
        patch("applire.services.cover_letter._letter_truth_audit",
              new=AsyncMock(return_value=copy.deepcopy(truth or CLEAN_TRUTH))),
        patch("applire.services.cover_letter._run_letter_critic",
              new=AsyncMock(side_effect=RuntimeError("no critic in a unit test"))),
        patch("applire.services.cover_letter.AsyncSessionLocal", return_value=_db_cm(db)),
    )


def _enter(stack, patches):
    for p in patches:
        stack.enter_context(p)


async def _named_on_every_reader(client, db, cl):  # noqa: F811
    """The T-7 point as each reader serves it: one point, the Django line; the file is served."""
    from applire.mcp.server import mcp
    from applire.services.documents import _open_points

    await db.refresh(cl)
    for fmt in ("docx", "pdf"):
        with patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(return_value=b"%PDF")):
            r = await client.get(f"/api/cover-letter/{cl.id}/{fmt}")
        assert r.status_code == 200, (fmt, r.status_code)  # ADR-107: never refused
        assert r.content[:2] == (b"PK" if fmt == "docx" else b"%P"), fmt
    r = await client.get(f"/api/cover-letter/{cl.id}/ats-report")
    row = next(c for c in r.json()["report"]["checks"] if c["id"] == "terminal-review")
    assert row["details_key"] == "terminal-review-open" and row["details_params"]["count"] == 1
    assert [(n["key"], n["subjects"]) for n in row["notes"]] == [("letter.limit_held", ["Django"])]
    assert "technology of a position" in row["notes"][0]["text"]
    assert _open_points(cl) == 1  # the documents list
    with patch("applire.mcp.server.get_db", return_value=_db_cm(db)), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        out = await mcp.call_tool("get_cover_letter_status", {"cover_letter_id": str(cl.id)})
    payload = json.loads((out[0] if isinstance(out, tuple) else out)[0].text)
    assert payload["open_points"]["count"] == 1 and payload["open_points"]["decided"] is False
    assert payload["open_points"]["tell_person_before_sending"] is True
    assert "html_url" in payload  # the link is always given


async def _decided_or_gone(client, db, cl):  # noqa: F811
    await db.refresh(cl)
    assert review_signals.open_points_pending(cl) is None
    r = await client.get(f"/api/cover-letter/{cl.id}/docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"


# ── the stored report ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_PRECEDENT_a_report_stored_before_the_field_names_no_point_until_an_audit_reads_it(client, stored):
    assert "held_item_limits" not in stored.cl.ats_report
    assert review_signals.held_limit_points(stored.cl) == []
    await _decided_or_gone(client, stored.db, stored.cl)


def test_a_report_that_found_none_names_no_point_and_a_cv_has_no_held_limit_points():
    rec = SimpleNamespace(letter_data={}, origin="pipeline", truthfulness_report=None, review_state=None,
                          audit_state=None, ats_report={**_ats(), "held_item_limits": []})
    assert review_signals.open_points_check(rec) is None
    cv = SimpleNamespace(tailored_data={}, ats_report={**_ats(), "document": "cv", "held_item_limits": [
        {"kind": "code", "key": "letter.limit_held", "subjects": ["Django"], "text": "x"}]})
    assert review_signals.held_limit_points(cv) == []


def test_a_line_the_open_review_row_already_lists_is_one_point():
    """Generation: the loop's delivered-draft note and the audit's fact are one line."""
    line = {"kind": "code", "key": "letter.limit_held", "subjects": ["Django"], "text": "Stated lack …"}
    ats = _ats(terminal_key="terminal-review-open", terminal_count=1, terminal_hash="h" * 16, notes=[line])
    rec = SimpleNamespace(letter_data={}, origin="pipeline", truthfulness_report=None, review_state=None,
                          audit_state=None, ats_report={**ats, "held_item_limits": [dict(line)]})
    served = review_signals.open_points_check(rec)
    assert served["details_params"]["count"] == 1
    assert [n["key"] for n in served["notes"]] == ["letter.limit_held"]


# ── the doors ────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_PATH_recheck_names_the_stored_letter_point_on_every_reader(client, stored):
    with ExitStack() as stack:
        _enter(stack, _audit_patches(stored.db))
        r = await client.post(f"/api/cover-letter/{stored.cl.id}/review/recheck", json={})
    assert r.status_code == 200, r.text
    await stored.db.refresh(stored.cl)
    assert [n["subjects"] for n in stored.cl.ats_report["held_item_limits"]] == [["Django"]]
    await _named_on_every_reader(client, stored.db, stored.cl)
    # the person decides it: "Passt so" on THIS point records the answer
    from applire.mcp.server import decide_open_points

    basis = review_signals.open_points_check(stored.cl)["open_points_hash"]
    with patch("applire.mcp.server.get_db", return_value=_db_cm(stored.db)):
        out = await decide_open_points(cover_letter_id=str(stored.cl.id), keep=True, basis=basis)
    assert out["open_points"]["decided"] is True
    await _decided_or_gone(client, stored.db, stored.cl)


@pytest.mark.asyncio
async def test_PATH_section_edit_names_and_clears_the_point_on_the_saved_text(client, stored):
    cl = stored.cl
    cl.letter_data = copy.deepcopy(NO_LACK)
    await stored.db.commit()
    with ExitStack() as stack:
        _enter(stack, _audit_patches(stored.db))
        r = await client.patch(f"/api/cover-letter/{cl.id}/section", json={
            "section": "body", "content": "\n\n".join(LACK["body"]["paragraphs"])})
        assert r.status_code == 200, r.text
        await _named_on_every_reader(client, stored.db, cl)
        r = await client.patch(f"/api/cover-letter/{cl.id}/section", json={
            "section": "body", "content": "\n\n".join(NO_LACK["body"]["paragraphs"])})
        assert r.status_code == 200, r.text
    await _decided_or_gone(client, stored.db, cl)


@pytest.mark.asyncio
async def test_PATH_take_out_reaudits_the_text_it_wrote(client, stored):
    """The person takes another flagged sentence out; the take-out's re-audit reads the
    letter that now ships — and the stated lack still stands in it."""
    from applire.services import review_state as rs

    cl = stored.cl
    cl.letter_data = _body(f"{TRACKING} {DJANGO_SENTENCE}", UNBACKED)
    cl.truthfulness_report = _truth(_claim(TRACKING, "grounded"), _claim(UNBACKED, "unbacked", "body[2]"))
    await stored.db.commit()

    async def _rewrite(kind, record, section_id, section_text, forms, provider, **kw):
        return SimpleNamespace(changed=True, after=section_text.replace(UNBACKED, "").strip())

    with ExitStack() as stack:
        _enter(stack, _audit_patches(stored.db))
        stack.enter_context(patch("applire.services.review_actions._rewriter", return_value=_rewrite))
        r = await client.post(f"/api/cover-letter/{cl.id}/review/take-out",
                              json={"finding_key": f"oracle:{rs.norm_quote(UNBACKED)}"})
    assert r.status_code == 200, r.text
    await stored.db.refresh(cl)
    assert UNBACKED not in json.dumps(cl.section_overrides)
    await _named_on_every_reader(client, stored.db, cl)


@pytest.mark.asyncio
async def test_PATH_agent_render_document_serves_the_rendered_letter_with_its_point(client, stored):
    from applire.mcp.server import mcp

    content = {"header": {"name": "Daniel Beispiel"}, "recipient": {"company": "Payments Platform GmbH"},
               **copy.deepcopy(LACK)}
    with ExitStack() as stack:
        _enter(stack, _audit_patches(stored.db))
        stack.enter_context(patch("applire.mcp.server.get_db", return_value=_db_cm(stored.db)))
        out = await mcp.call_tool("render_document", {
            "document_kind": "cover_letter", "content": content, "job_id": str(stored.job.id),
            "format": "docx"})
    result = json.loads((out[0] if isinstance(out, tuple) else out)[0].text)
    assert result["docx_base64"] and result["html_url"]  # ADR-107: served beside the point
    assert result["open_points"]["count"] == 1 and result["open_points"]["decided"] is False
    assert result["open_points"]["tell_person_before_sending"] is True
    assert [f["key"] for f in result["open_points"]["findings"]] == ["letter.limit_held"]
    from applire.models.cover_letter import GeneratedCoverLetter

    cl = await stored.db.get(GeneratedCoverLetter, uuid.UUID(result["document_id"]))
    await _named_on_every_reader(client, stored.db, cl)


@pytest.mark.asyncio
async def test_PATH_generation_persists_the_fact_and_names_it_on_the_delivered_letter(client, stored, monkeypatch):
    import applire.services.cover_letter as svc
    from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter

    monkeypatch.delenv("LETTER_PIPELINE", raising=False)
    cl = GeneratedCoverLetter(job_analysis_id=stored.job.id, profile_id=stored.profile.id,
                              template="classic_german", letter_data={}, pre_gen_inputs={},
                              status=CoverLetterStatus.pending.value)
    stored.db.add(cl)
    await stored.db.commit()

    async def fake_loop(**kw):
        return kw["draft"]

    provider = MagicMock()
    provider.aparse_json = AsyncMock(return_value=copy.deepcopy(LACK))
    with ExitStack() as stack:
        _enter(stack, _audit_patches(stored.db))
        stack.enter_context(patch("applire.services.cover_letter.get_provider", return_value=provider))
        stack.enter_context(patch("applire.services.cover_letter.review_and_refine",
                                  new=AsyncMock(side_effect=fake_loop)))
        await svc._render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=stored.job.id)
    await stored.db.refresh(cl)
    assert cl.status == CoverLetterStatus.ready.value, cl.status
    assert DJANGO_SENTENCE in json.dumps(cl.letter_data)
    assert [n["subjects"] for n in cl.ats_report["held_item_limits"]] == [["Django"]]
    held = review_signals.open_points_pending(cl)
    assert held is not None
    r = await client.get(f"/api/cover-letter/{cl.id}/docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"  # served; the point still stands
    assert [n["key"] for n in held["notes"] if n.get("kind") == "code"].count("letter.limit_held") == 1

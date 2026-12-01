# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ruling SG-20: the job analysis extracts "job context" and the statement check reads it.

* the bound (``services/job_context.bound_job_context``) and its rendering as a fenced
  block (ADR-084 point 30);
* the job analysis stores it (migration 0096) and serves it; an analysis made before
  this build (``NULL``) stays valid and serves ``None``;
* every door that audits a delivered document hands the posting's job context to the
  statement call: the agent's render (CV and letter), the web download, the agent's
  audit of the stored document, and the generation loop's truth round (CV and letter);
* without a job context the block is absent (the rule alone).
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse
from test_mcp_render_document import _cv_patches, _db_cm, db  # noqa: E402,F401
from test_adr101_field_doors import _content, seeded  # noqa: E402,F401

JC = ["Builds conveyor systems for airports", "Platform team of six in Cologne"]
MARK = "Builds conveyor systems for airports"


class _Recorder:
    """Statement-check calls are recorded and answered "backed"; every other call goes
    to the app's mock provider."""

    model = "double"

    def __init__(self) -> None:
        from applire.providers.llm.mock import MockLLMProvider

        self.mock = MockLLMProvider()
        self.prompts: list[str] = []

    def __getattr__(self, name):
        return getattr(self.mock, name)

    async def aparse_json(self, prompt, *, system=None, **kw):
        from applire.prompts.statement_check import STATEMENT_CHECK_SYSTEM_PROMPT

        if system != STATEMENT_CHECK_SYSTEM_PROMPT:
            return await self.mock.aparse_json(prompt, system=system, **kw)
        self.prompts.append(prompt)
        return {"analysis": "ok", "verdict": "backed", "profile_entry": ""}


@pytest.fixture(autouse=True)
def _fresh_verdicts():
    from applire.services.oracle import statement_check as stc

    stc._CACHE.clear()
    yield
    stc._CACHE.clear()


async def _set_job_context(seeded, value):  # noqa: F811
    from applire.models.job import JobAnalysis

    job = await seeded["db"].get(JobAnalysis, seeded["job_id"])
    job.job_context = value
    await seeded["db"].commit()


async def _render(seeded, content, provider, kind="cv"):  # noqa: F811
    from applire.mcp.server import mcp

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4, \
         patch("applire.services.cv.get_provider", return_value=provider), \
         patch("applire.services.cover_letter.get_provider", return_value=provider), \
         patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(return_value=b"%PDF")), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        out = await mcp.call_tool("render_document", {
            "document_kind": kind, "content": content, "job_id": str(seeded["job_id"]), "format": "pdf",
        })
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


_LETTER = {"body": {"paragraphs": [
    "Seit 2020 entwickle ich bei Brückenbau Fintech Zahlungsdienste in Python und Go für unsere Partnerbanken.",
    "Ihre Plattform verbindet Zahlungen und Logistik, was zu meiner Arbeit passt.",
]}}


# ── the bound and the block ─────────────────────────────────────────────────

def test_the_bound_keeps_eight_short_plain_distinct_strings():
    from applire.services.job_context import JOB_CONTEXT_MAX_CHARS, bound_job_context

    raw = ["A​ plant", "a plant", "x" * (JOB_CONTEXT_MAX_CHARS + 1), 7, None, "", "Team\nof six",
           *[f"item {i}" for i in range(12)]]
    got = bound_job_context(raw)
    assert got[:2] == ["A plant", "Team of six"]
    assert len(got) == 8 and all(isinstance(x, str) and len(x) <= JOB_CONTEXT_MAX_CHARS for x in got)
    assert bound_job_context("A plant") == [] and bound_job_context(None) == []


def test_an_item_at_the_length_limit_stays_and_one_over_is_dropped_whole():
    from applire.services.job_context import JOB_CONTEXT_MAX_CHARS, bound_job_context

    assert bound_job_context(["y" * JOB_CONTEXT_MAX_CHARS]) == ["y" * JOB_CONTEXT_MAX_CHARS]
    assert bound_job_context(["y" * (JOB_CONTEXT_MAX_CHARS + 1), "short"]) == ["short"]


def test_the_block_is_fenced_posting_content_and_absent_without_items():
    from applire.prompts.statement_check import JOB_CONTEXT_HEADER, render_job_context
    from applire.services.untrusted_text import FENCE_CLOSE, FENCE_OPEN

    block = render_job_context(JC)
    assert block.startswith(JOB_CONTEXT_HEADER) and FENCE_OPEN in block and FENCE_CLOSE in block
    assert block.index(FENCE_OPEN) < block.index(MARK) < block.index(FENCE_CLOSE)
    assert render_job_context(None) == "" and render_job_context([]) == "" and render_job_context("x") == ""


def test_the_prompt_shows_the_job_context_only_when_there_is_one():
    from applire.prompts.statement_check import JOB_CONTEXT_HEADER, build_statement_check_prompt

    kw = dict(statement="Your plant fits my work.", where="letter", document_kind="letter", language="en",
              profile={"skills": [{"name": "Python"}]})
    assert JOB_CONTEXT_HEADER in build_statement_check_prompt(**kw, job_context=JC)
    assert JOB_CONTEXT_HEADER not in build_statement_check_prompt(**kw)
    assert JOB_CONTEXT_HEADER not in build_statement_check_prompt(**kw, job_context=[])


def test_prompt_v5_carries_the_employer_rule():
    from applire.prompts import statement_check as sc

    assert sc.STATEMENT_CHECK_PROMPT_VERSION == "v5"
    s = sc.STATEMENT_CHECK_SYSTEM_PROMPT
    assert 'An employer part is never a reason for "not_backed".' in s
    assert "the job context never backs it" in s
    assert "When no job context is shown, do not judge the employer's part at all." in s
    assert "needs no backing" not in s  # the v4 sentence it replaces


# ── the job analysis stores and serves it ───────────────────────────────────

def _analysis(**extra):
    return {"company_name": "Bandwerk GmbH", "role_title": "Backend Engineer", "required_skills": ["Python"],
            "nice_to_have_skills": [], "keywords": ["Python"], "seniority_level": None,
            "company_culture_signals": [], "language_requirement": "English", **extra}


@pytest.mark.asyncio
@pytest.mark.parametrize("given,stored", [
    (JC, JC),
    (None, []),  # the key missing: an analysis of this build stores [] (never NULL)
    (["ok", 3, "x" * 400], ["ok"]),
])
async def test_the_analysis_stores_the_bounded_job_context(db, given, stored):  # noqa: F811
    from applire.models.job import JobAnalysis
    from applire.services import job as job_svc

    payload = _analysis(**({} if given is None else {"job_context": given}))
    provider = AsyncMock()
    provider.aparse_json = AsyncMock(return_value=payload)
    with patch("applire.services.job.LLM_REVIEW_MAX_RETRIES", 0):
        resp = await job_svc.analyze_jd("Backend Engineer at Bandwerk GmbH. Python.", db, provider,
                                        user_id=uuid.uuid4())
    row = await db.get(JobAnalysis, resp.id)
    assert row.job_context == stored and resp.job_context == stored


@pytest.mark.asyncio
async def test_an_analysis_made_before_this_build_serves_none(seeded):  # noqa: F811
    from applire.models.job import JobAnalysis
    from applire.schemas.job import JobAnalysisResponse

    job = await seeded["db"].get(JobAnalysis, seeded["job_id"])
    assert job.job_context is None
    assert JobAnalysisResponse.model_validate(job).job_context is None


def test_the_agent_door_marks_the_job_context_as_posting_content():
    from applire.mcp.server import _JD_DERIVED_FIELDS

    assert "job_context" in _JD_DERIVED_FIELDS["analyze_jd"]


def test_the_reviewer_sees_the_job_context():
    from applire.services.jd_grounding import reviewer_view

    assert reviewer_view({"job_context": JC, "level_changes": []}) == {"job_context": JC}


# ── every door hands the posting's job context to the call ─────────────────

def _carried(prov) -> bool:
    return bool(prov.prompts) and all(MARK in p for p in prov.prompts)


@pytest.mark.asyncio
async def test_the_agents_cv_render_reads_the_job_context(seeded):  # noqa: F811
    await _set_job_context(seeded, JC)
    prov = _Recorder()
    await _render(seeded, _content(company="Nordlicht Logistik"), prov)
    assert _carried(prov)


@pytest.mark.asyncio
async def test_the_agents_letter_render_reads_the_job_context(seeded):  # noqa: F811
    await _set_job_context(seeded, JC)
    prov = _Recorder()
    await _render(seeded, _LETTER, prov, kind="cover_letter")
    assert _carried(prov)


@pytest.mark.asyncio
async def test_without_a_job_context_the_block_is_absent(seeded):  # noqa: F811
    from applire.prompts.statement_check import JOB_CONTEXT_HEADER

    prov = _Recorder()
    await _render(seeded, _LETTER, prov, kind="cover_letter")
    assert prov.prompts and not any(JOB_CONTEXT_HEADER in p for p in prov.prompts)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["cv", "cover_letter"])
async def test_the_agents_audit_of_the_stored_document_reads_the_job_context(seeded, kind):  # noqa: F811
    from applire.mcp.server import audit_document as mcp_audit
    from applire.models.cover_letter import GeneratedCoverLetter
    from applire.models.cv import GeneratedCV

    content = _content(company="Nordlicht Logistik") if kind == "cv" else _LETTER
    result = await _render(seeded, content, _Recorder(), kind=kind)
    await _set_job_context(seeded, JC)
    model = GeneratedCV if kind == "cv" else GeneratedCoverLetter
    row = await seeded["db"].get(model, uuid.UUID(result["document_id"]))
    row.truthfulness_report = None
    await seeded["db"].commit()
    prov = _Recorder()
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])), \
         patch("applire.mcp.server.get_provider", return_value=prov):
        await mcp_audit(document_id=result["document_id"])
    assert _carried(prov)


@pytest.mark.asyncio
async def test_the_web_download_reads_the_job_context(seeded):  # noqa: F811
    from sqlalchemy import select

    from applire.models.cv import GeneratedCV
    from applire.models.profile import MasterProfile
    from applire.services import cv as cv_svc

    await _set_job_context(seeded, JC)
    db_ = seeded["db"]
    profile = (await db_.execute(select(MasterProfile))).scalars().first()
    record = GeneratedCV(
        id=uuid.uuid4(), job_analysis_id=seeded["job_id"], profile_id=profile.id, user_id=profile.user_id,
        status="ready", origin="pipeline", document_language="de", tailored_data=_content(company="Nordlicht Logistik"),
    )
    db_.add(record)
    await db_.commit()
    prov = _Recorder()
    with patch("applire.services.cv.get_provider", return_value=prov), \
         patch("applire.services.cv.get_cv_html", new=AsyncMock(return_value="<html></html>")), \
         patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"%PDF")), \
         patch("applire.services.ats_audit.extract_text_and_pages", return_value=("Anna Bauer Python", 2)):
        await cv_svc._update_ats_report(record, db_)
    assert _carried(prov)


@pytest.mark.asyncio
async def test_the_cv_generation_truth_round_and_its_delivered_audit_read_the_job_context():
    """The generation loop (``cv._truth_audit`` in the truth round and in
    ``_update_ats_report``) on the terminal-review harness."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import test_cv_terminal_review as tct
    from applire.db.session import Base
    from applire.models.job import JobAnalysis
    from applire.services.oracle import statement_check as stc

    seen: list = []
    real = stc.apply_statement_check

    async def spy(results, **kw):
        seen.append(kw.get("job_context"))
        return await real(results, **kw)

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    try:
        ids = await tct._seed(session)
        job = await session.get(JobAnalysis, ids[0])
        job.job_context = JC
        await session.commit()
        await tct._run_pipeline(session, ids, extra_patches=[
            patch("applire.services.oracle.statement_check.apply_statement_check", new=spy)])
    finally:
        await session.close()
        await engine.dispose()
    assert len(seen) >= 2 and all(s == JC for s in seen), seen


@pytest.mark.asyncio
async def test_the_letter_generation_truth_round_reads_the_job_context(seeded):  # noqa: F811
    from applire.services import cover_letter as cl_svc
    from applire.services.oracle import statement_check as stc

    await _set_job_context(seeded, JC)
    seen: list = []
    real = stc.apply_statement_check

    async def spy(results, **kw):
        seen.append(kw.get("job_context"))
        return await real(results, **kw)

    with patch("applire.services.oracle.statement_check.apply_statement_check", new=spy):
        await _render(seeded, _LETTER, _Recorder(), kind="cover_letter")
    # the agent door's letter goes through the delivered audit; the generation loop's
    # truth round is pinned at its call site below
    assert seen and all(s == JC for s in seen)
    src = Path(cl_svc.__file__).read_text(encoding="utf-8")
    assert src.count('job_context=getattr(job, "job_context", None)') == 1
    assert src.count('job_context=getattr(judgement_job, "job_context", None)') == 1

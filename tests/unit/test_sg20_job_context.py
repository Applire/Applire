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
        self.systems: list[str] = []

    def __getattr__(self, name):
        return getattr(self.mock, name)

    async def aparse_json(self, prompt, *, system=None, **kw):
        from applire.prompts.statement_check import is_statement_check_system

        if not is_statement_check_system(system):
            return await self.mock.aparse_json(prompt, system=system, **kw)
        self.prompts.append(prompt)
        self.systems.append(system)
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

    assert sc.STATEMENT_CHECK_PROMPT_VERSION == "v4+employer-rule"
    s = sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER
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
async def test_a_cv_statement_never_sees_the_job_context(seeded):  # noqa: F811
    """SG-20 is a letter matter: a CV statement gets the CV prompt byte for byte."""
    from applire.prompts.statement_check import JOB_CONTEXT_HEADER, STATEMENT_CHECK_SYSTEM_PROMPT_CV

    await _set_job_context(seeded, JC)
    prov = _Recorder()
    await _render(seeded, _content(company="Nordlicht Logistik"), prov)
    assert prov.prompts and not any(JOB_CONTEXT_HEADER in p or MARK in p for p in prov.prompts)
    assert set(prov.systems) == {STATEMENT_CHECK_SYSTEM_PROMPT_CV}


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
    from applire.services.oracle import statement_check as stc

    stc._CACHE.clear()  # the CV prompt does not change with the job context, so the render's verdicts would be reused
    prov = _Recorder()
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])), \
         patch("applire.mcp.server.get_provider", return_value=prov):
        await mcp_audit(document_id=result["document_id"])
    if kind == "cv":
        assert prov.prompts and not any(MARK in p for p in prov.prompts)
    else:
        assert _carried(prov)


CV_SYSTEM_SHA256 = "67d380f4a427d2a08148f7f28493075bcbd9a37de64391296e8383ae491c77c1"  # v4+C1 (O-8), as measured
CV_PROMPT_SHA256 = "558e706a5b9ad12320d66dc3d932e9804da0155261d6a82f915ea18c93353f3c"


def test_the_cv_prompt_is_the_measured_one_byte_for_byte():
    """The system pin is the sha256 of the CV system prompt measured in O-8 ("v4+C1": v4 at
    0ab12902 with its no-figure line changed); the user-prompt pin is v4's, for the input below. A CV statement in the merged
    code gets exactly those bytes, job context given or not."""
    import hashlib

    from applire.prompts import statement_check as sc

    profile = {"work_experience": [{"id": "w1", "role": "Backend Engineer", "company": "Cargonaut", "start_date": "2021-03",
                                    "responsibilities": ["Built Python services."], "technologies": ["Python"]}],
               "skills": [{"name": "Python", "status": "confirmed"}],
               "metadata": {"denied_concepts": [{"concept": "Kubernetes", "statement": "Never in production."}]}}
    kw = dict(statement="Built Python services at Cargonaut.", where="CV, a bullet under Backend Engineer, Cargonaut",
              document_kind="cv", language="en", profile=profile, question=sc.GENERAL_QUESTION, paragraph=None,
              denied_terms=["Kubernetes"],
              facts=[{"verdict": "grounded", "detail_key": "figuresTrace", "detail_params": {}, "figures": [], "evidence": []}])
    assert hashlib.sha256(sc.statement_check_system("cv").encode()).hexdigest() == CV_SYSTEM_SHA256
    for jc in (None, JC):
        assert hashlib.sha256(sc.build_statement_check_prompt(**kw, job_context=jc).encode()).hexdigest() == CV_PROMPT_SHA256
    assert sc.statement_check_system("letter") == sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER
    assert sc.statement_check_system("cover_letter") == sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER
    assert sc.STATEMENT_CHECK_PROMPT_VERSIONS == {"cv": "v4+C1", "letter": "v4+employer-rule"}


def test_the_letter_prompt_alone_carries_the_employer_rule():
    from applire.prompts import statement_check as sc

    assert "An employer part is never a reason" not in sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV
    assert "needs no backing" in sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV


@pytest.mark.asyncio
async def test_a_cached_verdict_is_bound_to_its_system_prompt():
    from applire.prompts import statement_check as sc
    from applire.services.oracle import statement_check as stc

    prov = _Recorder()
    sem = __import__("asyncio").Semaphore(2)
    for system in (sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV, sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER):
        await stc._check_one(prov, "the same prompt", "double", sem, stc._Bound(10), system)
    assert prov.systems == [sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV, sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER]


@pytest.mark.asyncio
async def test_the_cv_call_drops_a_job_context_it_is_given():
    """Even a caller that passes the job context for a CV gets the CV prompt."""
    from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict
    from applire.services.oracle import statement_check as stc

    prov = _Recorder()
    r = ClaimResult(claim=Claim(text="Built conveyor software.", location="summary[0]", kind="sentence"),
                    verdict=ClaimVerdict(verdict="unverifiable", checker="grounding", detail_key="noCloseEvidence"))
    await stc.apply_statement_check([r], document_kind="cv", document_language="en",
                                    profile={"skills": [{"name": "Python"}]}, provider=prov, job_context=JC)
    assert prov.prompts and not any(MARK in p for p in prov.prompts)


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


C1_LINE = ("- Work the person said has no figure: a statement that gives that work a result figure the profile does not "
           "record for it is not backed. A count, size or period the profile records for that same work (for example "
           "how many projects) is not such a figure.\n")
V4_NO_FIGURE_LINE = "- Work the person said has no figure: a statement that gives that work a figure as its result is not backed.\n"


def test_the_cv_prompt_carries_the_narrowed_no_figure_rule_and_the_letter_prompt_does_not():
    """O-8: the CV prompt's no-figure rule is narrowed to a result figure the profile does not record
    for that work; the letter prompt keeps v4's line (only the CV prompt was measured)."""
    from applire.prompts import statement_check as sc

    assert sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV.count(C1_LINE) == 1
    assert V4_NO_FIGURE_LINE not in sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV
    assert sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER.count(V4_NO_FIGURE_LINE) == 1
    assert C1_LINE not in sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER
    import hashlib

    v4 = sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV.replace(C1_LINE, V4_NO_FIGURE_LINE)  # one line swapped, nothing else
    assert hashlib.sha256(v4.encode()).hexdigest() == "bdb0d4c3f60278103f1195c427788626c5bdc1b210758b2f62f102162367148c"

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""US251 (E044, ADR-054) — MCP `render_document`.

À-la-carte contract: the tool must work with NO prior generate_*/start_flow
call (analyze_jd → render_document only), return the reports inline, and
reject bad input with agent-actionable errors.
"""
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from mcp.shared.exceptions import McpError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse: the MCP door signs its document links (ADR-091 cl. 18)


@pytest.fixture(autouse=True)
def _statement_call_on_the_mock_reader():
    """ADR-103: the delivered audit's statement call runs for real, answered by the
    mock reader (it agrees with the comparisons) — this file has no provider key, and
    an unanswered call holds the document as not re-checked."""
    from applire.providers.llm.mock import MockLLMProvider
    from applire.services.oracle import statement_check as _sc

    real = _sc.apply_statement_check

    async def _on_mock(results, **kw):
        kw["provider"] = MockLLMProvider()
        return await real(results, **kw)

    with patch("applire.services.oracle.statement_check.apply_statement_check", new=_on_mock):
        yield


_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

PROFILE_JSON = {
    "personal_info": {"name": "Anna Bauer", "photo_url": "uploads/photos/anna.jpg"},
    "professional_summary": {"en": "Engineer focused on backend platforms."},
    "work_experience": [
        {
            "company": "Acme GmbH",
            "role": "Backend Engineer",
            "start_date": "2019-03",
            "end_date": "2023-05",
            "achievements": ["Led a team of 12 engineers."],
        }
    ],
    "skills": [{"name": "Python"}],
}

AGENT_CV_CONTENT = {
    "contact": {"name": "Anna Bauer", "email": "anna@example.de", "location": "Berlin"},
    "summary": "Backend engineer with platform focus.",
    "work_history": [
        {
            "company": "Acme GmbH",
            "role": "Backend Engineer",
            "start_date": "2019-03",
            "end_date": "2023-05",
            "bullets": ["Led a team of 12 engineers."],
        }
    ],
    "skills": ["Python"],
    "show_photo": False,
}

AGENT_LETTER_CONTENT = {
    "header": {"name": "Anna Bauer", "address": "Hauptstraße 42, 10115 Berlin"},
    "recipient": {"name": "Frau Schmidt", "company": "TechVision GmbH"},
    "body": {"paragraphs": ["Sehr geehrte Frau Schmidt,", "Hauptteil.", "Schluss."]},
    "signature": {"name": "Anna Bauer"},
}


@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base  # noqa: F401
    import applire.models.user  # noqa: F401
    import applire.models.job  # noqa: F401
    import applire.models.profile  # noqa: F401
    import applire.models.gap  # noqa: F401
    import applire.models.cv  # noqa: F401
    import applire.models.cover_letter  # noqa: F401
    import applire.models.session  # noqa: F401
    import applire.models.flow  # noqa: F401
    import applire.models.uploads  # noqa: F401
    import applire.models.application  # noqa: F401
    import applire.models.color_profile  # noqa: F401
    import applire.models.company  # noqa: F401
    import applire.models.user_settings  # noqa: F401
    from applire.db.session import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _db_cm(session):
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


@pytest_asyncio.fixture
async def seeded(db):
    """analyze_jd-equivalent state ONLY: one job, one profile. No flow, no
    generate_* row — proving the à-la-carte property."""
    from applire.models.job import JobAnalysis
    from tests.support.profile_factory import make_master_profile

    job_id, profile_id = uuid.uuid4(), uuid.uuid4()
    db.add_all(
        [
            JobAnalysis(
                id=job_id,
                raw_text_hash="mcp-render",
                raw_text="Backend Engineer job",
                role_title="Backend Engineer",
                required_skills=["Python"],
                nice_to_have_skills=[],
                keywords=["Python"],
                seniority_level="senior",
                company_culture_signals=[],
                language_requirement="de",
            ),
            make_master_profile(
                id=profile_id,
                profile_json=PROFILE_JSON,
                created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            ),
        ]
    )
    await db.flush()
    from tests.support.owners_3c import link_job

    await link_job(db, job_id)
    await db.commit()
    return {"db": db, "job_id": job_id}


def _cv_patches(session):
    return (
        patch("applire.mcp.server.get_db", return_value=_db_cm(session)),
        patch("applire.services.cv.get_cv_html", new=AsyncMock(return_value="<html></html>")),
        patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"%PDF")),
        patch(
            "applire.services.ats_audit.extract_text_and_pages",
            return_value=("Anna Bauer Python", 2),
        ),
    )


@pytest.mark.asyncio
async def test_input_validation_errors():
    from applire.mcp.server import render_document

    cases = [
        # bad kind
        {"document_kind": "resume", "content": {"x": 1}, "job_id": str(uuid.uuid4())},
        # empty content
        {"document_kind": "cv", "content": {}, "job_id": str(uuid.uuid4())},
        # bad template
        {
            "document_kind": "cv",
            "content": dict(AGENT_CV_CONTENT),
            "job_id": str(uuid.uuid4()),
            "template": "fancy",
        },
        # target_pages on a letter
        {
            "document_kind": "cover_letter",
            "content": dict(AGENT_LETTER_CONTENT),
            "job_id": str(uuid.uuid4()),
            "target_pages": 1,
        },
        # target_pages < 1
        {
            "document_kind": "cv",
            "content": dict(AGENT_CV_CONTENT),
            "job_id": str(uuid.uuid4()),
            "target_pages": 0,
        },
    ]
    for kwargs in cases:
        with pytest.raises(McpError) as exc_info:
            await render_document(**kwargs)
        assert exc_info.value.error.code == -32602, kwargs


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_target", [11, 999])
async def test_render_document_rejects_target_pages_above_max(bad_target):
    """#379: the floor (>= 1) was validated here; the ceiling was not — an
    unbounded target_pages fed straight into the per-role bullet-budget math and
    produced inert "max 1002 bullet(s)" ceilings on a captured target_pages=999
    run. Mirrors the existing fail-loud style (no silent clamping)."""
    from applire.constants import MAX_TARGET_PAGES
    from applire.mcp.server import render_document

    with pytest.raises(McpError, match=f"target_pages must be between 1 and {MAX_TARGET_PAGES}"):
        await render_document(
            document_kind="cv",
            content=dict(AGENT_CV_CONTENT),
            job_id=str(uuid.uuid4()),
            target_pages=bad_target,
        )


@pytest.mark.asyncio
async def test_alacarte_cv_render_returns_reports_inline(seeded):
    from applire.mcp.server import render_document
    from applire.models.cv import GeneratedCV
    from sqlalchemy import select

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4:
        result = await render_document(
            document_kind="cv",
            content=dict(AGENT_CV_CONTENT),
            job_id=str(seeded["job_id"]),
            target_pages=2,
        )

    assert result["status"] == "ready"
    assert result["document_kind"] == "cv"
    assert result["schema_version"] == "cv/1"
    assert result["ats_report"] is not None
    assert result["truthfulness_report"] is not None
    assert f"/api/cv/{result['document_id']}/pdf" in result["pdf_url"]

    row = (await seeded["db"].execute(select(GeneratedCV))).scalar_one()
    assert row.origin == "agent"
    assert str(row.id) == result["document_id"]


@pytest.mark.asyncio
async def test_alacarte_letter_render(seeded):
    from applire.mcp.server import render_document
    from applire.schemas.ats import ATSCheck, ATSKeywordCoverage, ATSReport

    report = ATSReport(
        document="cover_letter",
        checks=[ATSCheck(id="contact-name", status="pass")],
        keywords=ATSKeywordCoverage(present=["Python"], missing=[]),
        passed=1,
        failed=0,
    )
    with (
        patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])),
        patch(
            "applire.services.cover_letter_pdf.render_pdf",
            new=AsyncMock(return_value=b"%PDF"),
        ),
        patch("applire.services.ats_audit.audit_cover_letter", return_value=report),
    ):
        result = await render_document(
            document_kind="cover_letter",
            content=dict(AGENT_LETTER_CONTENT),
            job_id=str(seeded["job_id"]),
        )

    assert result["status"] == "ready"
    assert result["schema_version"] == "cover-letter/1"
    assert result["truthfulness_report"] is not None
    assert f"/api/cover-letter/{result['document_id']}/pdf" in result["pdf_url"]


@pytest.mark.asyncio
async def test_alacarte_letter_render_ats_report_not_applicable_excluded_from_totals(seeded):
    """E057/ADR-079 clause 4 groundwork (#629, story #637) — the MCP door's
    ATS report summary. render_document echoes back whatever the audit
    engine returns; a not_applicable check must reach the agent with its
    count in its own bucket, never folded into passed/failed. No producer
    constructs one yet — this mocks the audit engine's return value the same
    way test_alacarte_letter_render does above, with a not_applicable check
    added, and calls the REAL render_document MCP tool function so the
    assertion covers the tool's actual JSON-serialised response shape."""
    from applire.mcp.server import render_document
    from applire.schemas.ats import ATSCheck, ATSKeywordCoverage, ATSReport

    report = ATSReport(
        document="cover_letter",
        checks=[
            ATSCheck(id="contact-name", status="pass"),
            ATSCheck(id="body", status="fail", details="paragraph not found"),
            ATSCheck(id="page-length", status="not_applicable"),
        ],
        keywords=ATSKeywordCoverage(present=["Python"], missing=[]),
        passed=1,
        failed=1,
        not_applicable=1,
    )
    with (
        patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])),
        patch(
            "applire.services.cover_letter_pdf.render_pdf",
            new=AsyncMock(return_value=b"%PDF"),
        ),
        patch("applire.services.ats_audit.audit_cover_letter", return_value=report),
    ):
        result = await render_document(
            document_kind="cover_letter",
            content=dict(AGENT_LETTER_CONTENT),
            job_id=str(seeded["job_id"]),
        )

    assert result["status"] == "ready"
    ats_report = result["ats_report"]
    assert ats_report is not None
    assert ats_report["passed"] == 1
    assert ats_report["failed"] == 1
    assert ats_report["not_applicable"] == 1
    # Never folded into either bucket — 3 checks total, 2 gradable.
    assert ats_report["passed"] + ats_report["failed"] == 2
    assert len(ats_report["checks"]) == 3


@pytest.mark.asyncio
async def test_unknown_field_surfaces_field_path(seeded):
    from applire.mcp.server import render_document

    content = dict(AGENT_CV_CONTENT)
    content["work_experience"] = content.pop("work_history")  # classic agent typo
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])):
        with pytest.raises(McpError) as exc_info:
            await render_document(
                document_kind="cv", content=content, job_id=str(seeded["job_id"])
            )
    assert exc_info.value.error.code == -32602
    assert "work_experience" in exc_info.value.error.message


@pytest.mark.asyncio
async def test_unknown_job_raises_not_found(db):
    from applire.mcp.server import render_document

    with patch("applire.mcp.server.get_db", return_value=_db_cm(db)):
        with pytest.raises(McpError) as exc_info:
            await render_document(
                document_kind="cv",
                content=dict(AGENT_CV_CONTENT),
                job_id=str(uuid.uuid4()),
            )
    assert exc_info.value.error.code == -32001


@pytest.mark.asyncio
async def test_render_document_rejects_unknown_format():
    """US298 (E057 task 1.5): `format` joins the other fail-fast input checks
    — an agent typo must not reach the DB layer."""
    from applire.mcp.server import render_document

    with pytest.raises(McpError) as exc_info:
        await render_document(
            document_kind="cv",
            content=dict(AGENT_CV_CONTENT),
            job_id=str(uuid.uuid4()),
            format="odt",
        )
    assert exc_info.value.error.code == -32602


@pytest.mark.asyncio
async def test_alacarte_cv_render_default_format_has_no_docx_keys(seeded):
    """The office-format keys are ADDITIVE (US298) — omitting `format` (or
    passing 'pdf') must leave the pinned pdf/html response shape unchanged."""
    from applire.mcp.server import render_document

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4:
        result = await render_document(
            document_kind="cv",
            content=dict(AGENT_CV_CONTENT),
            job_id=str(seeded["job_id"]),
        )

    assert "docx_url" not in result
    assert "docx_base64" not in result
    assert "docx_filename" not in result


@pytest.mark.asyncio
async def test_alacarte_cv_render_docx_format_calls_the_shared_writer(seeded):
    """US298 (E057 task 1.5, ADR-058 cl.2 / ADR-066): `format='docx'` returns
    the SAME artefact `GET /api/cv/{id}/docx` serves — reached by calling
    `services.cv.get_cv_docx`, the identical function the REST route calls,
    never a parallel writer. Cross-door byte/text parity is asserted
    separately in `tests/unit/test_office_export_doors.py`; this test pins
    the MCP-side response SHAPE and that the embedded bytes are a real,
    content-bearing .docx (not empty/placeholder bytes)."""
    import base64 as b64

    from applire.mcp.server import render_document
    from applire.services.office_export.extract import extract_docx_text

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4:
        result = await render_document(
            document_kind="cv",
            content=dict(AGENT_CV_CONTENT),
            job_id=str(seeded["job_id"]),
            format="docx",
        )

    assert result["status"] == "ready"
    assert result["document_id"]
    assert f"/api/cv/{result['document_id']}/docx" in result["docx_url"]
    assert result["docx_filename"].endswith(".docx")
    docx_bytes = b64.b64decode(result["docx_base64"])
    assert docx_bytes[:2] == b"PK", "a .docx is a zip container"
    text = extract_docx_text(docx_bytes)
    assert "Anna Bauer" in text
    assert "Led a team of 12 engineers." in text
    # Additive: the existing pdf/html fields are still present too.
    assert f"/api/cv/{result['document_id']}/pdf" in result["pdf_url"]


@pytest.mark.asyncio
async def test_alacarte_letter_render_docx_format(seeded):
    """Letter twin of the CV docx-format test above."""
    import base64 as b64

    from applire.mcp.server import render_document
    from applire.providers.llm.mock import MockLLMProvider
    from applire.schemas.ats import ATSCheck, ATSKeywordCoverage, ATSReport
    from applire.services.office_export.extract import extract_docx_text

    report = ATSReport(
        document="cover_letter",
        checks=[ATSCheck(id="contact-name", status="pass")],
        keywords=ATSKeywordCoverage(present=["Python"], missing=[]),
        passed=1,
        failed=0,
    )
    with (
        patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])),
        patch(
            "applire.services.cover_letter_pdf.render_pdf",
            new=AsyncMock(return_value=b"%PDF"),
        ),
        patch("applire.services.ats_audit.audit_cover_letter", return_value=report),
        # A provider that answers: an unreachable one leaves this cross-language
        # letter's truth audit incomplete, and the download is then held (MD-G13).
        patch("applire.services.cover_letter.get_provider", return_value=MockLLMProvider()),
    ):
        result = await render_document(
            document_kind="cover_letter",
            content=dict(AGENT_LETTER_CONTENT),
            job_id=str(seeded["job_id"]),
            format="docx",
        )

    assert result["status"] == "ready"
    assert f"/api/cover-letter/{result['document_id']}/docx" in result["docx_url"]
    docx_bytes = b64.b64decode(result["docx_base64"])
    assert docx_bytes[:2] == b"PK"
    text = extract_docx_text(docx_bytes)
    assert "Anna Bauer" in text
    assert "Hauptteil." in text


@pytest.mark.asyncio
async def test_schema_resources_serve_versioned_contracts():
    import json

    from applire.mcp.server import resource_schema_cv, resource_schema_cover_letter

    cv = json.loads(await resource_schema_cv())
    assert cv["schema_version"] == "cv/1"
    assert "work_history" in cv["json_schema"]["properties"]

    letter = json.loads(await resource_schema_cover_letter())
    assert letter["schema_version"] == "cover-letter/1"
    assert "body" in letter["json_schema"]["properties"]


# MD-23: these tests pin a tool's own logic on a seeded job without an
# application link; posting access is pinned by test_cross_user_isolation.py.
# (Opt-in mark, not a module autouse fixture: under the combined two-tree run an
# autouse fixture here leaked into other modules' tests.)
from tests.support.mcp_door import posting_access_granted  # noqa: E402,F401

_marks = globals().get("pytestmark", [])
pytestmark = [*(_marks if isinstance(_marks, list) else [_marks]), pytest.mark.usefixtures("posting_access_granted")]


# ---------------------------------------------------------------------------
# Agent collector #788 line 38 — one letter spelling must not refuse the other
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_hyphen_spelling_of_the_letter_kind_is_accepted_and_canonicalised(seeded):
    """788:L38: `schema://cover-letter` and `schema_version: "cover-letter/1"`
    spell the letter with a hyphen, `document_kind` with an underscore — an agent
    that copied the resource's spelling was refused. The hyphen form is an alias;
    the result always reports the canonical `cover_letter`. Driven through
    `mcp.call_tool` so the real input schema and the identity wrapper run."""
    import json as _json

    from applire.mcp.server import mcp
    from applire.schemas.ats import ATSCheck, ATSKeywordCoverage, ATSReport

    report = ATSReport(
        document="cover_letter",
        checks=[ATSCheck(id="contact-name", status="pass")],
        keywords=ATSKeywordCoverage(present=["Python"], missing=[]),
        passed=1,
        failed=0,
    )
    with (
        patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])),
        patch(
            "applire.services.cover_letter_pdf.render_pdf",
            new=AsyncMock(return_value=b"%PDF"),
        ),
        patch("applire.services.ats_audit.audit_cover_letter", return_value=report),
    ):
        out = await mcp.call_tool(
            "render_document",
            {
                "document_kind": "cover-letter",
                "content": dict(AGENT_LETTER_CONTENT),
                "job_id": str(seeded["job_id"]),
            },
        )
    blocks = out[0] if isinstance(out, tuple) else out
    result = _json.loads(blocks[0].text)
    assert result["document_kind"] == "cover_letter"
    assert result["schema_version"] == "cover-letter/1"
    assert result["status"] == "ready"


@pytest.mark.asyncio
async def test_an_unknown_kind_is_still_refused_and_the_error_names_the_alias():
    """The alias widens exactly one spelling — `resume` is still invalid input."""
    from applire.mcp.server import render_document

    with pytest.raises(McpError) as exc_info:
        await render_document(
            document_kind="cover letter", content={"x": 1}, job_id=str(uuid.uuid4())
        )
    assert exc_info.value.error.code == -32602
    assert "'cover-letter' is accepted as an alias" in exc_info.value.error.message


@pytest.mark.asyncio
async def test_d_ag1_an_agent_authored_document_has_a_silent_terminal_review_row(seeded):
    """RULING D-AG1: a document the user's own agent authored (``origin == "agent"``,
    this door) never had Applire's final review as a step, so its terminal-review
    "not run" row is class S; truthfulness and the other ATS rows render as usual.
    The signal is the persisted ``origin`` column, carried on the report as
    ``delivery.authored_by_agent`` — never ``loop_clean is None`` alone."""
    from applire.mcp.server import render_document
    from applire.models.cv import GeneratedCV
    from sqlalchemy import select

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4:
        await render_document(
            document_kind="cv", content=dict(AGENT_CV_CONTENT),
            job_id=str(seeded["job_id"]), target_pages=2,
        )
    row = (await seeded["db"].execute(select(GeneratedCV))).scalar_one()
    report = row.ats_report
    assert report["delivery"]["authored_by_agent"] is True
    assert report["delivery"]["loop_clean"] is None
    terminal = [c for c in report["checks"] if c["id"] == "terminal-review"]
    assert terminal and terminal[0]["status"] == "not_applicable"
    assert (terminal[0]["delivery_class"], terminal[0]["resolver"]) == ("S", None)
    # every other row keeps its usual stamp (the agent flag touches only this row)
    assert all(c.get("delivery_class") for c in report["checks"])
    assert row.truthfulness_report is not None

"""
Iteration 8 — MCP Server: tool tests (unit)

Each tool handler is a plain async function and can be called directly without
going through the MCP protocol.  Services and the DB session are mocked.

Run:
    pytest tests/unit/test_mcp_tools.py -v
"""
import uuid
from unittest.mock import AsyncMock, MagicMock, patch, sentinel

import pytest
from mcp.shared.exceptions import McpError
from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse: the MCP door signs its document links (ADR-091 cl. 18)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_db():
    """Return a context-manager mock for applire.mcp.deps.get_db."""
    mock_session = AsyncMock()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=mock_session)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm, mock_session


def _with_single_user(session, user_id=None):
    """Shape `db.execute` the way SQLAlchemy really behaves: the AWAIT returns a
    Result whose `scalar_one_or_none()` is SYNCHRONOUS. A bare `AsyncMock()`
    session makes it a coroutine, which reads as "there is a user" to `is None`
    and then explodes on `.id`.

    Needed since #367: `import_cv` resolves the importing user so the
    `UploadRecord` it writes is owned by somebody — an ownerless row is
    invisible to the user-scoped uploads list and to `resolve_held_merge`.
    """
    user = MagicMock()
    user.id = user_id or uuid.uuid4()
    result = MagicMock()
    result.scalar_one_or_none.return_value = user
    session.execute = AsyncMock(return_value=result)
    return user


def _mock_result(**kwargs) -> MagicMock:
    """Build a Pydantic-like result mock whose model_dump(mode='json') returns kwargs."""
    m = MagicMock()
    m.model_dump.return_value = kwargs
    return m


# ---------------------------------------------------------------------------
# analyze_jd
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_analyze_jd_happy_path():
    from applire.mcp.server import analyze_jd

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()), role_title="Backend Engineer")

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.job_svc.analyze_jd", AsyncMock(return_value=mock_result)),
    ):
        result = await analyze_jd(text="Senior Backend Engineer at Acme GmbH")

    assert result["role_title"] == "Backend Engineer"


@pytest.mark.asyncio
async def test_analyze_jd_empty_text_raises():
    from applire.mcp.server import analyze_jd

    with pytest.raises(McpError) as exc_info:
        await analyze_jd(text="   ")

    assert exc_info.value.error.code == -32602


@pytest.mark.asyncio
async def test_analyze_jd_carries_duplicate_of_hint():
    """MCP mirror of the Branch F enrichment (E039/US220) — the agent channel
    must see the same repost hint as the UI. The service computes it before it
    links the posting (ruling 4a-1); the door returns it as-is and never looks
    it up again (a post-hoc lookup self-matches the new link)."""
    from datetime import datetime, timezone

    from applire.mcp.server import analyze_jd
    from applire.schemas.application import DuplicateOfHint
    from applire.schemas.job import JobAnalysisResponse

    cm, _ = _mock_db()
    job_id = uuid.uuid4()
    analysis = JobAnalysisResponse(
        id=job_id,
        role_title="Backend Engineer",
        required_skills=[],
        nice_to_have_skills=[],
        keywords=[],
        seniority_level="Senior",
        company_culture_signals=[],
        language_requirement="German",
        raw_text_hash="abc",
    )
    analysis_hint = DuplicateOfHint(
        application_id=uuid.uuid4(),
        job_analysis_id=job_id,
        company_name="Acme GmbH",
        role_title="Backend Engineer",
        analyzed_at=datetime(2026, 7, 1, tzinfo=timezone.utc),
        matched_on="job",
    )
    analysis.duplicate_of = analysis_hint

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.job_svc.analyze_jd", AsyncMock(return_value=analysis)),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch(
            "applire.mcp.server.app_svc.find_duplicate_application",
            AsyncMock(side_effect=AssertionError("the door must not look the hint up again")),
        ) as post_hoc,
    ):
        result = await analyze_jd(text="Senior Backend Engineer at Acme GmbH")

    assert post_hoc.await_count == 0
    assert result["duplicate_of"]["matched_on"] == "job"
    assert result["duplicate_of"]["company_name"] == "Acme GmbH"


@pytest.mark.asyncio
async def test_analyze_jd_passes_the_acting_user_and_the_overrides():
    """ADR-092 cl. 5(b)/10 (RD-2): the service gets the caller's id — it creates
    their application link — and the agent's overrides."""
    from applire.auth.harness import STUB_USER_ID
    from applire.mcp.server import analyze_jd
    from applire.schemas.job import JobAnalysisResponse

    cm, _ = _mock_db()
    analysis = JobAnalysisResponse(
        id=uuid.uuid4(),
        role_title="Backend Engineer",
        required_skills=[],
        nice_to_have_skills=[],
        keywords=[],
        seniority_level="Senior",
        company_culture_signals=[],
        language_requirement="German",
        raw_text_hash="abc",
    )

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.job_svc.analyze_jd", AsyncMock(return_value=analysis)) as svc,
    ):
        result = await analyze_jd(
            text="Senior Backend Engineer at Acme GmbH", role_title="Lead", company_name="Acme"
        )

    assert result["role_title"] == "Backend Engineer"
    assert result["duplicate_of"] is None
    kw = svc.await_args.kwargs
    assert kw["user_id"] == STUB_USER_ID
    assert (kw["role_title_override"], kw["company_name_override"]) == ("Lead", "Acme")


# ---------------------------------------------------------------------------
# get_profile
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_profile_happy_path():
    from applire.mcp.server import get_profile

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()), completeness=80)

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.profile_svc.get_profile", AsyncMock(return_value=mock_result)),
    ):
        result = await get_profile()

    assert result["completeness"] == 80


@pytest.mark.asyncio
async def test_get_profile_no_profile_raises():
    from applire.mcp.server import get_profile

    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.profile_svc.get_profile", AsyncMock(return_value=None)),
    ):
        with pytest.raises(McpError) as exc_info:
            await get_profile()

    assert exc_info.value.error.code == -32001


# ---------------------------------------------------------------------------
# update_profile
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_profile_happy_path():
    from applire.mcp.server import update_profile

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()), completeness=90)

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.profile_svc.patch_profile_section",
            AsyncMock(return_value=mock_result),
        ),
    ):
        result = await update_profile(section="skills", data=["Python", "FastAPI"])

    assert result["completeness"] == 90


@pytest.mark.asyncio
async def test_update_profile_passes_a_provider_so_the_agent_door_enriches_too():
    """#337 / ADR-058 clause 2 — door parity on the skills edit.

    `patch_profile_section` enriches skills only ``if provider is not None``.
    The REST route passes one (`routers/profile.py`); this tool did not, so the
    SAME edit produced a different vault state depending on the channel — an
    accident of the entry path, which ADR-058 forbids. The assertion is on the
    *argument*, not on enrichment output, because the argument is the seam.
    """
    from applire.mcp.server import update_profile

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()), completeness=90)
    patch_svc = AsyncMock(return_value=mock_result)

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.profile_svc.patch_profile_section", patch_svc),
        patch("applire.mcp.server.get_provider", return_value=sentinel.provider),
    ):
        await update_profile(section="skills", data=["Python", "FastAPI"])

    assert patch_svc.await_args.kwargs.get("provider") is sentinel.provider, (
        "MCP update_profile must supply a provider like its sibling tools — "
        "without it the agent door silently skips skill enrichment (#337)"
    )


@pytest.mark.asyncio
async def test_update_profile_invalid_section_raises():
    from applire.mcp.server import update_profile

    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.profile_svc.patch_profile_section",
            AsyncMock(side_effect=ValueError("Invalid section 'bad_section'")),
        ),
    ):
        with pytest.raises(McpError) as exc_info:
            await update_profile(section="bad_section", data={})

    assert exc_info.value.error.code == -32602


@pytest.mark.asyncio
async def test_update_profile_no_profile_raises():
    from applire.mcp.server import update_profile

    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.profile_svc.patch_profile_section",
            AsyncMock(side_effect=LookupError("No profile found")),
        ),
    ):
        with pytest.raises(McpError) as exc_info:
            await update_profile(section="skills", data=[])

    assert exc_info.value.error.code == -32001


@pytest.mark.asyncio
async def test_update_profile_list_section_survives_protocol_layer():
    """#167: calling the Python function directly bypasses FastMCP's argument
    validation entirely (that's why the tests above pass even though the tool
    used to advertise ``data: dict``). Route through ``mcp.call_tool`` — the same
    layer a real agent hits over stdio — so a list-valued section (skills,
    education, ...) is actually exercised against the tool's JSON schema."""
    from applire.mcp.server import mcp

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()), completeness=90)

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.profile_svc.patch_profile_section",
            AsyncMock(return_value=mock_result),
        ),
    ):
        output = await mcp.call_tool(
            "update_profile", {"section": "skills", "data": ["Python", "FastAPI"]}
        )

    assert output is not None


@pytest.mark.asyncio
async def test_update_profile_tool_schema_accepts_list_for_data():
    """The advertised inputSchema for ``data`` must allow both an object (dict
    sections like personal_info) and an array (list sections like skills)."""
    from applire.mcp.server import mcp

    tools = await mcp.list_tools()
    update_profile_tool = next(t for t in tools if t.name == "update_profile")
    data_schema = update_profile_tool.inputSchema["properties"]["data"]

    accepted_types = set()
    if "type" in data_schema:
        accepted_types.add(data_schema["type"])
    for variant in data_schema.get("anyOf", []):
        if "type" in variant:
            accepted_types.add(variant["type"])

    assert "array" in accepted_types, f"data schema does not accept arrays: {data_schema}"
    assert "object" in accepted_types, f"data schema does not accept objects: {data_schema}"


def test_update_profile_description_derives_from_valid_sections():
    """The tool description must never drift from the service's real
    ``_VALID_SECTIONS`` set — the old hardcoded list advertised nonexistent
    sections (``work_history``, ``contact``) and omitted real ones."""
    from applire.mcp.server import mcp
    from applire.services import profile as profile_svc

    tool = mcp._tool_manager.get_tool("update_profile")
    for section in profile_svc._VALID_SECTIONS:
        assert section in tool.description, f"{section!r} missing from update_profile description"
    for bogus in ("work_history", "contact"):
        assert bogus not in tool.description, (
            f"update_profile description advertises nonexistent section {bogus!r}"
        )


# ---------------------------------------------------------------------------
# analyze_gaps
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_analyze_gaps_happy_path():
    from applire.mcp.server import analyze_gaps

    job_id = str(uuid.uuid4())
    cm, _ = _mock_db()
    mock_result = _mock_result(match_score=72, critical_gaps=["Kubernetes"])

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.gap_svc.analyze_or_refresh_gaps", AsyncMock(return_value=mock_result)),
    ):
        result = await analyze_gaps(job_id=job_id)

    assert result["match_score"] == 72


@pytest.mark.asyncio
async def test_analyze_gaps_surfaces_keyword_liabilities_data_no_new_tool():
    """#260 agent-door parity: the liability signal reaches the agent as DATA
    on the EXISTING analyze_gaps tool response — no new MCP tool, no
    description/schema growth (ADR-056 §4 char-budget discipline). Uses a
    REAL GapAnalysisResponse (not a MagicMock passthrough) so the schema's
    own derivation actually runs end to end."""
    import datetime as _dt
    from applire.mcp.server import analyze_gaps
    from applire.schemas.gap import GapAnalysisResponse

    job_id = str(uuid.uuid4())
    cm, _ = _mock_db()
    real_result = GapAnalysisResponse.model_validate({
        "id": uuid.uuid4(),
        "job_analysis_id": uuid.uuid4(),
        "profile_id": uuid.uuid4(),
        "match_score": 0.8,
        "critical_gaps": [],
        "minor_gaps": [],
        "strengths": [],
        "keyword_gaps": [],
        "created_at": _dt.datetime(2026, 7, 25, tzinfo=_dt.timezone.utc),
        "keyword_ledger": [
            {
                "concept": "RAG", "surface_forms": ["RAG"], "sources": ["required"],
                "fit_weight": 1.0, "status": "direct", "evidence": "listed under Skills",
                "claimable": True, "narrative_backed": False,
            },
        ],
    })

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.gap_svc.analyze_or_refresh_gaps", AsyncMock(return_value=real_result)),
    ):
        result = await analyze_gaps(job_id=job_id)

    assert [e["concept"] for e in result["keyword_liabilities"]] == ["RAG"]


@pytest.mark.asyncio
async def test_analyze_gaps_invalid_uuid_raises():
    from applire.mcp.server import analyze_gaps

    with pytest.raises(McpError) as exc_info:
        await analyze_gaps(job_id="not-a-uuid")

    assert exc_info.value.error.code == -32602


@pytest.mark.asyncio
async def test_analyze_gaps_job_not_found_raises():
    from applire.mcp.server import analyze_gaps

    job_id = str(uuid.uuid4())
    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch(
            "applire.mcp.server.gap_svc.analyze_gaps",
            AsyncMock(side_effect=LookupError("Job analysis not found")),
        ),
    ):
        with pytest.raises(McpError) as exc_info:
            await analyze_gaps(job_id=job_id)

    assert exc_info.value.error.code == -32001


# ---------------------------------------------------------------------------
# run_interview
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_interview_happy_path():
    from applire.mcp.server import run_interview

    job_id = str(uuid.uuid4())
    session_id = uuid.uuid4()
    cm, _ = _mock_db()
    mock_result = _mock_result(
        session_id=str(session_id),
        question="Describe your experience with Kubernetes.",
        gaps_total=3,
        gaps_remaining=3,
    )

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch(
            "applire.mcp.server.session_svc.create_session",
            AsyncMock(return_value=mock_result),
        ),
    ):
        result = await run_interview(job_id=job_id)

    assert "session_id" in result
    assert "question" in result


@pytest.mark.asyncio
async def test_run_interview_invalid_uuid_raises():
    from applire.mcp.server import run_interview

    with pytest.raises(McpError) as exc_info:
        await run_interview(job_id="bad-uuid")

    assert exc_info.value.error.code == -32602


# ---------------------------------------------------------------------------
# send_message
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_message_returns_next_question():
    from applire.mcp.server import send_message

    session_id = str(uuid.uuid4())
    cm, _ = _mock_db()
    mock_result = _mock_result(complete=False, question="What was your team size?", gaps_remaining=2)

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch(
            "applire.mcp.server.session_svc.send_message",
            AsyncMock(return_value=mock_result),
        ),
    ):
        result = await send_message(session_id=session_id, message="I used Kubernetes for 2 years.")

    assert result["complete"] is False


@pytest.mark.asyncio
async def test_send_message_returns_complete():
    from applire.mcp.server import send_message

    session_id = str(uuid.uuid4())
    cm, _ = _mock_db()
    mock_result = _mock_result(complete=True, question=None, gaps_remaining=None)

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch(
            "applire.mcp.server.session_svc.send_message",
            AsyncMock(return_value=mock_result),
        ),
    ):
        result = await send_message(session_id=session_id, message="done")

    assert result["complete"] is True


@pytest.mark.asyncio
async def test_send_message_empty_message_raises():
    from applire.mcp.server import send_message

    with pytest.raises(McpError) as exc_info:
        await send_message(session_id=str(uuid.uuid4()), message="  ")

    assert exc_info.value.error.code == -32602


@pytest.mark.asyncio
async def test_send_message_already_complete_raises():
    from applire.mcp.server import send_message

    session_id = str(uuid.uuid4())
    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch(
            "applire.mcp.server.session_svc.send_message",
            AsyncMock(side_effect=ValueError("Session is already complete")),
        ),
    ):
        with pytest.raises(McpError) as exc_info:
            await send_message(session_id=session_id, message="hello")

    assert exc_info.value.error.code == -32602


@pytest.mark.asyncio
async def test_send_message_truncated_raises_internal_with_resend_hint():
    """#179: LLMTruncatedError must map to a retryable internal error — not a
    generic 500 — with a message that tells the agent the turn was rolled
    back and it should resend the same message (mirrors
    test_send_message_already_complete_raises for the ValueError channel)."""
    from applire.exceptions import LLMTruncatedError
    from applire.mcp.server import send_message

    session_id = str(uuid.uuid4())
    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch(
            "applire.mcp.server.session_svc.send_message",
            AsyncMock(side_effect=LLMTruncatedError("model=m finish=length")),
        ),
    ):
        with pytest.raises(McpError) as exc_info:
            await send_message(session_id=session_id, message="hello")

    assert exc_info.value.error.code == -32603
    assert "resend" in exc_info.value.error.message.lower()
    assert "rolled back" in exc_info.value.error.message.lower()


# ---------------------------------------------------------------------------
# generate_cv
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_cv_happy_path():
    from applire.mcp.server import generate_cv

    job_id = str(uuid.uuid4())
    cv_id = uuid.uuid4()
    cm, _ = _mock_db()
    mock_result = _mock_result(
        cv_id=str(cv_id),
        html_url=f"http://localhost:8001/api/cv/{cv_id}/html",
        pdf_url=f"http://localhost:8001/api/cv/{cv_id}/pdf",
    )

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.cv_svc.generate_cv", AsyncMock(return_value=mock_result)),
    ):
        result = await generate_cv(job_id=job_id)

    assert "cv_id" in result
    assert "html_url" in result
    assert "pdf_url" in result


@pytest.mark.asyncio
async def test_generate_cv_invalid_uuid_raises():
    from applire.mcp.server import generate_cv

    with pytest.raises(McpError) as exc_info:
        await generate_cv(job_id="not-a-uuid")

    assert exc_info.value.error.code == -32602


# ---------------------------------------------------------------------------
# _current_user_id
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_current_user_id_is_the_acting_user_of_the_call():
    """ADR-092 cl. 10: the id is the call's re-checked identity, never "the first
    user row" (the old ``select(User).limit(1)``)."""
    from applire.auth.harness import stub_user
    from applire.mcp import identity
    from applire.mcp.server import _current_user_id

    user = stub_user()
    token = identity.set_call_user(user)
    try:
        assert await _current_user_id() == user.id
    finally:
        identity.reset_call_user(token)


@pytest.mark.asyncio
async def test_current_user_id_outside_a_call_is_refused():
    from applire.mcp.server import _current_user_id

    with pytest.raises(McpError) as exc:
        await _current_user_id()
    assert exc.value.error.code == -32003


# ---------------------------------------------------------------------------
# get_cv_status
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_cv_status_happy_path():
    from applire.mcp.server import get_cv_status

    cm, _ = _mock_db()
    cid = str(uuid.uuid4())
    mock_result = _mock_result(cv_id=cid, status="ready", pdf_url="http://x/api/cv/%s/pdf" % cid)

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.cv_svc.get_cv_status", AsyncMock(return_value=mock_result)),
        # ADR-112 (#894): the certificate list has its own tests on a real database.
        patch(
            "applire.mcp.server.certificate_panel.certificates_of",
            AsyncMock(return_value=_mock_result(cv_id=cid, shown=0, total=0)),
        ),
    ):
        result = await get_cv_status(cv_id=cid)
    assert result["status"] == "ready"
    assert result["certificates"]["total"] == 0


@pytest.mark.asyncio
async def test_get_cv_status_bad_uuid_raises():
    from applire.mcp.server import get_cv_status
    with pytest.raises(McpError) as exc:
        await get_cv_status(cv_id="not-a-uuid")
    assert exc.value.error.code == -32602


# ---------------------------------------------------------------------------
# get_cv_ats_report
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_cv_ats_report_returns_report():
    from applire.mcp.server import get_cv_ats_report

    cm, _ = _mock_db()
    cid = str(uuid.uuid4())
    mock_result = _mock_result(
        document_id=cid,
        status="ready",
        report={"document": "cv", "checks": [], "keywords": {"present": [], "missing": []}},
    )

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.cv_svc.get_cv_ats_report", AsyncMock(return_value=mock_result)),
    ):
        result = await get_cv_ats_report(cv_id=cid)

    assert result["status"] == "ready"
    assert result["report"]["document"] == "cv"


@pytest.mark.asyncio
async def test_get_cv_ats_report_unknown_id_raises():
    from applire.mcp.server import get_cv_ats_report

    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.cv_svc.get_cv_ats_report",
            AsyncMock(side_effect=LookupError("CV not found")),
        ),
    ):
        with pytest.raises(McpError) as exc:
            await get_cv_ats_report(cv_id=str(uuid.uuid4()))

    assert exc.value.error.code == -32001


@pytest.mark.asyncio
async def test_get_cv_ats_report_bad_uuid_raises():
    from applire.mcp.server import get_cv_ats_report

    with pytest.raises(McpError) as exc:
        await get_cv_ats_report(cv_id="not-a-uuid")
    assert exc.value.error.code == -32602


# ---------------------------------------------------------------------------
# generate_cover_letter / get_cover_letter_status / get_cover_letter_ats_report (#170)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_cover_letter_happy_path():
    from applire.mcp.server import generate_cover_letter

    job_id = str(uuid.uuid4())
    cl_id = uuid.uuid4()
    cm, _ = _mock_db()
    mock_result = _mock_result(
        cover_letter_id=str(cl_id),
        status="pending",
        html_url=f"http://localhost:8001/api/cover-letter/{cl_id}/html",
        pdf_url=f"http://localhost:8001/api/cover-letter/{cl_id}/pdf",
    )

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch(
            "applire.mcp.server.cover_letter_svc.generate_cover_letter",
            AsyncMock(return_value=mock_result),
        ),
    ):
        result = await generate_cover_letter(job_id=job_id)

    assert "cover_letter_id" in result
    assert "html_url" in result
    assert "pdf_url" in result


@pytest.mark.asyncio
async def test_generate_cover_letter_passes_the_six_form_inputs_through_call_tool():
    """788:L1 (Hazelnut build 3): the agent door takes the web form's six optional
    inputs and hands them to the SAME request model, through the protocol layer an
    agent really hits (``mcp.call_tool`` — the tool's advertised input schema)."""
    from applire.mcp.server import mcp

    job_id = str(uuid.uuid4())
    cm, _ = _mock_db()
    svc = AsyncMock(return_value=_mock_result(
        cover_letter_id=str(uuid.uuid4()), status="pending", html_url="h", pdf_url="p",
    ))
    args = {
        "job_id": job_id,
        "recipient_name": "Frau Dr. Weber",
        "recipient_company": "Musterwerk GmbH",
        "salary": "75.000 € p. a.",
        "availability": "3 Monate zum Quartalsende",
        "motivation": "Ich möchte vom Schichtbetrieb in die Werksleitung wechseln.",
        "tone": "professional",
    }
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.cover_letter_svc.generate_cover_letter", svc),
    ):
        await mcp.call_tool("generate_cover_letter", args)

    request = svc.await_args.args[0]
    assert str(request.job_id) == job_id
    for key, value in args.items():
        if key != "job_id":
            assert getattr(request, key) == value, key


@pytest.mark.asyncio
async def test_generate_cover_letter_never_invents_an_absent_input():
    """Only job_id given: every optional input reaches the service as None (tone
    keeps the web form's default) — the door supplies no value of its own."""
    from applire.mcp.server import mcp

    cm, _ = _mock_db()
    svc = AsyncMock(return_value=_mock_result(
        cover_letter_id=str(uuid.uuid4()), status="pending", html_url="h", pdf_url="p",
    ))
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.cover_letter_svc.generate_cover_letter", svc),
    ):
        await mcp.call_tool("generate_cover_letter", {"job_id": str(uuid.uuid4())})

    request = svc.await_args.args[0]
    for key in ("recipient_name", "recipient_company", "salary", "availability", "motivation"):
        assert getattr(request, key) is None, key
    assert request.tone == "formal"


@pytest.mark.asyncio
async def test_generate_cover_letter_schema_advertises_six_optional_inputs():
    from applire.mcp.server import mcp

    tool = next(t for t in await mcp.list_tools() if t.name == "generate_cover_letter")
    props = tool.inputSchema["properties"]
    assert {"recipient_name", "recipient_company", "salary", "availability",
            "motivation", "tone"} <= set(props)
    assert tool.inputSchema.get("required") == ["job_id"]


@pytest.mark.asyncio
async def test_generate_cover_letter_rejects_an_unknown_tone():
    from applire.mcp.server import mcp

    with pytest.raises(Exception):
        await mcp.call_tool(
            "generate_cover_letter", {"job_id": str(uuid.uuid4()), "tone": "flirty"}
        )


@pytest.mark.asyncio
async def test_generate_cover_letter_invalid_uuid_raises():
    from applire.mcp.server import generate_cover_letter

    with pytest.raises(McpError) as exc_info:
        await generate_cover_letter(job_id="not-a-uuid")

    assert exc_info.value.error.code == -32602


@pytest.mark.asyncio
async def test_generate_cover_letter_no_flow_session_raises():
    """service raises LookupError when no FlowSession exists for the job (#170)."""
    from applire.mcp.server import generate_cover_letter

    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch(
            "applire.mcp.server.cover_letter_svc.generate_cover_letter",
            AsyncMock(side_effect=LookupError("No flow session found for job")),
        ),
    ):
        with pytest.raises(McpError) as exc_info:
            await generate_cover_letter(job_id=str(uuid.uuid4()))

    assert exc_info.value.error.code == -32001


@pytest.mark.asyncio
async def test_get_cover_letter_status_happy_path():
    from applire.mcp.server import get_cover_letter_status

    cm, _ = _mock_db()
    cl_id = str(uuid.uuid4())
    mock_result = _mock_result(
        cover_letter_id=cl_id, status="ready",
        pdf_url=f"http://x/api/cover-letter/{cl_id}/pdf",
    )

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.cover_letter_svc.get_cover_letter_status",
            AsyncMock(return_value=mock_result),
        ),
    ):
        result = await get_cover_letter_status(cover_letter_id=cl_id)

    assert result["status"] == "ready"


@pytest.mark.asyncio
async def test_get_cover_letter_status_not_found_raises():
    from applire.mcp.server import get_cover_letter_status

    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.cover_letter_svc.get_cover_letter_status",
            AsyncMock(side_effect=LookupError("Cover letter not found")),
        ),
    ):
        with pytest.raises(McpError) as exc:
            await get_cover_letter_status(cover_letter_id=str(uuid.uuid4()))

    assert exc.value.error.code == -32001


@pytest.mark.asyncio
async def test_get_cover_letter_status_bad_uuid_raises():
    from applire.mcp.server import get_cover_letter_status

    with pytest.raises(McpError) as exc:
        await get_cover_letter_status(cover_letter_id="not-a-uuid")
    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_get_cover_letter_ats_report_returns_report():
    from applire.mcp.server import get_cover_letter_ats_report

    cm, _ = _mock_db()
    cl_id = str(uuid.uuid4())
    mock_result = _mock_result(
        document_id=cl_id,
        status="ready",
        report={"document": "cover_letter", "checks": [], "keywords": {"present": [], "missing": []}},
    )

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.cover_letter_svc.get_cover_letter_ats_report",
            AsyncMock(return_value=mock_result),
        ),
    ):
        result = await get_cover_letter_ats_report(cover_letter_id=cl_id)

    assert result["status"] == "ready"
    assert result["report"]["document"] == "cover_letter"


@pytest.mark.asyncio
async def test_get_cover_letter_ats_report_unknown_id_raises():
    from applire.mcp.server import get_cover_letter_ats_report

    cm, _ = _mock_db()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch(
            "applire.mcp.server.cover_letter_svc.get_cover_letter_ats_report",
            AsyncMock(side_effect=LookupError("Cover letter not found")),
        ),
    ):
        with pytest.raises(McpError) as exc:
            await get_cover_letter_ats_report(cover_letter_id=str(uuid.uuid4()))

    assert exc.value.error.code == -32001


@pytest.mark.asyncio
async def test_get_cover_letter_ats_report_bad_uuid_raises():
    from applire.mcp.server import get_cover_letter_ats_report

    with pytest.raises(McpError) as exc:
        await get_cover_letter_ats_report(cover_letter_id="not-a-uuid")
    assert exc.value.error.code == -32602


# ---------------------------------------------------------------------------
# start_flow / advance_flow / get_flow_state
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_start_flow_happy_path():
    from applire.mcp.server import start_flow

    cm, session = _mock_db()
    uid = uuid.uuid4()
    user_row = MagicMock(); user_row.id = uid
    ures = MagicMock(); ures.scalar_one_or_none.return_value = user_row
    session.execute = AsyncMock(return_value=ures)
    mock_result = _mock_result(flow_id=str(uuid.uuid4()), user_type="returning")

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.flow_svc.create_flow", AsyncMock(return_value=mock_result)),
    ):
        result = await start_flow(job_id=str(uuid.uuid4()))
    assert "flow_id" in result


@pytest.mark.asyncio
async def test_advance_flow_invalid_transition_maps_to_invalid_input():
    from applire.mcp.server import advance_flow
    from applire.services.flow.orchestrator import InvalidTransitionError

    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.flow_svc.advance_flow",
              AsyncMock(side_effect=InvalidTransitionError("jd_analysis", "complete", ["cv_import"]))),
    ):
        with pytest.raises(McpError) as exc:
            await advance_flow(flow_id=str(uuid.uuid4()), step="complete")
    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_get_flow_state_not_found():
    from applire.mcp.server import get_flow_state

    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.flow_svc.get_flow_state",
              AsyncMock(side_effect=LookupError("Flow x not found"))),
    ):
        with pytest.raises(McpError) as exc:
            await get_flow_state(flow_id=str(uuid.uuid4()))
    assert exc.value.error.code == -32001


@pytest.mark.asyncio
async def test_start_flow_without_job_id():
    from applire.mcp.server import start_flow

    cm, session = _mock_db()
    user_row = MagicMock(); user_row.id = uuid.uuid4()
    ures = MagicMock(); ures.scalar_one_or_none.return_value = user_row
    session.execute = AsyncMock(return_value=ures)
    mock_result = _mock_result(flow_id=str(uuid.uuid4()), user_type="new")

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.flow_svc.create_flow", AsyncMock(return_value=mock_result)) as create,
    ):
        result = await start_flow()
    assert "flow_id" in result
    # job_id omitted -> CreateFlowRequest.job_id is None
    assert create.call_args.args[0].job_id is None


@pytest.mark.asyncio
async def test_advance_flow_artifact_required_maps_to_invalid_input():
    from applire.mcp.server import advance_flow
    from applire.services.flow.orchestrator import ArtifactRequiredError

    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.flow_svc.advance_flow",
              AsyncMock(side_effect=ArtifactRequiredError("gap_analysis", "gap_analysis_id"))),
    ):
        with pytest.raises(McpError) as exc:
            await advance_flow(flow_id=str(uuid.uuid4()), step="gap_analysis")
    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_advance_flow_artifact_not_found_maps_to_invalid_input():
    """#676 line 1 (was #581): a wrong-referent artifact_id must map to the same
    invalid_input error as ArtifactRequiredError, not a bare 500 from an
    uncaught IntegrityError."""
    from applire.mcp.server import advance_flow
    from applire.services.flow.orchestrator import ArtifactNotFoundError

    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.flow_svc.advance_flow",
              AsyncMock(side_effect=ArtifactNotFoundError("gap_analysis", uuid.uuid4()))),
    ):
        with pytest.raises(McpError) as exc:
            await advance_flow(
                flow_id=str(uuid.uuid4()), step="gap_analysis", artifact_id=str(uuid.uuid4())
            )
    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_advance_flow_not_found_maps_to_not_found():
    from applire.mcp.server import advance_flow

    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.flow_svc.advance_flow",
              AsyncMock(side_effect=LookupError("Flow x not found"))),
    ):
        with pytest.raises(McpError) as exc:
            await advance_flow(flow_id=str(uuid.uuid4()), step="complete")
    assert exc.value.error.code == -32001


# ---------------------------------------------------------------------------
# create_application
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_application_happy_path():
    from applire.mcp.server import create_application

    cm, session = _mock_db()
    uid = uuid.uuid4()
    user_row = MagicMock(); user_row.id = uid
    ures = MagicMock(); ures.scalar_one_or_none.return_value = user_row
    session.execute = AsyncMock(return_value=ures)
    mock_result = _mock_result(id=str(uuid.uuid4()), company_name="Acme GmbH")

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.app_svc.create_application", AsyncMock(return_value=mock_result)),
    ):
        result = await create_application(job_id=str(uuid.uuid4()), start_workflow=True)
    assert result["company_name"] == "Acme GmbH"


@pytest.mark.asyncio
async def test_create_application_duplicate_reuses_existing():
    """Idempotent contract at the MCP seam: re-creating for the same (user, job)
    returns the reused application rather than surfacing a conflict. This is the
    agent session-recovery path — a duplicate create must not error.
    """
    from applire.mcp.server import create_application

    cm, session = _mock_db()
    uid = uuid.uuid4()
    user_row = MagicMock(); user_row.id = uid
    ures = MagicMock(); ures.scalar_one_or_none.return_value = user_row
    session.execute = AsyncMock(return_value=ures)

    existing_id = str(uuid.uuid4())
    # The service is idempotent: the second create returns the existing record.
    reused = _mock_result(id=existing_id, company_name="Acme GmbH")

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.app_svc.create_application", AsyncMock(return_value=reused)),
    ):
        result = await create_application(job_id=str(uuid.uuid4()))

    assert result["id"] == existing_id


# ---------------------------------------------------------------------------
# import_from_text (profile service wrapper)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_import_from_text_wrapper_rejects_empty():
    from applire.services.profile import import_from_text
    # storage= is required by the signature (#367) even though the empty-text
    # ValueError fires before it would ever be used.
    with pytest.raises(ValueError):
        await import_from_text("   ", db=MagicMock(), provider=MagicMock(), storage=MagicMock())


# ---------------------------------------------------------------------------
# import_cv tool
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_import_cv_base64_happy_path():
    import base64
    from applire.mcp.server import import_cv

    cm, session = _mock_db()
    _with_single_user(session)
    profile = MagicMock()
    profile.model_dump.return_value = {
        "id": str(uuid.uuid4()),
        "profile": {"work_experience": [{"id": "w1"}], "skills": ["python"]},
        "completeness": 0.8,
        "stats": {"positions": 1, "projects": 0, "certifications": 0, "data_points": 5},
        "merge_conflicts": [],
    }
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.profile_svc.import_from_pdf", AsyncMock(return_value=profile)),
    ):
        out = await import_cv(file_base64=base64.b64encode(b"%PDF-1.4 fake").decode())
    assert out["positions"] == 1
    assert out["completeness"] == 0.8
    assert out["skills_count"] == 1
    assert "profile" not in out  # black-box: never the raw profile


@pytest.mark.asyncio
async def test_import_cv_invalid_base64_raises():
    from applire.mcp.server import import_cv
    with pytest.raises(McpError) as exc:
        await import_cv(file_base64="!!!not base64!!!")
    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_import_cv_oversize_points_to_rest():
    import base64
    from applire.mcp.server import import_cv, MAX_CV_BYTES
    big = base64.b64encode(b"x" * (MAX_CV_BYTES + 1)).decode()
    with pytest.raises(McpError) as exc:
        await import_cv(file_base64=big)
    assert exc.value.error.code == -32602
    # Vault #674 line (c), agent half: the sync /upload door is cut by nginx at
    # 300 s while the ingest keeps writing — point at the async door instead.
    assert "/api/profile/import-jobs" in exc.value.error.message
    assert "profile/upload" not in exc.value.error.message


@pytest.mark.asyncio
async def test_import_cv_requires_input():
    from applire.mcp.server import import_cv
    with pytest.raises(McpError) as exc:
        await import_cv()
    assert exc.value.error.code == -32602


# ---------------------------------------------------------------------------
# ProfileMetadata Literal regression — cv_paste must be accepted
# ---------------------------------------------------------------------------


def test_profile_metadata_accepts_cv_paste():
    from applire.schemas.profile import ProfileMetadata
    # Must not raise — import_cv's text fallback relies on this created_via value.
    meta = ProfileMetadata(created_via="cv_paste")
    assert meta.created_via == "cv_paste"


# ---------------------------------------------------------------------------
# import_cv text-path happy path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_import_cv_text_happy_path():
    from applire.mcp.server import import_cv
    cm, session = _mock_db()
    _with_single_user(session)
    profile = MagicMock()
    profile.model_dump.return_value = {
        "id": str(uuid.uuid4()),
        "profile": {"skills": ["python", "fastapi"]},
        "completeness": 0.6,
        "stats": {"positions": 0, "projects": 0, "certifications": 0, "data_points": 3},
        "merge_conflicts": [],
    }
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.profile_svc.import_from_text", AsyncMock(return_value=profile)),
    ):
        out = await import_cv(text="Senior Python Engineer with 10 years experience")
    assert out["skills_count"] == 2
    assert "profile" not in out


# ---------------------------------------------------------------------------
# add_role_to_profile service
#
# `test_add_role_to_profile_persists_and_returns_response` lived here until
# #480 PR 6 and was REMOVED rather than adapted. It patched
# `role_add.MasterProfileData` and `role_add.apply_add_role` — the function
# under test — and then asserted that the mock's own `new_role_id` came back
# out, plus `record.profile_json == {}`, i.e. that the writer assigned
# `profile_json` directly. That assignment is exactly what ADR-063 removes, so
# the test pinned the defect, and its other assertions were about mocks rather
# than behaviour.
#
# Its real-behaviour successors run against a FILE-BACKED database and re-read
# over a separate connection, which is the only way to catch the failure mode
# that matters here (a missing `db.commit()` after the committer's flush):
# `tests/unit/test_commit_ops_pr6_door_writes.py` —
# `test_rest_add_role_door_write_survives_the_request`,
# `test_mcp_add_role_door_write_survives_the_request`, and
# `test_both_doors_produce_the_same_vault_state`.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# add_role MCP tool
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_add_role_tool_happy_path():
    from applire.mcp.server import add_role

    cm, _ = _mock_db()
    mock_result = _mock_result(profile_id="p1", new_role_id="w-new", closed_role_ids=[], completeness_score=0.9)
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.add_role_to_profile", AsyncMock(return_value=mock_result)),
    ):
        out = await add_role(title="QA Director", company="Acme GmbH", start_date="2026-05-01")
    assert out["new_role_id"] == "w-new"


@pytest.mark.asyncio
async def test_add_role_tool_bad_start_date_raises():
    from applire.mcp.server import add_role
    with pytest.raises(McpError) as exc:
        await add_role(title="X", company="Y", start_date="01.05.2026")
    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_add_role_tool_computes_close_end_date():
    from applire.mcp.server import add_role
    captured = {}

    async def fake_service(req, db, *, user_id=None):
        captured["req"] = req
        return _mock_result(profile_id="p1", new_role_id="w", closed_role_ids=["w0"], completeness_score=1.0)

    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.add_role_to_profile", fake_service),
    ):
        await add_role(title="X", company="Y", start_date="2026-05-01", close_role_ids=["w0"])
    assert captured["req"].close_roles[0].end_date == "2026-04-30"


@pytest.mark.asyncio
async def test_add_role_tool_no_profile_raises_not_found():
    from applire.mcp.server import add_role
    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.add_role_to_profile",
              AsyncMock(side_effect=LookupError("No master profile found"))),
    ):
        with pytest.raises(McpError) as exc:
            await add_role(title="X", company="Y", start_date="2026-05-01")
    assert exc.value.error.code == -32001  # not_found


@pytest.mark.asyncio
async def test_add_role_tool_validation_error_maps_to_invalid_input():
    from applire.mcp.server import add_role
    from applire.services.profile.role_add import AddRoleValidationError
    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.add_role_to_profile",
              AsyncMock(side_effect=AddRoleValidationError("unknown role_id: w9"))),
    ):
        with pytest.raises(McpError) as exc:
            await add_role(title="X", company="Y", start_date="2026-05-01", close_role_ids=["w9"])
    assert exc.value.error.code == -32602  # invalid_input


# ---------------------------------------------------------------------------
# analyze_jd — URL scraping (US056)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_analyze_jd_url_scrapes_then_analyzes():
    from applire.mcp.server import analyze_jd

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()), role_title="QA Manager")
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider"),
        patch("applire.mcp.server.scrape_job_url", AsyncMock(return_value="scraped JD body")),
        patch("applire.mcp.server.job_svc.analyze_jd", AsyncMock(return_value=mock_result)) as analyze,
    ):
        result = await analyze_jd(url="https://jobs.example.com/123")
    assert result["role_title"] == "QA Manager"
    assert analyze.call_args.kwargs["source_url"] == "https://jobs.example.com/123"


@pytest.mark.asyncio
async def test_analyze_jd_scrape_failure_maps_to_invalid_input():
    from applire.mcp.server import analyze_jd
    from applire.services.scraper import ScraperError

    with (
        patch("applire.mcp.server.scrape_job_url", AsyncMock(side_effect=ScraperError("https://jobs.example.com/x", "403 Forbidden"))),
        patch("applire.mcp.server.get_provider"),
    ):
        with pytest.raises(McpError) as exc:
            await analyze_jd(url="https://jobs.example.com/x")
    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_analyze_jd_requires_text_or_url():
    from applire.mcp.server import analyze_jd
    with pytest.raises(McpError) as exc:
        await analyze_jd()
    assert exc.value.error.code == -32602


# ---------------------------------------------------------------------------
# Tool registration smoke test
# ---------------------------------------------------------------------------


def test_all_agent_tools_registered():
    from applire.mcp import server as srv
    expected = {
        "analyze_jd", "analyze_gaps", "get_profile", "update_profile",
        "run_interview", "send_message", "generate_cv", "get_cv_status",
        "get_cv_ats_report",
        "start_flow", "advance_flow", "get_flow_state",
        "import_cv", "add_role", "create_application",
        "list_applications", "get_application", "update_application",
    }
    for name in expected:
        assert hasattr(srv, name), f"tool {name} not defined"


# ---------------------------------------------------------------------------
# E039 / US218 — status pipeline at the MCP seam
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_applications_accepts_interviewing_filter():
    from applire.mcp.server import list_applications

    cm, session = _mock_db()
    user_row = MagicMock(); user_row.id = uuid.uuid4()
    ures = MagicMock(); ures.scalar_one_or_none.return_value = user_row
    session.execute = AsyncMock(return_value=ures)
    svc_result = MagicMock(); svc_result.items = []

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.app_svc.list_applications", AsyncMock(return_value=svc_result)) as svc,
    ):
        result = await list_applications(status_filter="interviewing")

    assert result == []
    from applire.models.application import UserStatus
    assert svc.call_args.kwargs["user_status"] == UserStatus.interviewing


@pytest.mark.asyncio
async def test_list_applications_invalid_filter_lists_all_enum_values():
    """The error message is derived from the enum, not a hard-coded list
    (the old literal was already stale — it lacked 'hired')."""
    from applire.mcp.server import list_applications

    with pytest.raises(McpError) as exc:
        await list_applications(status_filter="bogus")

    assert exc.value.error.code == -32602
    msg = exc.value.error.message
    for value in ("tracking", "applied", "interviewing", "offer", "rejected", "hired", "cancelled"):
        assert value in msg, f"{value!r} missing from error message: {msg}"


# ---------------------------------------------------------------------------
# E039 — update_application (MCP mirror of PATCH /api/applications/{id})
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_application_sets_status():
    from applire.mcp.server import update_application

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()), user_status="interviewing")

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch("applire.mcp.server.app_svc.patch_application", AsyncMock(return_value=mock_result)) as svc,
    ):
        result = await update_application(
            application_id=str(uuid.uuid4()), user_status="interviewing"
        )

    assert result["user_status"] == "interviewing"
    from applire.models.application import UserStatus
    req = svc.call_args.args[2]
    assert req.user_status == UserStatus.interviewing
    # Omitted fields must not be marked as provided (clear-semantics seam):
    assert req.model_fields_set == {"user_status"}


@pytest.mark.asyncio
async def test_update_application_dossier_fields_pass_through():
    from applire.mcp.server import update_application

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()))

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch("applire.mcp.server.app_svc.patch_application", AsyncMock(return_value=mock_result)) as svc,
    ):
        await update_application(
            application_id=str(uuid.uuid4()),
            notes="Recruiter called back",
            deadline="2026-08-01T00:00:00",
            source_url="https://jobs.example.com/123",
        )

    req = svc.call_args.args[2]
    assert req.notes == "Recruiter called back"
    assert req.source_url == "https://jobs.example.com/123"
    assert req.deadline.year == 2026 and req.deadline.month == 8
    assert req.model_fields_set == {"notes", "deadline", "source_url"}


@pytest.mark.asyncio
async def test_update_application_submitted_pins_pass_through():
    """E039/US219: the MCP tool forwards the submitted pins as UUIDs, marking
    only the provided pin as set (omitted ≠ explicit null)."""
    from applire.mcp.server import update_application

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()))
    cv_id = uuid.uuid4()

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch("applire.mcp.server.app_svc.patch_application", AsyncMock(return_value=mock_result)) as svc,
    ):
        await update_application(
            application_id=str(uuid.uuid4()),
            submitted_cv_id=str(cv_id),
        )

    req = svc.call_args.args[2]
    assert req.submitted_cv_id == cv_id
    assert req.model_fields_set == {"submitted_cv_id"}


@pytest.mark.asyncio
async def test_update_application_dismiss_stale_cv_passes_through():
    """E039/US221: an agent can dismiss the stale-CV nudge — the flag reaches
    PatchApplicationRequest as a provided field."""
    from applire.mcp.server import update_application

    cm, _ = _mock_db()
    mock_result = _mock_result(id=str(uuid.uuid4()), stale_cv=None)

    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch("applire.mcp.server.app_svc.patch_application", AsyncMock(return_value=mock_result)) as svc,
    ):
        result = await update_application(
            application_id=str(uuid.uuid4()),
            dismiss_stale_cv=True,
        )

    assert result["stale_cv"] is None
    req = svc.call_args.args[2]
    assert req.dismiss_stale_cv is True
    assert req.model_fields_set == {"dismiss_stale_cv"}


@pytest.mark.asyncio
async def test_update_application_invalid_status_lists_enum_values():
    from applire.mcp.server import update_application

    with pytest.raises(McpError) as exc:
        await update_application(
            application_id=str(uuid.uuid4()), user_status="ghosted"
        )

    assert exc.value.error.code == -32602
    assert "interviewing" in exc.value.error.message


@pytest.mark.asyncio
async def test_update_application_no_fields_is_invalid_input():
    from applire.mcp.server import update_application

    with pytest.raises(McpError) as exc:
        await update_application(application_id=str(uuid.uuid4()))

    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_update_application_bad_deadline_is_invalid_input():
    from applire.mcp.server import update_application

    with pytest.raises(McpError) as exc:
        await update_application(
            application_id=str(uuid.uuid4()), deadline="next Tuesday"
        )

    assert exc.value.error.code == -32602


@pytest.mark.asyncio
async def test_update_application_not_found():
    from applire.mcp.server import update_application

    cm, _ = _mock_db()
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=uuid.uuid4())),
        patch("applire.mcp.server.app_svc.patch_application",
              AsyncMock(side_effect=LookupError("Application x not found"))),
    ):
        with pytest.raises(McpError) as exc:
            await update_application(
                application_id=str(uuid.uuid4()), user_status="applied"
            )
    assert exc.value.error.code == -32001


# ---------------------------------------------------------------------------
# APPLIRE_BASE_URL startup warning (#168)
# ---------------------------------------------------------------------------


def test_warn_if_base_url_unset_logs_when_env_var_absent(monkeypatch, caplog):
    """Pydantic-settings can't tell 'default' from 'explicitly set to the
    default', so the check must read os.environ directly. Simulate the
    undocumented-deployment case: the var is absent, only the config default
    applies."""
    from applire.mcp.server import warn_if_base_url_unset

    monkeypatch.delenv("APPLIRE_BASE_URL", raising=False)
    with caplog.at_level("WARNING", logger="applire.mcp.server"):
        warn_if_base_url_unset()

    assert any("APPLIRE_BASE_URL" in r.message for r in caplog.records)


def test_warn_if_base_url_unset_silent_when_env_var_set(monkeypatch, caplog):
    """No warning once the deployer has explicitly set APPLIRE_BASE_URL —
    even if they happened to set it to the same value as the default."""
    from applire.mcp.server import warn_if_base_url_unset

    monkeypatch.setenv("APPLIRE_BASE_URL", "http://localhost:8001")
    with caplog.at_level("WARNING", logger="applire.mcp.server"):
        warn_if_base_url_unset()

    assert not any("APPLIRE_BASE_URL" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Registered tool/resource set vs. tests/test_mcp_server.py's docker-tier
# expectation — a hermetic cross-check (no Docker) so a drift is caught in
# the fast unit tier, not only when someone remembers to run the stdio tests.
# ---------------------------------------------------------------------------


def _load_test_mcp_server_module():
    """Load tests/test_mcp_server.py by path — it lives outside any package
    (tests/ has no __init__.py) so it can't be imported by name from here."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parent.parent / "test_mcp_server.py"
    spec = importlib.util.spec_from_file_location("test_mcp_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.asyncio
async def test_expected_tools_matches_live_registration():
    """tests/test_mcp_server.py:_EXPECTED_TOOLS must equal the tools actually
    registered on the FastMCP instance. That file's strict-equality assertion
    only runs against the Docker stack; this mirrors the same check
    hermetically so CI's unit tier catches drift immediately (#167/#170:
    _EXPECTED_TOOLS listed only 9 tools while 18, now 21, were registered)."""
    from applire.mcp.server import mcp

    module = _load_test_mcp_server_module()
    tools = await mcp.list_tools()
    names = {t.name for t in tools}

    assert names == module._EXPECTED_TOOLS, (
        f"Live tool set != tests/test_mcp_server.py._EXPECTED_TOOLS.\n"
        f"Only live: {names - module._EXPECTED_TOOLS}\n"
        f"Only expected: {module._EXPECTED_TOOLS - names}"
    )


@pytest.mark.asyncio
async def test_expected_resource_templates_matches_live_registration():
    """Same cross-check for resource templates — flow://{flow_id} was
    previously missing from _EXPECTED_TEMPLATE_URIS."""
    from applire.mcp.server import mcp

    module = _load_test_mcp_server_module()
    templates = await mcp.list_resource_templates()
    uris = {t.uriTemplate for t in templates}

    assert uris == module._EXPECTED_TEMPLATE_URIS, (
        f"Live template URIs != tests/test_mcp_server.py._EXPECTED_TEMPLATE_URIS.\n"
        f"Only live: {uris - module._EXPECTED_TEMPLATE_URIS}\n"
        f"Only expected: {module._EXPECTED_TEMPLATE_URIS - uris}"
    )

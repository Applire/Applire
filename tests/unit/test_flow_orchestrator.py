"""
Iteration 15 — Flow Orchestrator (unit tests)

Covers:
  - VALID_TRANSITIONS graph completeness
  - _compute_actions per (step, user_type)
  - InvalidTransitionError / ArtifactRequiredError raised correctly
  - SQLite persistence of FlowSession model
  - create_flow: new vs returning user_type, idempotent re-creation
  - advance_flow: valid transition + FK written, invalid → error, missing artifact → error
  - advance_flow: completed_at set on "complete" step
  - Unique constraint enforced on (user_id, job_id)

No Docker, no LLM, no external services.

Run:
    pytest tests/unit/test_iter15_flow_orchestrator.py -v
"""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from applire.services.flow.orchestrator import (
    REOPEN_STEPS,
    VALID_TRANSITIONS,
    ArtifactNotFoundError,
    ArtifactRequiredError,
    InvalidTransitionError,
    _compute_actions,
    advance_flow,
    advance_flow_on_interview_complete,
    create_flow,
)
from applire.schemas.flow import AdvanceFlowRequest, CreateFlowRequest
from applire.models.flow import FlowSession
from applire.models.session import InterviewSession

from tests.support.posting_links import link_posting
from tests.support.profile_factory import make_master_profile

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_STUB_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


@pytest_asyncio.fixture
async def db():
    """In-memory SQLite session with all models registered."""
    from applire.db.session import Base  # noqa: F401
    import applire.models.user       # noqa: F401
    import applire.models.job        # noqa: F401
    import applire.models.profile    # noqa: F401
    import applire.models.gap        # noqa: F401
    import applire.models.cv         # noqa: F401
    import applire.models.session    # noqa: F401
    import applire.models.flow       # noqa: F401
    import applire.models.application  # noqa: F401
    import applire.models.cover_letter  # noqa: F401
    import applire.models.color_profile  # noqa: F401
    import applire.models.company  # noqa: F401
    import applire.models.user_settings  # noqa: F401
    import applire.models.uploads    # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def user_and_job(db):
    """Insert a stub user and job analysis; return (user, job)."""
    from applire.models.user import User
    from applire.models.job import JobAnalysis

    user = User(
        id=_STUB_USER_ID,
        email="local@applire.community",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    job = JobAnalysis(
        id=uuid.uuid4(),
        raw_text_hash="abc123",
        raw_text="Senior Python Engineer at Fintech GmbH",
        role_title="Senior Python Engineer",
        required_skills=["Python", "FastAPI"],
        nice_to_have_skills=[],
        keywords=["Python"],
        seniority_level="senior",
        company_culture_signals=[],
        language_requirement="DE",
    )
    db.add(user)
    db.add(job)
    await db.flush()
    # ADR-092: the user reaches the shared posting only through their link.
    await link_posting(db, job, user.id)
    await db.commit()
    return user, job


# ---------------------------------------------------------------------------
# Artifact factories — #676 line 1 (was #581): advance_flow now looks the
# artifact_id referent up before writing the FK, so every test driving it into
# gap_analysis / interview / complete needs a REAL row for that id (a bare
# uuid.uuid4() used to slide through unchecked on in-memory sqlite, which has no
# FK enforcement — see the module docstring above and #676 line 1's report: the
# raw write only ever 500'd on a real, FK-enforcing database).
# ---------------------------------------------------------------------------


async def _make_gap_analysis(db, job, **overrides):
    """A real GapAnalysis row. Defaults to a non-empty category_c so
    _gap_items_present sees "gaps present" (interview offered) — the same
    routing the old bare-uuid.uuid4() fixture got for free from
    _gap_items_present's "artifact not found → safe default" branch. Pass
    category_b=[]/category_c=[] explicitly for a clean-sweep scenario.
    """
    from applire.models.gap import GapAnalysis

    defaults = dict(
        job_analysis_id=job.id,
        profile_id=uuid.uuid4(),  # FK not enforced on in-memory sqlite
        input_fingerprint=f"fp-{uuid.uuid4()}",
        match_score=0.5,
        critical_gaps=[], minor_gaps=[], strengths=[], keyword_gaps=[],
        category_a=[], category_b=[], category_c=["Placeholder gap"],
    )
    defaults.update(overrides)
    gap = GapAnalysis(**defaults)
    db.add(gap)
    await db.commit()
    await db.refresh(gap)
    return gap


async def _make_interview_session(db, job, **overrides):
    defaults = dict(
        job_analysis_id=job.id,
        profile_id=uuid.uuid4(),  # FK not enforced on in-memory sqlite
        status="active",
        state={},
    )
    defaults.update(overrides)
    sess = InterviewSession(**defaults)
    db.add(sess)
    await db.commit()
    await db.refresh(sess)
    return sess


async def _make_generated_cv(db, job, **overrides):
    from datetime import timedelta

    from applire.models.cv import GeneratedCV

    defaults = dict(
        id=uuid.uuid4(),
        job_analysis_id=job.id,
        profile_id=uuid.uuid4(),  # FK not enforced on in-memory sqlite
        tailored_data={},
        template="classic_german",
        status="ready",
        created_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(days=90),
    )
    defaults.update(overrides)
    cv = GeneratedCV(**defaults)
    db.add(cv)
    await db.commit()
    await db.refresh(cv)
    return cv


# ---------------------------------------------------------------------------
# VALID_TRANSITIONS graph
# ---------------------------------------------------------------------------


def test_valid_transitions_completeness():
    """Every reachable step appears as a key in VALID_TRANSITIONS."""
    all_steps = {
        "jd_analysis", "cv_import", "gap_analysis",
        "interview", "cv_generation", "complete",
    }
    assert set(VALID_TRANSITIONS.keys()) == all_steps


def test_valid_transitions_terminal():
    # R2-3 (ADR-016 amended 2026-10-24): `complete` has no forward step; its
    # one edge is the reopened interview.
    assert VALID_TRANSITIONS["complete"] == ["interview"]


def test_valid_transitions_new_user_path():
    # new user: jd_analysis → cv_import → gap_analysis → interview → cv_generation → complete
    assert "cv_import" in VALID_TRANSITIONS["jd_analysis"]
    assert "gap_analysis" in VALID_TRANSITIONS["cv_import"]
    assert "interview" in VALID_TRANSITIONS["gap_analysis"]
    assert "cv_generation" in VALID_TRANSITIONS["interview"]
    assert "complete" in VALID_TRANSITIONS["cv_generation"]


def test_valid_transitions_returning_user_skips():
    # returning user skips cv_import (jd_analysis → gap_analysis)
    # and may skip interview (gap_analysis → cv_generation)
    assert "gap_analysis" in VALID_TRANSITIONS["jd_analysis"]
    assert "cv_generation" in VALID_TRANSITIONS["gap_analysis"]


def test_valid_transitions_no_cv_guided_onboarding():
    # US156 / FMEA 2.6 (ADR-016 amended): a user with a job but no CV skips
    # cv_import + gap_analysis — the guided interview builds the profile.
    assert "interview" in VALID_TRANSITIONS["jd_analysis"]
    # …also after they opened the files step; that is no reopened interview.
    assert "interview" in VALID_TRANSITIONS["cv_import"]
    assert "cv_import" not in REOPEN_STEPS


# ---------------------------------------------------------------------------
# _compute_actions
# ---------------------------------------------------------------------------


def test_compute_actions_jd_analysis_new():
    actions = _compute_actions("jd_analysis", "new")
    assert actions == {"next": "cv_import"}


def test_compute_actions_jd_analysis_returning():
    actions = _compute_actions("jd_analysis", "returning")
    assert actions == {"next": "gap_analysis"}


def test_compute_actions_cv_import():
    actions = _compute_actions("cv_import", "new")
    assert actions == {"next": "gap_analysis"}


def test_compute_actions_gap_analysis_new():
    actions = _compute_actions("gap_analysis", "new")
    assert "next" in actions and actions["next"] == "interview"
    assert "skip" in actions and actions["skip"] == "cv_generation"


def test_compute_actions_gap_analysis_gaps_offer_interview_any_user_type():
    """ADR-016 amendment (2026-07-13): the interview offer is GAP-driven, not
    user-type-driven. A returning user with gaps must get the mitigation
    option (Emma journey Branch A/B — Spaghettieis UAT finding)."""
    for user_type in ("new", "returning"):
        actions = _compute_actions(user_type=user_type, step="gap_analysis", has_gaps=True)
        assert actions == {"next": "interview", "skip": "cv_generation"}, user_type


def test_compute_actions_gap_analysis_no_gaps_go_straight_to_generation():
    """No gaps detected → the system proceeds directly to CV generation; an
    interview would have nothing to mitigate (either user type)."""
    for user_type in ("new", "returning"):
        actions = _compute_actions(user_type=user_type, step="gap_analysis", has_gaps=False)
        assert actions == {"next": "cv_generation"}, user_type


def test_compute_actions_gap_analysis_unknown_gaps_keeps_offer():
    """Unknown analysis (e.g. artifact not resolvable) → keep the safe default:
    never silently remove the mitigation option."""
    actions = _compute_actions("gap_analysis", "returning")
    assert actions == {"next": "interview", "skip": "cv_generation"}


def test_compute_actions_gap_analysis_open_gate_forces_interview():
    """ADR-041: a parked Tier-1 gate always forces the interview — even when
    the JD analysis found no gaps (the gate is confirmed there)."""
    actions = _compute_actions(
        "gap_analysis", "returning", has_open_gate=True, has_gaps=False
    )
    assert actions == {"next": "interview"}


def test_compute_actions_interview():
    assert _compute_actions("interview", "new") == {"next": "cv_generation"}


def test_compute_actions_cv_generation():
    # R2-3: the interview stays reachable after the CV step.
    assert _compute_actions("cv_generation", "new") == {"next": "complete", "reopen": "interview"}


def test_compute_actions_complete():
    # R2-3: `complete` has no forward step, but the interview can be reopened.
    assert _compute_actions("complete", "new") == {"reopen": "interview"}


# ---------------------------------------------------------------------------
# create_flow — new vs returning user
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_flow_new_user(db, user_and_job):
    _, job = user_and_job
    request = CreateFlowRequest(job_id=job.id)

    # Patch _resolve_user_type to return "new" (no profile in DB)
    response = await create_flow(request, _STUB_USER_ID, db)

    assert response.user_type == "new"
    assert response.current_step == "jd_analysis"
    assert response.available_actions == {"next": "cv_import"}
    assert response.job_summary.role_title == "Senior Python Engineer"


@pytest.mark.asyncio
async def test_f1_resume_after_the_tab_closed_mid_import_continues_to_gap_analysis(db, user_and_job):
    """F-1 (founder 2026-10-24, build-3 delivery F5): a first-run flow is created
    with no profile (user_type "new" → next cv_import). The tab closes while the
    import runs; the import finishes server-side. On resume the flow index page
    reads the state: it must continue to the gap analysis as if the tab had
    stayed open — the live path advances whenever >=1 CV parsed, at ANY
    completeness — not send the candidate back to upload the CV again."""
    from applire.services.flow.orchestrator import get_flow_state

    _, job = user_and_job
    created = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    assert created.user_type == "new" and created.available_actions == {"next": "cv_import"}

    # The import finished server-side: a THIN profile (far below MODE_B).
    db.add(make_master_profile(profile_json={"skills": [{"name": "Python", "category": "technical"}]}))
    await db.commit()

    state = await get_flow_state(created.flow_id, db, user_id=_STUB_USER_ID)
    assert state.current_step == "jd_analysis"
    assert state.user_type == "new"  # the frozen label is not rewritten
    assert state.available_actions == {"next": "gap_analysis"}


@pytest.mark.asyncio
async def test_f1_no_profile_yet_still_goes_to_the_import(db, user_and_job):
    from applire.services.flow.orchestrator import get_flow_state

    _, job = user_and_job
    created = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    state = await get_flow_state(created.flow_id, db, user_id=_STUB_USER_ID)
    assert state.available_actions == {"next": "cv_import"}


@pytest.mark.asyncio
async def test_create_flow_returning_user(db, user_and_job):
    _, job = user_and_job

    # Insert a profile with high completeness
    from applire.models.profile import MasterProfile
    profile = make_master_profile(
        profile_json={
            "work_experience": [{"company": "Acme", "role": "Dev", "start_date": "2020-01"}],
            "education": [{"institution": "TU Berlin", "degree": "BSc", "field": "CS"}],
            "skills": [{"name": "Python", "category": "technical", "proficiency": "expert"}],
            "languages": [{"language": "German", "level": "native"}],
            "personal_info": {"first_name": "Max", "last_name": "Muster", "email": "max@test.de"},
            "professional_summary": {"de": "Erfahrener Entwickler", "en": "Experienced developer"},
            "certifications": [],
            "publications": [],
            "volunteer_activities": [],
        }
    )
    db.add(profile)
    await db.commit()

    request = CreateFlowRequest(job_id=job.id)
    response = await create_flow(request, _STUB_USER_ID, db)

    assert response.user_type == "returning"
    assert response.available_actions == {"next": "gap_analysis"}


@pytest.mark.asyncio
async def test_create_flow_idempotent(db, user_and_job):
    """Second create_flow for same (user_id, job_id) returns existing flow_id."""
    _, job = user_and_job
    request = CreateFlowRequest(job_id=job.id)

    r1 = await create_flow(request, _STUB_USER_ID, db)
    r2 = await create_flow(request, _STUB_USER_ID, db)

    assert r1.flow_id == r2.flow_id


@pytest.mark.asyncio
async def test_create_flow_job_not_found(db, user_and_job):
    request = CreateFlowRequest(job_id=uuid.uuid4())
    with pytest.raises(LookupError, match="not found"):
        await create_flow(request, _STUB_USER_ID, db)


# ---------------------------------------------------------------------------
# advance_flow — valid transitions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_advance_flow_valid_transition(db, user_and_job):
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)

    gap = await _make_gap_analysis(db, job)
    result = await advance_flow(
        flow_resp.flow_id,
        AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id),
        db,
    )

    # new user skipped cv_import → gap_analysis directly allowed from jd_analysis
    assert result.current_step == "gap_analysis"
    assert result.available_actions["next"] == "interview"


@pytest.mark.asyncio
async def test_advance_to_gap_analysis_resolves_offer_from_artifact(db, user_and_job):
    """advance_flow(gap_analysis) reads the actual analysis: gaps present →
    interview offered; clean sweep → straight to cv_generation (ADR-016
    amendment 2026-07-13, Spaghettieis UAT)."""
    from applire.models.gap import GapAnalysis
    from applire.models.profile import MasterProfile

    _, job = user_and_job
    profile = make_master_profile(id=uuid.uuid4(), profile_json={"personal_info": {}})
    gap_with_items = GapAnalysis(
        job_analysis_id=job.id,
        profile_id=profile.id,
        input_fingerprint="fp-items",
        match_score=0.4,
        critical_gaps=[], minor_gaps=[], strengths=[], keyword_gaps=[],
        category_b=["Kubernetes"], category_c=["Terraform"],
    )
    db.add_all([profile, gap_with_items])
    await db.commit()

    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    result = await advance_flow(
        flow_resp.flow_id,
        AdvanceFlowRequest(step="gap_analysis", artifact_id=gap_with_items.id),
        db,
    )
    assert result.available_actions == {"next": "interview", "skip": "cv_generation"}


@pytest.mark.asyncio
async def test_advance_to_gap_analysis_clean_sweep_skips_interview(db, user_and_job):
    from applire.models.gap import GapAnalysis
    from applire.models.profile import MasterProfile

    _, job = user_and_job
    profile = make_master_profile(id=uuid.uuid4(), profile_json={"personal_info": {}})
    clean = GapAnalysis(
        job_analysis_id=job.id,
        profile_id=profile.id,
        input_fingerprint="fp-clean",
        match_score=0.95,
        critical_gaps=[], minor_gaps=[], strengths=[], keyword_gaps=[],
        category_a=["Python", "FastAPI"], category_b=[], category_c=[],
    )
    db.add_all([profile, clean])
    await db.commit()

    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    result = await advance_flow(
        flow_resp.flow_id,
        AdvanceFlowRequest(step="gap_analysis", artifact_id=clean.id),
        db,
    )
    assert result.available_actions == {"next": "cv_generation"}


@pytest.mark.asyncio
async def test_advance_flow_writes_artifact_fk(db, user_and_job):
    """artifact_id is stored on the flow record atomically."""
    from applire.models.flow import FlowSession
    from sqlalchemy import select

    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    gap = await _make_gap_analysis(db, job)

    await advance_flow(
        flow_resp.flow_id,
        AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id),
        db,
    )

    result = await db.execute(
        select(FlowSession).where(FlowSession.id == flow_resp.flow_id)
    )
    flow = result.scalar_one()
    assert flow.gap_analysis_id == gap.id


@pytest.mark.asyncio
async def test_advance_flow_cv_generation_no_artifact_succeeds(db, user_and_job):
    """interview → cv_generation requires no artifact_id."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    interview = await _make_interview_session(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db)

    # cv_generation must succeed without artifact_id
    result = await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)
    assert result.current_step == "cv_generation"


@pytest.mark.asyncio
async def test_advance_flow_idempotent_same_step_is_noop(db, user_and_job):
    """Re-advancing to the current step is a no-op, not a 409 (bug 6).

    A benign double-submit (e.g. photo-skip firing twice) must not raise
    InvalidTransitionError — it returns the current state unchanged.
    """
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)

    # Repeat the exact same transition — must NOT raise
    result = await advance_flow(
        flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db
    )
    assert result.current_step == "gap_analysis"


@pytest.mark.asyncio
async def test_advance_flow_idempotent_refreshes_artifact_fk(db, user_and_job):
    """Re-advancing to the current step with a new artifact_id updates the FK.

    Covers CV regeneration: the flow is already 'complete' but a freshly
    generated CV must be recorded.
    """
    from applire.models.flow import FlowSession
    from sqlalchemy import select

    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    interview = await _make_interview_session(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)
    cv_v1 = await _make_generated_cv(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="complete", artifact_id=cv_v1.id), db)

    cv_v2 = await _make_generated_cv(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="complete", artifact_id=cv_v2.id), db)

    flow = (await db.execute(select(FlowSession).where(FlowSession.id == flow_id))).scalar_one()
    assert flow.current_step == "complete"
    assert flow.generated_cv_id == cv_v2.id


@pytest.mark.asyncio
async def test_advance_flow_complete_requires_artifact(db, user_and_job):
    """cv_generation → complete requires artifact_id (generated_cv_id)."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    interview = await _make_interview_session(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)

    with pytest.raises(ArtifactRequiredError) as exc_info:
        await advance_flow(flow_id, AdvanceFlowRequest(step="complete"), db)

    assert exc_info.value.step == "complete"
    assert exc_info.value.field == "generated_cv_id"


@pytest.mark.asyncio
async def test_advance_flow_complete_writes_generated_cv_id(db, user_and_job):
    """generated_cv_id is persisted on the flow record when advancing to complete."""
    from applire.models.flow import FlowSession
    from sqlalchemy import select

    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    interview = await _make_interview_session(db, job)
    cv = await _make_generated_cv(db, job)

    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="complete", artifact_id=cv.id), db)

    result = await db.execute(select(FlowSession).where(FlowSession.id == flow_id))
    flow = result.scalar_one()
    assert flow.generated_cv_id == cv.id
    assert flow.completed_at is not None


@pytest.mark.asyncio
async def test_advance_flow_sets_completed_at(db, user_and_job):
    """Advancing to 'complete' sets completed_at."""
    from applire.models.flow import FlowSession
    from sqlalchemy import select

    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    interview = await _make_interview_session(db, job)
    cv = await _make_generated_cv(db, job)

    # Drive to complete step; cv_generation requires no artifact, complete requires generated_cv_id
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="complete", artifact_id=cv.id), db)

    result = await db.execute(select(FlowSession).where(FlowSession.id == flow_id))
    flow = result.scalar_one()
    assert flow.completed_at is not None
    assert flow.current_step == "complete"


# ---------------------------------------------------------------------------
# advance_flow — error cases
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_advance_flow_invalid_transition_raises(db, user_and_job):
    """Advancing to a step not in VALID_TRANSITIONS raises InvalidTransitionError."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)

    with pytest.raises(InvalidTransitionError) as exc_info:
        await advance_flow(
            flow_resp.flow_id,
            AdvanceFlowRequest(step="cv_generation"),  # illegal from jd_analysis
            db,
        )

    err = exc_info.value
    assert err.current == "jd_analysis"
    assert err.target == "cv_generation"
    assert "gap_analysis" in err.allowed or "cv_import" in err.allowed


@pytest.mark.asyncio
async def test_advance_flow_from_complete_raises(db, user_and_job):
    """From 'complete' every step except the reopened interview is refused (R2-3)."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    interview = await _make_interview_session(db, job)
    cv = await _make_generated_cv(db, job)

    # Reach complete; cv_generation requires no artifact, complete requires generated_cv_id
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="complete", artifact_id=cv.id), db)

    with pytest.raises(InvalidTransitionError) as exc_info:
        await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)

    assert exc_info.value.current == "complete"
    # R2-3: the interview is the ONLY way out of `complete`.
    assert exc_info.value.allowed == ["interview"]


@pytest.mark.asyncio
async def test_advance_flow_missing_artifact_raises(db, user_and_job):
    """Advancing to a step that requires artifact_id without one raises ArtifactRequiredError."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)

    with pytest.raises(ArtifactRequiredError) as exc_info:
        await advance_flow(
            flow_resp.flow_id,
            AdvanceFlowRequest(step="gap_analysis"),  # artifact_id=None
            db,
        )

    assert exc_info.value.step == "gap_analysis"
    assert exc_info.value.field == "gap_analysis_id"


@pytest.mark.asyncio
async def test_advance_flow_artifact_not_found_raises(db, user_and_job):
    """#676 line 1 (was #581): a wrong-referent artifact_id must raise a typed
    ArtifactNotFoundError, not fall through to a raw IntegrityError at commit."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    bogus_id = uuid.uuid4()  # no GapAnalysis row exists for this id

    with pytest.raises(ArtifactNotFoundError) as exc_info:
        await advance_flow(
            flow_resp.flow_id,
            AdvanceFlowRequest(step="gap_analysis", artifact_id=bogus_id),
            db,
        )

    assert exc_info.value.step == "gap_analysis"
    assert exc_info.value.artifact_id == bogus_id

    # The failed transition must not have partially applied.
    flow = await db.get(FlowSession, flow_resp.flow_id)
    assert flow.current_step == "jd_analysis"
    assert flow.gap_analysis_id is None


@pytest.mark.asyncio
async def test_advance_flow_complete_artifact_not_found_raises(db, user_and_job):
    """Same check on the 'complete' step (generated_cv_id) — the step named in
    #676 line 1's report."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    interview = await _make_interview_session(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)

    bogus_id = uuid.uuid4()  # no GeneratedCV row exists for this id
    with pytest.raises(ArtifactNotFoundError) as exc_info:
        await advance_flow(
            flow_id, AdvanceFlowRequest(step="complete", artifact_id=bogus_id), db
        )

    assert exc_info.value.step == "complete"
    assert exc_info.value.artifact_id == bogus_id

    flow = await db.get(FlowSession, flow_id)
    assert flow.current_step == "cv_generation"
    assert flow.generated_cv_id is None


@pytest.mark.asyncio
async def test_advance_flow_idempotent_artifact_not_found_raises(db, user_and_job):
    """The idempotent same-step re-advance path (artifact-refresh branch) must
    look the new artifact_id up too — it writes the FK through the same
    unchecked setattr as the main transition path before this fix."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id

    gap = await _make_gap_analysis(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)

    bogus_id = uuid.uuid4()
    with pytest.raises(ArtifactNotFoundError) as exc_info:
        await advance_flow(
            flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=bogus_id), db
        )

    assert exc_info.value.step == "gap_analysis"
    assert exc_info.value.artifact_id == bogus_id

    # The original FK must be unchanged — no partial write from the failed refresh.
    flow = await db.get(FlowSession, flow_id)
    assert flow.gap_analysis_id == gap.id


@pytest.mark.asyncio
async def test_advance_flow_flow_not_found(db, user_and_job):
    with pytest.raises(LookupError):
        await advance_flow(uuid.uuid4(), AdvanceFlowRequest(step="gap_analysis"), db)


# ---------------------------------------------------------------------------
# SQLite persistence
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_flow_session_sqlite_persistence(db, user_and_job):
    """FlowSession CRUD round-trip via SQLite."""
    from applire.models.flow import FlowSession
    from sqlalchemy import select

    _, job = user_and_job
    flow = FlowSession(
        user_id=_STUB_USER_ID,
        job_id=job.id,
        current_step="jd_analysis",
        user_type="new",
        available_actions={"next": "cv_import"},
    )
    db.add(flow)
    await db.commit()

    result = await db.execute(select(FlowSession).where(FlowSession.id == flow.id))
    persisted = result.scalar_one()
    assert persisted.current_step == "jd_analysis"
    assert persisted.available_actions == {"next": "cv_import"}


@pytest.mark.asyncio
async def test_unique_constraint_enforced(db, user_and_job):
    """Inserting a duplicate (user_id, job_id) raises IntegrityError."""
    from applire.models.flow import FlowSession

    _, job = user_and_job

    flow1 = FlowSession(
        user_id=_STUB_USER_ID,
        job_id=job.id,
        current_step="jd_analysis",
        user_type="new",
        available_actions={},
    )
    db.add(flow1)
    await db.commit()

    flow2 = FlowSession(
        user_id=_STUB_USER_ID,
        job_id=job.id,
        current_step="jd_analysis",
        user_type="new",
        available_actions={},
    )
    db.add(flow2)
    with pytest.raises(IntegrityError):
        await db.commit()


# ---------------------------------------------------------------------------
# advance_flow_on_interview_complete
# ---------------------------------------------------------------------------


async def _make_completed_interview_flow(db, user, job, *, current_step="interview"):
    sess = InterviewSession(
        job_analysis_id=job.id,
        profile_id=uuid.uuid4(),   # FK not enforced on in-memory sqlite
        status="complete",
        state={},
    )
    db.add(sess)
    await db.commit()
    await db.refresh(sess)

    flow = FlowSession(
        user_id=user.id,
        job_id=job.id,
        current_step=current_step,
        user_type="new",
        available_actions={"next": "cv_generation"},
        interview_session_id=sess.id,
    )
    db.add(flow)
    await db.commit()
    await db.refresh(flow)
    return sess, flow


@pytest.mark.asyncio
async def test_complete_interview_advances_flow_to_cv_generation(db, user_and_job):
    user, job = user_and_job
    sess, flow = await _make_completed_interview_flow(db, user, job)

    await advance_flow_on_interview_complete(sess.id, db)

    await db.refresh(flow)
    assert flow.current_step == "cv_generation"


@pytest.mark.asyncio
async def test_complete_interview_no_owning_flow_is_noop(db):
    # Mode C / profile-enrich: no flow points at this session — must not raise.
    await advance_flow_on_interview_complete(uuid.uuid4(), db)


@pytest.mark.asyncio
async def test_complete_interview_flow_not_on_interview_step_unchanged(db, user_and_job):
    user, job = user_and_job
    sess, flow = await _make_completed_interview_flow(
        db, user, job, current_step="cv_generation"
    )

    await advance_flow_on_interview_complete(sess.id, db)

    await db.refresh(flow)
    assert flow.current_step == "cv_generation"  # untouched


# ---------------------------------------------------------------------------
# R2-3 (ADR-016 amended 2026-10-24) — a finished flow may go back to the interview
# ---------------------------------------------------------------------------


async def _skip_to_complete(db, job):
    """The UX round-2 Felix path: gaps → "Create my CV now" (skip) → CV → complete,
    plus a cover letter linked to the flow. Returns (flow_id, gap, cv, letter_id)."""
    from applire.models.cover_letter import GeneratedCoverLetter

    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    flow_id = flow_resp.flow_id
    gap = await _make_gap_analysis(db, job)
    cv = await _make_generated_cv(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_id, AdvanceFlowRequest(step="cv_generation"), db)  # the skip
    await advance_flow(flow_id, AdvanceFlowRequest(step="complete", artifact_id=cv.id), db)
    from datetime import timedelta
    letter = GeneratedCoverLetter(
        id=uuid.uuid4(),
        job_analysis_id=job.id,
        profile_id=uuid.uuid4(),
        letter_data={},
        template="classic_german",
        status="ready",
        expires_at=datetime.now(timezone.utc) + timedelta(days=90),
    )
    db.add(letter)
    flow = await db.get(FlowSession, flow_id)
    flow.generated_cover_letter_id = letter.id
    await db.commit()
    return flow_id, gap, cv, letter.id


@pytest.mark.asyncio
async def test_complete_flow_reopens_into_interview_and_keeps_documents(db, user_and_job):
    """R2-3: skip → CV → letter leaves the flow `complete`; the interview can be
    taken afterwards and every recorded document stays on the flow (versions)."""
    _, job = user_and_job
    flow_id, gap, cv, letter_id = await _skip_to_complete(db, job)
    interview = await _make_interview_session(db, job)

    state = await advance_flow(
        flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db
    )

    assert state.current_step == "interview"
    flow = await db.get(FlowSession, flow_id)
    assert flow.interview_session_id == interview.id
    assert flow.generated_cv_id == cv.id
    assert flow.generated_cover_letter_id == letter_id
    assert flow.gap_analysis_id == gap.id
    assert flow.completed_at is not None  # the first completion stays recorded
    # The read path still reports the documents while the interview runs.
    assert state.cv_summary is not None and state.cv_summary.cv_id == cv.id
    assert state.cover_letter_summary is not None


@pytest.mark.asyncio
async def test_cv_generation_flow_reopens_into_interview(db, user_and_job):
    """R2-3: a flow parked at cv_generation (skip, CV page open) may also go back."""
    _, job = user_and_job
    flow_resp = await create_flow(CreateFlowRequest(job_id=job.id), _STUB_USER_ID, db)
    gap = await _make_gap_analysis(db, job)
    await advance_flow(flow_resp.flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    await advance_flow(flow_resp.flow_id, AdvanceFlowRequest(step="cv_generation"), db)
    interview = await _make_interview_session(db, job)

    state = await advance_flow(
        flow_resp.flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db
    )
    assert state.current_step == "interview"


@pytest.mark.asyncio
async def test_reopen_still_requires_the_interview_artifact(db, user_and_job):
    """R2-3 widens the graph, not the artifact gate: no session id → 422 shape."""
    _, job = user_and_job
    flow_id, *_ = await _skip_to_complete(db, job)
    with pytest.raises(ArtifactRequiredError):
        await advance_flow(flow_id, AdvanceFlowRequest(step="interview"), db)
    flow = await db.get(FlowSession, flow_id)
    assert flow.current_step == "complete"


@pytest.mark.asyncio
async def test_reopen_is_the_only_back_edge(db, user_and_job):
    """Only `interview` is reachable backwards — never gap_analysis or cv_import."""
    _, job = user_and_job
    flow_id, gap, *_ = await _skip_to_complete(db, job)
    with pytest.raises(InvalidTransitionError) as exc_info:
        await advance_flow(flow_id, AdvanceFlowRequest(step="gap_analysis", artifact_id=gap.id), db)
    assert exc_info.value.allowed == ["interview"]


@pytest.mark.asyncio
async def test_reopened_interview_completion_returns_to_cv_generation(db, user_and_job):
    """After the reopened interview the existing completion hook moves the flow to
    cv_generation, where the CV page finds the recorded CV ("Neu zuschneiden" then
    makes a new version) — nothing is regenerated or dropped."""
    _, job = user_and_job
    flow_id, _gap, cv, letter_id = await _skip_to_complete(db, job)
    interview = await _make_interview_session(db, job)
    await advance_flow(flow_id, AdvanceFlowRequest(step="interview", artifact_id=interview.id), db)

    interview.status = "complete"
    await db.commit()
    await advance_flow_on_interview_complete(interview.id, db)

    flow = await db.get(FlowSession, flow_id)
    assert flow.current_step == "cv_generation"
    assert flow.generated_cv_id == cv.id
    assert flow.generated_cover_letter_id == letter_id
    assert flow.available_actions == {"next": "complete", "reopen": "interview"}


@pytest.mark.asyncio
async def test_complete_advertises_the_reopen_action(db, user_and_job):
    """An agent reading get_flow_state at `complete` learns the edge exists."""
    _, job = user_and_job
    flow_id, *_ = await _skip_to_complete(db, job)
    flow = await db.get(FlowSession, flow_id)
    assert flow.available_actions == {"reopen": "interview"}

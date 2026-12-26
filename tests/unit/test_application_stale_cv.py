# Copyright (C) 2024-2026 Tobias Rosenbaum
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

"""E039 / US221 — Stale-CV indicator (journey Branch H).

An application's CV is stale when its newest READY generated CV predates the
newest Master-Profile enrichment record: the profile grew after the CV was
tailored, so the compounding profile has value the document doesn't show yet.

The hint is a read-model enrichment on ApplicationResponse (list + get + patch)
with an explained delta ("your profile gained X") aggregated from the
enrichment trail. Nudge, never a gate: dismissal persists per application
(stale_cv_dismissed_at) and re-arms when a NEWER enrichment lands. Re-tailoring
goes through the existing generation pipeline — a new ready CV simply postdates
the enrichment head and the hint disappears; a pinned submitted version (US219)
is never touched. No Docker, no LLM.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.support.posting_links import link_posting
from applire.schemas.application import (
    CreateApplicationRequest,
    PatchApplicationRequest,
)
from applire.services.application import (
    create_application,
    get_application,
    list_applications,
    patch_application,
)

_STUB_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

_NOW = datetime.now(timezone.utc)


@pytest_asyncio.fixture
async def db():
    """In-memory SQLite session with all models registered."""
    from applire.db.session import Base  # noqa: F401
    import applire.models.user        # noqa: F401
    import applire.models.job         # noqa: F401
    import applire.models.profile     # noqa: F401
    import applire.models.gap         # noqa: F401
    import applire.models.cv          # noqa: F401
    import applire.models.cover_letter  # noqa: F401
    import applire.models.session     # noqa: F401
    import applire.models.flow        # noqa: F401
    import applire.models.uploads     # noqa: F401
    import applire.models.application  # noqa: F401
    import applire.models.color_profile  # noqa: F401
    import applire.models.company  # noqa: F401
    import applire.models.user_settings  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()


def _make_job(**overrides):
    from applire.models.job import JobAnalysis

    defaults = dict(
        id=uuid.uuid4(),
        raw_text_hash=f"hash-{uuid.uuid4()}",
        raw_text="Sample JD",
        role_title="Data Analyst",
        company_name="DataCraft GmbH",
        required_skills=[],
        nice_to_have_skills=[],
        keywords=[],
        seniority_level="Senior",
        company_culture_signals=[],
        language_requirement="German",
    )
    defaults.update(overrides)
    return JobAnalysis(**defaults)


def _make_cv(job_id: uuid.UUID, *, created_at: datetime, **overrides):
    from applire.models.cv import GeneratedCV

    defaults = dict(
        id=uuid.uuid4(),
        job_analysis_id=job_id,
        profile_id=uuid.uuid4(),
        tailored_data={},
        template="classic_german",
        status="ready",
        created_at=created_at,
        expires_at=created_at + timedelta(days=90),
    )
    defaults.update(overrides)
    return GeneratedCV(**defaults)


def _enrichment_record(timestamp: str, changes: list[dict]) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "timestamp": timestamp,
        "source": "interview",
        "changes": changes,
    }


def _change(section: str, action: str = "added") -> dict:
    return {"section": section, "field": "x", "action": action}


def _make_profile(enrichment_records: list[dict]):
    from tests.support.profile_factory import make_master_profile

    return make_master_profile(
        id=uuid.uuid4(),
        profile_json={
            "personal_info": {"full_name": "Emma Beispiel"},
            "metadata": {"enrichment_history": enrichment_records},
        },
    )


def _iso(dt: datetime) -> str:
    return dt.isoformat()


async def _make_application(db, job=None):
    job = job or _make_job()
    db.add(job)
    await link_posting(db, job, _STUB_USER_ID)  # ADR-092 cl.5: own link to the posting
    await db.commit()
    return await create_application(
        _STUB_USER_ID, CreateApplicationRequest(job_analysis_id=job.id), db
    )


# ---------------------------------------------------------------------------
# Staleness signal
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_generated_cv_no_hint(db):
    """An application without a ready CV can't be stale — nothing to re-tailor."""
    db.add(_make_profile([_enrichment_record(_iso(_NOW), [_change("skills")])]))
    app = await _make_application(db)
    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is None


@pytest.mark.asyncio
async def test_cv_newer_than_enrichment_no_hint(db):
    """CV generated AFTER the last enrichment — profile hasn't grown since."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=5)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=1)))
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is None


@pytest.mark.asyncio
async def test_enrichment_after_cv_sets_hint_with_gained_delta(db):
    """Profile grew after the CV: hint carries the newest ready CV's identity,
    the enrichment head timestamp, and the per-section gained summary sourced
    from records NEWER than the CV only."""
    cv_at = _NOW - timedelta(days=10)
    db.add(_make_profile([
        # Before the CV — must NOT count toward the gained delta.
        _enrichment_record(_iso(_NOW - timedelta(days=20)), [_change("education")]),
        _enrichment_record(
            _iso(_NOW - timedelta(days=3)),
            [_change("skills"), _change("skills"), _change("work_experience")],
        ),
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    cv = _make_cv(app.job_analysis_id, created_at=cv_at, template="modern")
    db.add(cv)
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    hint = result.stale_cv
    assert hint is not None
    assert hint.latest_cv_id == cv.id
    assert hint.latest_cv_template == "modern"
    assert hint.profile_enriched_at == _NOW - timedelta(days=1)
    # Aggregated per section, ordered by count desc then section asc.
    assert [(g.section, g.count) for g in hint.gained] == [
        ("skills", 3),
        ("work_experience", 1),
    ]


@pytest.mark.asyncio
async def test_only_ready_cvs_count(db):
    """A newer pending/failed generation is not a version — the newest READY
    CV decides staleness; a job with no ready CV at all has no hint."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=2)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW, status="pending"))
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW, status="failed"))
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is not None  # ready CV (5d old) predates enrichment

    # A second application whose job only has a pending CV → no hint.
    app2 = await _make_application(db)
    db.add(_make_cv(app2.job_analysis_id, created_at=_NOW - timedelta(days=5), status="pending"))
    await db.commit()
    result2 = await get_application(app2.id, _STUB_USER_ID, db)
    assert result2.stale_cv is None


@pytest.mark.asyncio
async def test_retailor_clears_hint_and_keeps_pin(db):
    """Re-tailoring (a new ready CV via the existing pipeline) clears the hint;
    the pinned submitted version is never replaced (FMEA JF-E-P5.1)."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=3)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    v1 = _make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=10))
    db.add(v1)
    await db.commit()
    await patch_application(
        app.id, _STUB_USER_ID, PatchApplicationRequest(submitted_cv_id=v1.id), db
    )
    assert (await get_application(app.id, _STUB_USER_ID, db)).stale_cv is not None

    # One-click re-tailor lands a NEW version through the same pipeline.
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW))
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is None
    assert result.submitted_cv_id == v1.id  # pin untouched


@pytest.mark.asyncio
async def test_stale_cv_carries_pinned_cvs_target_pages(db):
    """E042/US236 (ADR-051 amendment §4): the read model exposes the newest
    ready CV's persisted target_pages so the frontend re-tailor call can
    forward it (Task 1.4, not this task)."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    cv = _make_cv(
        app.job_analysis_id, created_at=_NOW - timedelta(days=10), target_pages=3
    )
    db.add(cv)
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is not None
    assert result.stale_cv.target_pages == 3


@pytest.mark.asyncio
async def test_stale_cv_target_pages_is_none_for_legacy_cv(db):
    """A legacy/pre-E042 CV row has NULL target_pages — the read model must
    surface None rather than erroring."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    cv = _make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=10))
    db.add(cv)
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is not None
    assert result.stale_cv.target_pages is None


@pytest.mark.asyncio
async def test_terminal_status_no_hint(db):
    """Rejected/hired applications get no re-tailor nudge — nothing to send."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    for status in ("rejected", "hired"):
        app = await _make_application(db)
        db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
        await db.commit()
        await patch_application(
            app.id, _STUB_USER_ID, PatchApplicationRequest(user_status=status), db
        )
        result = await get_application(app.id, _STUB_USER_ID, db)
        assert result.stale_cv is None, f"user_status={status} must not nudge"


@pytest.mark.asyncio
async def test_soft_deleted_cv_ignored(db):
    """A deleted newest CV doesn't count — staleness follows the live artifact."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=3)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    old = _make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=10))
    fresh_deleted = _make_cv(app.job_analysis_id, created_at=_NOW, deleted_at=_NOW)
    db.add_all([old, fresh_deleted])
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is not None
    assert result.stale_cv.latest_cv_id == old.id


@pytest.mark.asyncio
async def test_no_profile_no_hint(db):
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()
    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is None


@pytest.mark.asyncio
async def test_list_carries_hint(db):
    """The dashboard list is enriched too — one profile read for the page."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    stale_app = await _make_application(db)
    db.add(_make_cv(stale_app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    fresh_app = await _make_application(db)
    db.add(_make_cv(fresh_app.job_analysis_id, created_at=_NOW))
    await db.commit()

    result = await list_applications(_STUB_USER_ID, db)
    by_id = {item.id: item for item in result.items}
    assert by_id[stale_app.id].stale_cv is not None
    assert by_id[fresh_app.id].stale_cv is None


@pytest.mark.asyncio
async def test_naive_enrichment_timestamp_handled(db):
    """Trail timestamps without a tz suffix are treated as UTC, not a crash."""
    naive = (_NOW - timedelta(days=1)).replace(tzinfo=None)
    db.add(_make_profile([
        _enrichment_record(naive.isoformat(), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is not None


# ---------------------------------------------------------------------------
# Dismissal — persisted, re-arms on newer enrichment
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dismiss_persists(db):
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    patched = await patch_application(
        app.id, _STUB_USER_ID, PatchApplicationRequest(dismiss_stale_cv=True), db
    )
    assert patched.stale_cv is None

    # Persisted: a later read is still quiet.
    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is None


@pytest.mark.asyncio
async def test_new_enrichment_rearms_after_dismiss(db):
    """A dismissal covers the enrichments known at dismiss time — when the
    profile grows AGAIN, the indicator comes back (Branch H: the compounding
    profile stays visible)."""
    from applire.models.profile import MasterProfile
    from sqlalchemy import select

    from tests.support.profile_factory import set_profile_json

    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    await patch_application(
        app.id, _STUB_USER_ID, PatchApplicationRequest(dismiss_stale_cv=True), db
    )
    assert (await get_application(app.id, _STUB_USER_ID, db)).stale_cv is None

    # The profile grows again — strictly after the dismissal.
    profile = (await db.execute(select(MasterProfile))).scalar_one()
    history = list(profile.profile_json["metadata"]["enrichment_history"])
    history.append(
        _enrichment_record(
            _iso(datetime.now(timezone.utc) + timedelta(seconds=1)),
            [_change("work_experience")],
        )
    )
    set_profile_json(profile, {
        **profile.profile_json,
        "metadata": {"enrichment_history": history},
    })
    await db.commit()

    result = await get_application(app.id, _STUB_USER_ID, db)
    assert result.stale_cv is not None
    assert [(g.section, g.count) for g in result.stale_cv.gained] == [
        ("skills", 1),
        ("work_experience", 1),
    ]


@pytest.mark.asyncio
async def test_dismiss_false_is_a_noop(db):
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    patched = await patch_application(
        app.id,
        _STUB_USER_ID,
        PatchApplicationRequest(dismiss_stale_cv=False, notes="keep"),
        db,
    )
    assert patched.stale_cv is not None


# ---------------------------------------------------------------------------
# Re-probe N3 (Hazelnut b3): only what a CV is written from is growth
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_notice_period_saved_after_the_cv_offers_no_retailor(db):
    """The letter form saves the notice period to the profile (B3-11) — an
    enrichment record with one `availability` change. No CV renders it, so it
    must not read as "Dein Profil ist gewachsen: availability +1"."""
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("availability", "updated")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    assert (await get_application(app.id, _STUB_USER_ID, db)).stale_cv is None


@pytest.mark.asyncio
async def test_only_cv_feeding_sections_are_counted_and_name_the_head(db):
    """Bookkeeping sections never reach the delta; the enrichment head is the
    newest CV-feeding change, not a later notice-period save."""
    skills_at = _NOW - timedelta(days=3)
    db.add(_make_profile([
        _enrichment_record(_iso(skills_at), [
            _change("skills"), _change("metadata"), _change("_meta"), _change(""),
            _change("professional_summary"),
        ]),
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("availability")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    hint = (await get_application(app.id, _STUB_USER_ID, db)).stale_cv
    assert hint is not None
    assert [(g.section, g.count) for g in hint.gained] == [
        ("professional_summary", 1), ("skills", 1),
    ]
    assert hint.profile_enriched_at == skills_at


@pytest.mark.asyncio
async def test_a_dismissed_hint_stays_dismissed_after_a_notice_period_save(db):
    from applire.models.profile import MasterProfile
    from sqlalchemy import select

    from tests.support.profile_factory import set_profile_json

    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()
    await patch_application(
        app.id, _STUB_USER_ID, PatchApplicationRequest(dismiss_stale_cv=True), db
    )
    profile = (await db.execute(select(MasterProfile))).scalar_one()
    history = list(profile.profile_json["metadata"]["enrichment_history"])
    history.append(_enrichment_record(
        _iso(datetime.now(timezone.utc) + timedelta(seconds=1)), [_change("availability")],
    ))
    set_profile_json(profile, {**profile.profile_json, "metadata": {"enrichment_history": history}})
    await db.commit()

    assert (await get_application(app.id, _STUB_USER_ID, db)).stale_cv is None


def test_every_cv_feeding_section_is_a_profile_section():
    from applire.schemas.profile import MasterProfileData
    from applire.services.application import CV_FEEDING_SECTIONS

    assert CV_FEEDING_SECTIONS <= set(MasterProfileData.model_fields)
    assert "availability" not in CV_FEEDING_SECTIONS


# ---------------------------------------------------------------------------
# Ruling B3-12: a newly recorded limit gets its own hint, and it wins
# ---------------------------------------------------------------------------


def _denial(action: str = "added") -> dict:
    return {"section": "metadata", "field": "denied_concepts", "action": action,
            "new_value": "Kubernetes"}


@pytest.mark.asyncio
async def test_a_limit_recorded_after_the_cv_arms_the_limit_hint(db):
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_denial()]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    hint = (await get_application(app.id, _STUB_USER_ID, db)).stale_cv
    assert hint is not None
    assert hint.reason == "new_limit"
    assert hint.gained == []


@pytest.mark.asyncio
async def test_the_limit_wins_over_growth_in_one_hint(db):
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=3)), [_change("skills")]),
        _enrichment_record(_iso(_NOW - timedelta(days=2)), [_denial()]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    hint = (await get_application(app.id, _STUB_USER_ID, db)).stale_cv
    assert hint.reason == "new_limit"
    assert [(g.section, g.count) for g in hint.gained] == [("skills", 1)]


@pytest.mark.asyncio
async def test_growth_alone_stays_profile_grew_and_an_older_limit_does_not_count(db):
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=9)), [_denial()]),  # before the CV
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    assert (await get_application(app.id, _STUB_USER_ID, db)).stale_cv.reason == "profile_grew"


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["updated", "removed"])
async def test_a_reconfirmed_escalated_or_removed_limit_is_not_a_new_one(db, action):
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_denial(action)]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    assert (await get_application(app.id, _STUB_USER_ID, db)).stale_cv is None


@pytest.mark.asyncio
@pytest.mark.parametrize("grew", [False, True])
async def test_a_limit_taken_back_since_is_no_hint(db, grew):
    """RULING F-2: recorded and withdrawn after the CV, the limit is no news."""
    withdrawn = {**_denial("removed"), "new_value": None, "old_value": "Kubernetes"}
    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=3)), [_denial(), *([_change("skills")] if grew else [])]),
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [withdrawn]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()

    hint = (await get_application(app.id, _STUB_USER_ID, db)).stale_cv
    assert hint.reason == "profile_grew" if grew else hint is None


@pytest.mark.asyncio
async def test_a_limit_after_a_dismissal_rearms_the_hint(db):
    from applire.models.profile import MasterProfile
    from sqlalchemy import select

    from tests.support.profile_factory import set_profile_json

    db.add(_make_profile([
        _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")]),
    ]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()
    await patch_application(
        app.id, _STUB_USER_ID, PatchApplicationRequest(dismiss_stale_cv=True), db
    )
    profile = (await db.execute(select(MasterProfile))).scalar_one()
    history = list(profile.profile_json["metadata"]["enrichment_history"])
    history.append(_enrichment_record(
        _iso(datetime.now(timezone.utc) + timedelta(seconds=1)), [_denial()],
    ))
    set_profile_json(profile, {**profile.profile_json, "metadata": {"enrichment_history": history}})
    await db.commit()

    hint = (await get_application(app.id, _STUB_USER_ID, db)).stale_cv
    assert hint is not None and hint.reason == "new_limit"


# ---------------------------------------------------------------------------
# Hazelnut b7 adversarial A-5 (MD7-10): a write the CV's own surface made
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_write_made_from_the_latest_cv_is_not_growth_for_that_cv(db):
    """The review card / section assist / section edit → profile on THIS CV
    wrote what the CV already says: no re-tailor nudge for it. A write tagged
    with another document (the letter's card) still is growth."""
    cv_id = uuid.uuid4()
    own = _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")])
    own.update(source="testimony", document_kind="cv", document_id=str(cv_id))
    db.add(_make_profile([own]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5), id=cv_id))
    await db.commit()
    assert (await get_application(app.id, _STUB_USER_ID, db)).stale_cv is None


@pytest.mark.asyncio
async def test_a_write_made_from_the_letter_is_still_growth_for_the_cv(db):
    letter_side = _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills")])
    letter_side.update(source="testimony", document_kind="cover_letter", document_id=str(uuid.uuid4()))
    db.add(_make_profile([letter_side]))
    app = await _make_application(db)
    db.add(_make_cv(app.job_analysis_id, created_at=_NOW - timedelta(days=5)))
    await db.commit()
    hint = (await get_application(app.id, _STUB_USER_ID, db)).stale_cv
    assert hint is not None and [(g.section, g.count) for g in hint.gained] == [("skills", 1)]


@pytest.mark.asyncio
async def test_an_undone_merge_nudges_only_a_cv_written_from_it(db):
    """Adversarial A-8: the undo's record (``source="undo"``, ``reverts_since`` =
    the merge) puts a CV written AFTER the merge behind — it still carries the
    undone facts — and leaves a CV older than the merge alone."""
    merge_at = _NOW - timedelta(days=3)
    undo = _enrichment_record(_iso(_NOW - timedelta(days=1)), [_change("skills", "removed")])
    undo.update(source="undo", reverts_since=_iso(merge_at))
    db.add(_make_profile([undo]))
    from_merge = await _make_application(db)
    older = await _make_application(db)
    db.add(_make_cv(from_merge.job_analysis_id, created_at=merge_at + timedelta(hours=1)))
    db.add(_make_cv(older.job_analysis_id, created_at=merge_at - timedelta(hours=1)))
    await db.commit()
    assert (await get_application(from_merge.id, _STUB_USER_ID, db)).stale_cv is not None
    assert (await get_application(older.id, _STUB_USER_ID, db)).stale_cv is None

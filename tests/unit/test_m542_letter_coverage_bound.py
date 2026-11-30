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

"""GB-26 (founder ruling 2026-11-30, ADR-048 amended 2026-11-30) — the letter's one
reviewer wiring point carries no coverage demand.

Was M5.4.2 (3): the letter's per-round coverage demand cap (``rank_coverage_demand``,
``LETTER_COVERAGE_TERMS_PER_ROUND``) bounded the VERIFIED COVERAGE CHECK block both
letter loops shared through ``cover_letter.py::_wrap_reviewer``. GB-26 deleted the
block, the bound and the cap: a claimable posting term the letter does not use is the
writer's hint and the person's optional ``letter.missing_terms`` note, never a reviewer
issue. The seam test below drives the real letter path with a claimable term the draft
does not show and reads every reviewer prompt the loops would send.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

# Four claimable terms; the draft below shows none of them.
_LEDGER_FOUR = [
    {"concept": "Arbeitsvorbereitung", "surface_forms": ["Arbeitsvorbereitung"],
     "claimable": True, "status": "direct", "sources": ["keyword"],
     "fit_weight": 0.25, "evidence": "Fertigungssteuerung bei Weberit"},
    {"concept": "Instandhaltung", "surface_forms": ["Instandhaltung"],
     "claimable": True, "status": "direct", "sources": ["required"],
     "fit_weight": 1.0, "evidence": "Instandhaltungsbudget verantwortet"},
    {"concept": "Supply Chain", "surface_forms": ["Supply Chain"],
     "claimable": True, "status": "partial", "sources": ["nice_to_have"],
     "fit_weight": 0.5, "evidence": "Materialdisposition gesteuert"},
    {"concept": "5S", "surface_forms": ["5S"],
     "claimable": True, "status": "direct", "sources": ["keyword"],
     "fit_weight": 0.0, "evidence": "5S-Workshops moderiert"},
]

_DRAFT_MISSING_ALL = {
    "body": {"paragraphs": [
        "Sehr geehrte Damen und Herren,",
        "Als Produktionsleiter fuehre ich 38 Mitarbeitende im Dreischichtbetrieb.",
    ]},
}


def test_the_bound_and_its_cap_are_gone():
    import applire.services.cover_letter as cl_mod
    import applire.services.keyword_ledger as kl

    for name in ("rank_coverage_demand", "render_verified_coverage_block",
                 "coverage_reviewer_prompt_fn", "letter_coverage_budget"):
        assert not hasattr(kl, name), name
    assert not hasattr(cl_mod, "LETTER_COVERAGE_TERMS_PER_ROUND")


def test_the_draft_really_misses_every_term():
    """The fixture claims a property: the shared presence predicate confirms it."""
    from applire.services.keyword_ledger import verified_missing_claimable

    assert len(verified_missing_claimable(_DRAFT_MISSING_ALL, _LEDGER_FOUR)) == 4


_MINIMAL_PROFILE_JSON = {"work_experience": [], "skills": []}


@pytest.mark.asyncio
async def test_no_letter_reviewer_prompt_carries_a_coverage_demand(db_m542):
    """Seam test for the letter's single reviewer wiring point
    (``cover_letter.py::_wrap_reviewer``, shared by both letter loops): with four
    claimable terms the draft does not show, no reviewer prompt either loop builds
    carries the VERIFIED COVERAGE CHECK or its "approved=false" obligation."""
    from applire.services.cover_letter import _render_cover_letter_background

    prompts: list[str] = []
    sources: list[str] = []

    async def capture(**kw):
        fn = kw.get("reviewer_prompt_fn")
        if fn is not None:
            sources.append(str(kw.get("source", "")))
            prompts.append(fn(kw.get("source", ""), _DRAFT_MISSING_ALL))
        return kw["draft"]

    job, cl = db_m542

    async def _aparse(prompt, system=None, **kw):
        return {
            "header": {"name": "Max Prober"},
            "recipient": {"name": None, "company": None, "date": None},
            "body": {"paragraphs": ["Sehr geehrte Damen und Herren,", "Ein Absatz."]},
            "signature": {"closing": None, "name": "Max Prober"},
        }

    provider = AsyncMock()
    provider.aparse_json = AsyncMock(side_effect=_aparse)

    with (
        patch("applire.services.cover_letter.get_provider", return_value=provider),
        patch("applire.services.posting_terms.stamp_for_generation",
              side_effect=lambda *a, **kw: [dict(e) for e in _LEDGER_FOUR]),
        patch("applire.services.cover_letter.review_and_refine",
              new=AsyncMock(side_effect=capture)),
        patch("applire.services.cover_letter_pdf.render_pdf",
              AsyncMock(return_value=b"%PDF-fake")),
        patch("applire.services.ats_audit.extract_text_and_pages",
              new=MagicMock(return_value=("text", 1))),
        patch("applire.services.cover_letter._update_ats_report_letter",
              new=AsyncMock()),
        patch("applire.services.cover_letter.AsyncSessionLocal") as sl,
    ):
        sl.return_value.__aenter__.return_value = _M542_DB["session"]
        await _render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id)

    assert prompts, "no reviewer prompt was built on the letter path"
    # the ledger reached the reviewer (its CLAIMABLE reference list is in the source)
    assert any("Instandhaltung" in src for src in sources)
    for prompt in prompts:
        assert "VERIFIED COVERAGE" not in prompt.upper()
        assert "You MUST set approved=false" not in prompt
        assert "ground truth" not in prompt


_M542_DB: dict = {}


@pytest_asyncio.fixture
async def db_m542():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from applire.db.session import Base  # noqa: F401
    import applire.models.user  # noqa: F401
    import applire.models.job  # noqa: F401
    import applire.models.profile  # noqa: F401
    import applire.models.gap  # noqa: F401
    import applire.models.cv  # noqa: F401
    import applire.models.session  # noqa: F401
    import applire.models.flow  # noqa: F401
    import applire.models.uploads  # noqa: F401
    import applire.models.application  # noqa: F401
    import applire.models.user_settings  # noqa: F401
    import applire.models.cover_letter  # noqa: F401
    from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter
    from applire.models.job import JobAnalysis
    from applire.models.user import User

    from tests.support.profile_factory import make_master_profile

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        unique = uuid.uuid4().hex[:12]
        user = User(id=uuid.uuid4(), email=f"m542-{unique}@test.com")
        job = JobAnalysis(
            id=uuid.uuid4(),
            raw_text_hash=f"m542{unique}",
            raw_text="Leiter Operations bei Rheinwerk",
            role_title="Leiter Operations",
            company_name="Rheinwerk",
            required_skills=["Instandhaltung"],
            nice_to_have_skills=["Supply Chain"],
            keywords=["Arbeitsvorbereitung", "5S"],
            seniority_level="senior",
            company_culture_signals=[],
            language_requirement="de",
            jd_language="de",
        )
        profile = make_master_profile(profile_json=_MINIMAL_PROFILE_JSON)
        session.add_all([user, job, profile])
        await session.flush()
        cl = GeneratedCoverLetter(
            job_analysis_id=job.id,
            profile_id=profile.id,
            template="classic_german",
            letter_data={},
            pre_gen_inputs={},
            status=CoverLetterStatus.pending.value,
        )
        session.add(cl)
        await session.commit()
        await session.refresh(cl)
        _M542_DB["session"] = session
        yield job, cl
    await engine.dispose()

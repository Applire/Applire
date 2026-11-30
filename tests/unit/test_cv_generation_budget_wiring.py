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

"""E042 / US237 — ``_render_cv_background`` computes the deterministic bullet
budget from the profile + Keyword Ledger + the row's persisted ``target_pages``,
and threads it into ``_tailor_cv_with_fallback`` (ADR-051 §3). Mocks the LLM
provider/DB session; no Docker, no LLM, no real network.
"""

import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))


def _profile_json() -> dict:
    return {
        "work_experience": [
            {"id": "w1", "company": "Acme", "role": "Engineer", "start_date": "2024-01",
             "end_date": None, "is_current": True, "responsibilities": ["Built a Kubernetes platform"],
             "achievements": []},
        ],
        "projects": [],
        "skills": ["Python"], "education": [], "languages": [],
        "personal_info": {"name": "Max", "email": None},
    }


def _tailored_raw() -> dict:
    return {
        "contact": {"name": "Max", "email": None, "phone": None, "location": None, "linkedin": None},
        "summary": "Dev.",
        "work_history": [{"company": "Acme", "role": "Engineer", "start_date": "2024-01",
                           "end_date": None, "bullets": []}],
        "skills": ["Python"], "education": [], "languages": [],
    }


@pytest.mark.asyncio
async def test_render_cv_background_threads_a_real_budget_into_the_fallback_call():
    from applire.services.cv_budget import BudgetResult

    ledger = [
        {"concept": "Kubernetes", "surface_forms": ["Kubernetes"], "claimable": True,
         "status": "direct", "sources": ["required"], "fit_weight": 1.0, "evidence": "8y"},
    ]

    cv_id, job_id, profile_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    mock_cv = MagicMock()
    mock_cv.status = "pending"
    mock_cv.target_pages = 3  # non-standard target — scaling must reach compute_bullet_budgets

    mock_job = MagicMock()
    mock_job.role_title = "Dev"
    mock_job.required_skills = []
    mock_job.nice_to_have_skills = []
    mock_job.keywords = []
    mock_job.seniority_level = ""
    mock_job.company_culture_signals = []
    mock_job.language_requirement = ""

    mock_profile = MagicMock()
    mock_profile.profile_json = _profile_json()

    mock_gap = MagicMock()
    mock_gap.keyword_gaps = []
    mock_gap.critical_gaps = []
    mock_gap.keyword_ledger = ledger

    mock_db = AsyncMock()
    mock_db.get.side_effect = lambda model, id_: {
        cv_id: mock_cv, job_id: mock_job, profile_id: mock_profile,
    }[id_]
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_gap
    mock_db.execute.side_effect = _execute_by_entity(mock_cv, mock_result, job_id)

    captured: dict = {}

    async def fake_fallback(*args, **kwargs):
        captured.update(kwargs)
        return _tailored_raw()

    with patch("applire.services.cv.AsyncSessionLocal") as mock_session_local, \
         patch("applire.services.cv.get_provider", return_value=AsyncMock()), \
         patch("applire.services.cv._tailor_cv_with_fallback", side_effect=fake_fallback), \
         patch("applire.services.cv.review_and_refine", new=AsyncMock(side_effect=lambda **kw: kw["draft"])), \
         patch("applire.services.cv._review_cv_language", new=AsyncMock(side_effect=lambda draft, *a, **kw: draft)), \
         patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"pdf")), \
         patch("applire.services.cv_section_editor.build_content_snapshot", return_value={}):
        mock_session_local.return_value.__aenter__.return_value = mock_db
        from applire.services.cv import _render_cv_background
        await _render_cv_background(cv_id, job_id, profile_id, "classic_german")

    assert "budget" in captured, "_tailor_cv_with_fallback was not given a budget"
    budget = captured["budget"]
    assert isinstance(budget, BudgetResult)
    assert budget.target_pages == 3  # record.target_pages, not the region default
    assert "w1" in budget.roles
    # target_pages=3 is +1 page above the DACH standard (2) -> top ceiling scales 5->6.
    assert budget.tiers["top"].max_bullets == 6
    # current + a claimable hit ("Kubernetes" present in the entry's responsibilities) -> top tier.
    assert budget.roles["w1"].tier == "top"


@pytest.mark.asyncio
async def test_render_cv_background_falls_back_to_region_standard_when_target_pages_is_null():
    """Legacy pre-E042 rows have target_pages=NULL — the background task must still
    resolve a usable target rather than crash or silently skip budgeting."""
    from applire.services.cv_budget import BudgetResult

    cv_id, job_id, profile_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    mock_cv = MagicMock()
    mock_cv.status = "pending"
    mock_cv.target_pages = None

    mock_job = MagicMock()
    mock_job.role_title = "Dev"
    mock_job.required_skills = []
    mock_job.nice_to_have_skills = []
    mock_job.keywords = []
    mock_job.seniority_level = ""
    mock_job.company_culture_signals = []
    mock_job.language_requirement = ""

    mock_profile = MagicMock()
    mock_profile.profile_json = _profile_json()

    mock_db = AsyncMock()
    mock_db.get.side_effect = lambda model, id_: {
        cv_id: mock_cv, job_id: mock_job, profile_id: mock_profile,
    }[id_]
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None  # no GapAnalysis row
    mock_db.execute.side_effect = _execute_by_entity(mock_cv, mock_result, job_id)

    captured: dict = {}

    async def fake_fallback(*args, **kwargs):
        captured.update(kwargs)
        return _tailored_raw()

    with patch("applire.services.cv.AsyncSessionLocal") as mock_session_local, \
         patch("applire.services.cv.get_provider", return_value=AsyncMock()), \
         patch("applire.services.cv._tailor_cv_with_fallback", side_effect=fake_fallback), \
         patch("applire.services.cv.review_and_refine", new=AsyncMock(side_effect=lambda **kw: kw["draft"])), \
         patch("applire.services.cv._review_cv_language", new=AsyncMock(side_effect=lambda draft, *a, **kw: draft)), \
         patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"pdf")), \
         patch("applire.services.cv_section_editor.build_content_snapshot", return_value={}):
        mock_session_local.return_value.__aenter__.return_value = mock_db
        from applire.services.cv import _render_cv_background
        await _render_cv_background(cv_id, job_id, profile_id, "classic_german")

    budget = captured["budget"]
    assert isinstance(budget, BudgetResult)
    assert budget.target_pages == 2  # DACH region standard, resolved via resolve_target_pages(None, None)


@pytest.mark.asyncio
async def test_no_cv_review_chain_carries_a_coverage_demand():
    """GB-26 (founder ruling 2026-11-30, ADR-048 amended 2026-11-30): the SEAM test for
    both CV call sites that used to wrap the reviewer in the VERIFIED COVERAGE CHECK —
    the tailoring loop and the terminal review. With a claimable ledger term the draft
    does not show, neither chain's reviewer prompt carries a coverage demand. (Was:
    ADR-076 clause 6 #543 — both sites threaded the real budget into the rank gate.)"""
    ledger = [
        {"concept": "Kubernetes", "surface_forms": ["Kubernetes"], "claimable": True,
         "status": "direct", "sources": ["required"], "fit_weight": 1.0, "evidence": "8y"},
    ]

    cv_id, job_id, profile_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    mock_cv = MagicMock()
    mock_cv.status = "pending"
    mock_cv.target_pages = 3

    mock_job = MagicMock()
    mock_job.role_title = "Dev"
    mock_job.required_skills = []
    mock_job.nice_to_have_skills = []
    mock_job.keywords = []
    mock_job.seniority_level = ""
    mock_job.company_culture_signals = []
    mock_job.language_requirement = ""

    mock_profile = MagicMock()
    mock_profile.profile_json = _profile_json()

    mock_gap = MagicMock()
    mock_gap.keyword_gaps = []
    mock_gap.critical_gaps = []
    mock_gap.keyword_ledger = ledger

    mock_db = AsyncMock()
    mock_db.get.side_effect = lambda model, id_: {
        cv_id: mock_cv, job_id: mock_job, profile_id: mock_profile,
    }[id_]
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_gap
    mock_db.execute.side_effect = _execute_by_entity(mock_cv, mock_result, job_id)

    prompts: dict[str, str] = {}

    async def capture(**kw):
        if kw.get("chain_id") in ("cv_tailoring", "cv_terminal_review"):
            prompts[kw["chain_id"]] = kw["reviewer_prompt_fn"](kw["source"], kw["draft"])
        return kw["draft"]

    with patch("applire.services.cv.AsyncSessionLocal") as mock_session_local, \
         patch("applire.services.cv.get_provider", return_value=AsyncMock()), \
         patch(
             "applire.services.cv._tailor_cv_with_fallback",
             new=AsyncMock(side_effect=lambda *a, **kw: _tailored_raw()),
         ), \
         patch("applire.services.cv.review_and_refine", new=AsyncMock(side_effect=capture)), \
         patch("applire.services.cv._review_cv_language", new=AsyncMock(side_effect=lambda draft, *a, **kw: draft)), \
         patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"pdf")), \
         patch("applire.services.cv_section_editor.build_content_snapshot", return_value={}):
        mock_session_local.return_value.__aenter__.return_value = mock_db
        from applire.services.cv import _render_cv_background
        await _render_cv_background(cv_id, job_id, profile_id, "classic_german")

    assert "cv_tailoring" in prompts, sorted(prompts)
    for chain, prompt in prompts.items():
        assert "VERIFIED COVERAGE" not in prompt.upper(), chain
        assert "You MUST set approved=false" not in prompt, chain


def _execute_by_entity(mock_cv, default_result, job_id):
    """ADR-092: the background render loads the CV via an owner-keyed SELECT
    (not ``db.get``), so route ``execute`` by the selected entity. The CV row
    is owned by the harness user, the acting owner."""
    from applire.models.application import Application
    from applire.models.cv import GeneratedCV
    from tests.support.owners import HARNESS_USER_ID

    mock_cv.user_id = HARNESS_USER_ID
    mock_cv.job_analysis_id = job_id

    def _execute(stmt, *args, **kwargs):
        entity = stmt.column_descriptions[0]["entity"]
        if entity is GeneratedCV:
            row = mock_cv
        elif entity is Application:
            row = None
        else:
            return default_result
        result = MagicMock()
        result.scalar_one_or_none.return_value = row
        return result

    return _execute


@pytest.mark.asyncio
async def test_render_cv_background_arms_the_page_ladder_with_this_jobs_skill_rank():
    """#786 L9/L18 (Hazelnut build 3): the generation path arms the page ladder and
    hands it the #192 skill rank for THIS job — without the rank the skills rung
    silently never fires (the seam the ladder's own tests cannot see)."""
    ledger = [
        {"concept": "Kubernetes", "surface_forms": ["Kubernetes"], "claimable": True,
         "status": "direct", "sources": ["required"], "fit_weight": 1.0, "evidence": "8y"},
    ]
    cv_id, job_id, profile_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    mock_cv = MagicMock()
    mock_cv.status = "pending"
    mock_cv.target_pages = 2
    mock_job = MagicMock()
    mock_job.role_title = "Dev"
    mock_job.required_skills = ["Kubernetes"]
    mock_job.nice_to_have_skills = []
    mock_job.keywords = []
    mock_job.seniority_level = ""
    mock_job.company_culture_signals = []
    mock_job.language_requirement = ""
    mock_profile = MagicMock()
    mock_profile.profile_json = _profile_json()
    mock_gap = MagicMock()
    mock_gap.keyword_gaps = []
    mock_gap.critical_gaps = []
    mock_gap.keyword_ledger = ledger
    mock_db = AsyncMock()
    mock_db.get.side_effect = lambda model, id_: {
        cv_id: mock_cv, job_id: mock_job, profile_id: mock_profile,
    }[id_]
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_gap
    mock_db.execute.side_effect = _execute_by_entity(mock_cv, mock_result, job_id)

    seen: list = []

    async def spy_measure(record, db, ctx):
        seen.append(ctx)
        raise RuntimeError("stop here — the caller degrades to an unmeasured delivery")

    with patch("applire.services.cv.AsyncSessionLocal") as mock_session_local, \
         patch("applire.services.cv.get_provider", return_value=AsyncMock()), \
         patch(
             "applire.services.cv._tailor_cv_with_fallback",
             new=AsyncMock(side_effect=lambda *a, **kw: _tailored_raw()),
         ), \
         patch("applire.services.cv.review_and_refine", new=AsyncMock(side_effect=lambda **kw: kw["draft"])), \
         patch("applire.services.cv._review_cv_language", new=AsyncMock(side_effect=lambda draft, *a, **kw: draft)), \
         patch("applire.services.cv._measure_and_condense", new=spy_measure), \
         patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"pdf")), \
         patch("applire.services.cv_section_editor.build_content_snapshot", return_value={}):
        mock_session_local.return_value.__aenter__.return_value = mock_db
        from applire.services.cv import _render_cv_background
        await _render_cv_background(cv_id, job_id, profile_id, "classic_german")

    assert seen, "_measure_and_condense was never reached"
    ctx = seen[0]
    assert ctx.page_ladder is True
    assert callable(ctx.skill_tier)
    assert ctx.skill_tier("Kubernetes") == 0
    assert ctx.skill_tier("Kosmetik-Verpackungen") == 3


@pytest.mark.asyncio
async def test_render_cv_background_hands_the_final_measure_to_the_page_cut_proposal():
    """#786 L-3: the x+1 proposal is computed at the ready-commit from the SAME
    context and the LAST measurement — the seam ``test_cv_page_overflow`` cannot see."""
    from types import SimpleNamespace

    from applire.services.cv import MeasuredRender

    cv_id, job_id, profile_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    mock_cv = MagicMock()
    mock_cv.status = "pending"
    mock_cv.target_pages = 2
    mock_job = MagicMock()
    mock_job.role_title = "Dev"
    mock_job.required_skills = ["Kubernetes"]
    mock_job.nice_to_have_skills = []
    mock_job.keywords = []
    mock_job.seniority_level = ""
    mock_job.company_culture_signals = []
    mock_job.language_requirement = ""
    mock_profile = MagicMock()
    mock_profile.profile_json = _profile_json()
    mock_gap = MagicMock()
    mock_gap.keyword_gaps = []
    mock_gap.critical_gaps = []
    mock_gap.keyword_ledger = []
    mock_db = AsyncMock()
    mock_db.get.side_effect = lambda model, id_: {
        cv_id: mock_cv, job_id: mock_job, profile_id: mock_profile,
    }[id_]
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_gap
    mock_db.execute.side_effect = _execute_by_entity(mock_cv, mock_result, job_id)

    measured = MeasuredRender("", 3, True, 2, "DACH")
    proposals: list = []

    async def spy_measure(record, db, ctx):
        return measured

    async def spy_terminal(record, db, **kw):
        return SimpleNamespace(prose_draft=kw["prose_draft"], measured=kw["measured"],
                               rounds=0, reentry_exhausted=False, outcome=None,
                               final_raw=None)

    async def spy_propose(record, db, ctx, m):
        proposals.append((ctx, m))

    with patch("applire.services.cv.AsyncSessionLocal") as mock_session_local, \
         patch("applire.services.cv.get_provider", return_value=AsyncMock()), \
         patch(
             "applire.services.cv._tailor_cv_with_fallback",
             new=AsyncMock(side_effect=lambda *a, **kw: _tailored_raw()),
         ), \
         patch("applire.services.cv.review_and_refine", new=AsyncMock(side_effect=lambda **kw: kw["draft"])), \
         patch("applire.services.cv._review_cv_language", new=AsyncMock(side_effect=lambda draft, *a, **kw: draft)), \
         patch("applire.services.cv._measure_and_condense", new=spy_measure), \
         patch("applire.services.cv._terminal_review", new=spy_terminal), \
         patch("applire.services.cv._update_ats_report", new=AsyncMock()), \
         patch("applire.services.cv._propose_page_cut", new=spy_propose), \
         patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"pdf")), \
         patch("applire.services.cv_section_editor.build_content_snapshot", return_value={}):
        mock_session_local.return_value.__aenter__.return_value = mock_db
        from applire.services.cv import _render_cv_background
        await _render_cv_background(cv_id, job_id, profile_id, "classic_german")

    assert len(proposals) == 1, "the proposal runs once, at the ready-commit"
    ctx, m = proposals[0]
    assert m is measured
    assert ctx.target == 2 and ctx.page_ladder is True and callable(ctx.skill_tier)

"""
Iteration 13 — Unit tests: the gap pre-pass (EXPERIENCE FACTS) + GapDetector node.

Issue 859 / founder ruling SF-3 (2026-11-28, ADR-062 clause 3): the pre-pass computes facts
only — total years, the length of each position, the seniority threshold. The substring skill
match ("matched (direct)"), the token-overlap tenure reasons and the DACH keyword signal
("inferred_b") are gone; the classifier judges every requirement.

All tests run without LLM calls, DB, or external services.
"""

import json
from datetime import date, timedelta

import pytest

from applire.services.gap_inference import (
    ExperienceFacts,
    PositionDuration,
    _seniority_threshold,
    _seniority_threshold_met,
    _total_experience_years,
    experience_facts,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _work_entry(
    company: str = "Acme",
    role: str = "Engineer",
    start_years_ago: int = 5,
    end_years_ago: int | None = None,
    industry: str = "",
    technologies: list[str] | None = None,
) -> dict:
    start = (date.today() - timedelta(days=start_years_ago * 365)).isoformat()
    end = None if end_years_ago is None else (
        date.today() - timedelta(days=end_years_ago * 365)
    ).isoformat()
    return {
        "company": company,
        "role": role,
        "start_date": start,
        "end_date": end,
        "industry_context": industry,
        "technologies": technologies or [],
    }


def _profile(skills: list = None, work: list = None, education: list = None, languages: list = None) -> dict:
    return {
        "skills": skills or [],
        "work_experience": work or [],
        "education": education or [],
        "languages": languages or [],
    }


def _job(
    required: list[str] = None,
    keywords: list[str] = None,
    seniority: str = "",
) -> dict:
    return {
        "required_skills": required or [],
        "nice_to_have_skills": [],
        "keywords": keywords or [],
        "seniority_level": seniority,
        "company_culture_signals": [],
        "language_requirement": None,
    }


# ---------------------------------------------------------------------------
# No verdict from strings (issue 859)
# ---------------------------------------------------------------------------


class TestFactsCarryNoVerdict:
    def test_no_requirement_string_reaches_the_facts(self):
        """The old pre-pass sent "Java" in as matched because a skill "JavaScript"
        contained it, and "Stakeholder Management" because a skill "R" was inside it."""
        profile = _profile(
            skills=["JavaScript", "R", {"name": "SAP (data source)"}],
            work=[_work_entry(start_years_ago=6, end_years_ago=0, industry="stakeholder management java sap")],
        )
        job = _job(required=["Java", "Stakeholder Management", "SAP"], seniority="Senior")
        rendered = json.dumps(experience_facts(job, profile).as_prompt_dict())
        for requirement in ("Java", "Stakeholder", "SAP"):
            assert requirement not in rendered

    def test_the_facts_have_exactly_three_kinds(self):
        facts = experience_facts(_job(seniority="Senior"), _profile(work=[_work_entry()]))
        assert set(facts.as_prompt_dict()) == {"total_experience_years", "positions", "seniority"}

    def test_defaults_are_empty(self):
        facts = ExperienceFacts()
        assert facts.positions == []
        assert facts.total_experience_years == 0.0
        assert facts.seniority_threshold_met is None

    def test_tolerates_missing_inputs(self):
        facts = experience_facts({}, {})
        assert facts.as_prompt_dict()["positions"] == []
        assert experience_facts(None, None).total_experience_years == 0.0  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Position durations
# ---------------------------------------------------------------------------


class TestPositionDurations:
    def test_one_duration_per_dated_entry(self):
        work = [
            _work_entry(company="Varena", role="QA Lead", start_years_ago=6, end_years_ago=1),
            _work_entry(company="Acme", role="Engineer", start_years_ago=1, end_years_ago=None),
        ]
        facts = experience_facts(_job(), _profile(work=work))
        assert [(p.position, p.kind) for p in facts.positions] == [
            ("QA Lead @ Varena", "work"),
            ("Engineer @ Acme", "work"),
        ]
        assert 4.8 < facts.positions[0].years < 5.2

    def test_current_job_counts_to_today(self):
        facts = experience_facts(_job(), _profile(work=[_work_entry(start_years_ago=5, end_years_ago=None)]))
        assert 4.8 < facts.positions[0].years < 5.2

    def test_projects_and_volunteering_are_labelled_with_their_kind(self):
        profile = {
            "work_experience": [],
            "projects": [{"name": "Open-source contribution", "start_date": "2019-03", "end_date": "2021-03"}],
            "volunteer_activities": [{"role": "Coach", "organization": "NGO", "start_date": "2020-01",
                                      "end_date": "2022-01"}],
        }
        rendered = experience_facts(_job(), profile).as_prompt_dict()["positions"]
        assert rendered[0] == {"position": "Open-source contribution", "years": 2.0, "kind": "project"}
        assert rendered[1] == {"position": "Coach @ NGO", "years": 2.0, "kind": "volunteer"}

    def test_an_entry_without_a_computable_duration_states_none(self):
        work = [
            {"company": "Undated", "role": "Engineer"},
            {"company": "Broken", "role": "Engineer", "start_date": "2020-01", "end_date": "soon"},
            {"company": "Reversed", "role": "Engineer", "start_date": "2022-01", "end_date": "2020-01"},
        ]
        assert experience_facts(_job(), _profile(work=work)).positions == []

    def test_position_duration_shape(self):
        p = PositionDuration(position="Engineer @ Acme", years=2.5)
        assert p.kind == "work"


# ---------------------------------------------------------------------------
# Seniority threshold
# ---------------------------------------------------------------------------


class TestSeniorityFacts:
    def test_senior_threshold_met_by_8y_experience(self):
        work = [
            _work_entry(start_years_ago=9, end_years_ago=5),
            _work_entry(start_years_ago=5, end_years_ago=0),
        ]
        facts = experience_facts(_job(seniority="Senior"), _profile(work=work))
        assert facts.seniority_threshold_years == 5.0
        assert facts.seniority_threshold_met is True

    def test_senior_threshold_not_met_by_2y(self):
        facts = experience_facts(_job(seniority="Senior"), _profile(work=[_work_entry(start_years_ago=2)]))
        assert facts.seniority_threshold_met is False

    def test_an_unknown_level_states_no_threshold(self):
        """A level the table does not know is no bar — never a guessed one."""
        facts = experience_facts(_job(seniority=""), _profile(work=[_work_entry(start_years_ago=20)]))
        assert facts.seniority_level is None
        assert facts.seniority_threshold_years is None
        assert facts.seniority_threshold_met is None

    def test_seniority_threshold_met_helper(self):
        assert _seniority_threshold_met("senior", 7.0) is True
        assert _seniority_threshold_met("senior", 4.0) is False
        assert _seniority_threshold_met("lead", 8.0) is True
        assert _seniority_threshold_met("lead", 7.0) is False
        assert _seniority_threshold_met("junior", 0.5) is True
        assert _seniority_threshold_met("mid", 3.5) is True
        assert _seniority_threshold_met("mid", 2.0) is False
        assert _seniority_threshold_met("", 20.0) is False

    def test_seniority_threshold_helper_reads_the_level_case_insensitively(self):
        assert _seniority_threshold("Senior") == 5.0
        assert _seniority_threshold("Head of Operations") == 10.0
        assert _seniority_threshold("Leitung") is None

    def test_total_experience_years_helper(self):
        work = [
            _work_entry(start_years_ago=4, end_years_ago=2),  # ~2 years
            _work_entry(start_years_ago=2, end_years_ago=0),  # ~2 years
        ]
        total = _total_experience_years(work)
        assert 3.5 < total < 4.5

    # --- cross-kind total-years (US172 / ADR-044) ---

    def test_volunteer_only_profile_counts_toward_the_seniority_fact(self):
        """The NGO-candidate case from ADR-044: volunteering counts toward total years."""
        profile = {
            "work_experience": [],
            "projects": [],
            "volunteer_activities": [{
                "role": "Lead Volunteer Engineer", "organization": "NGO Tech",
                "start_date": "2018-01", "end_date": "2024-01",  # 6 years
            }],
        }
        facts = experience_facts(_job(seniority="Senior"), profile)
        assert 5.9 < facts.total_experience_years < 6.1
        assert facts.seniority_threshold_met is True

    def test_project_only_profile_counts_toward_total_experience_years(self):
        project_entry = {
            "name": "Open-source contribution",
            "role": "Core maintainer",
            "start_date": "2019-03",
            "end_date": "2021-03",  # ~2 years
        }
        assert _total_experience_years([project_entry]) > 0

    def test_work_plus_volunteer_non_overlapping_sums_correctly(self):
        work_entry = {"role": "Software Engineer", "company": "TechCorp",
                      "start_date": "2021-01", "end_date": "2023-01"}
        volunteer_entry = {"role": "Volunteer Coder", "organization": "NGO",
                           "start_date": "2019-01", "end_date": "2021-01"}
        total = _total_experience_years([work_entry, volunteer_entry])
        assert 3.5 < total < 4.5, f"Expected ~4 years, got {total:.2f}"

    def test_work_only_below_the_senior_bar(self):
        work = [
            _work_entry(start_years_ago=4, end_years_ago=2),
            _work_entry(start_years_ago=2, end_years_ago=0),
        ]
        facts = experience_facts(_job(seniority="Senior"), _profile(work=work))
        assert facts.seniority_threshold_met is False  # ~4 years total < 5

    def test_concurrent_work_and_volunteer_not_double_counted(self):
        work = {"role": "Engineer", "company": "Acme", "start_date": "2019-01", "end_date": "2023-01"}
        volunteer = {"role": "Weekend Volunteer", "organization": "NGO",
                     "start_date": "2019-01", "end_date": "2023-01"}
        total = _total_experience_years([work, volunteer])
        assert 3.5 < total < 4.5, f"Concurrent spans must de-overlap; got {total:.2f}"


# ---------------------------------------------------------------------------
# gap_detector node
# ---------------------------------------------------------------------------


class TestGapDetector:
    """Tests for the GapDetector node using a mock GapAnalysis object."""

    class _FakeGapAnalysis:
        def __init__(self, gap_clusters=None):
            self.gap_clusters = gap_clusters or []

    def test_category_c_comes_before_b(self):
        from applire.services.interview_graph import gap_detector

        ga = self._FakeGapAnalysis(
            gap_clusters=[
                {"id": "cluster-b", "label": "B-requirement", "category": "B", "gaps": ["B-requirement"], "jd_skills": [], "jd_context": ""},
                {"id": "cluster-c1", "label": "C-requirement-1", "category": "C", "gaps": ["C-requirement-1"], "jd_skills": [], "jd_context": ""},
                {"id": "cluster-c2", "label": "C-requirement-2", "category": "C", "gaps": ["C-requirement-2"], "jd_skills": [], "jd_context": ""},
            ]
        )
        targets, categories, clusters_by_id = gap_detector(ga)
        assert targets.index("cluster-c1") < targets.index("cluster-b")
        assert targets.index("cluster-c2") < targets.index("cluster-b")

    def test_category_a_excluded(self):
        from applire.services.interview_graph import gap_detector

        # gap_detector reads gap_clusters only; category A is not included in clusters
        ga = self._FakeGapAnalysis(
            gap_clusters=[
                {"id": "cluster-b", "label": "B-req", "category": "B", "gaps": ["B-req"], "jd_skills": [], "jd_context": ""},
                {"id": "cluster-c", "label": "C-req", "category": "C", "gaps": ["C-req"], "jd_skills": [], "jd_context": ""},
            ]
        )
        targets, categories, clusters_by_id = gap_detector(ga)
        assert "A-matched" not in targets

    def test_categories_dict_correct(self):
        from applire.services.interview_graph import gap_detector

        ga = self._FakeGapAnalysis(
            gap_clusters=[
                {"id": "cluster-b", "label": "B-req", "category": "B", "gaps": ["B-req"], "jd_skills": [], "jd_context": ""},
                {"id": "cluster-c", "label": "C-req", "category": "C", "gaps": ["C-req"], "jd_skills": [], "jd_context": ""},
            ]
        )
        targets, categories, clusters_by_id = gap_detector(ga)
        assert categories["cluster-b"] == "B"
        assert categories["cluster-c"] == "C"

    def test_legacy_fallback_uses_critical_gaps(self):
        """Records with empty gap_clusters fall back to empty lists (no legacy fallback in new API)."""
        from applire.services.interview_graph import gap_detector

        ga = self._FakeGapAnalysis(gap_clusters=[])
        targets, categories, clusters_by_id = gap_detector(ga)
        assert targets == []
        assert categories == {}

    def test_empty_gaps_returns_empty(self):
        from applire.services.interview_graph import gap_detector

        ga = self._FakeGapAnalysis()
        targets, categories, clusters_by_id = gap_detector(ga)
        assert targets == []
        assert categories == {}

    def test_match_score_range_float(self):
        """Validate that float match_score is accepted by GapAnalysisResponse schema."""
        from applire.schemas.gap import GapAnalysisResponse
        import uuid
        from datetime import datetime, timezone

        r = GapAnalysisResponse(
            id=uuid.uuid4(),
            job_analysis_id=uuid.uuid4(),
            profile_id=uuid.uuid4(),
            match_score=0.73,
            critical_gaps=["gap1"],
            minor_gaps=[],
            strengths=["strength1"],
            keyword_gaps=[],
            category_a=["skill"],
            category_b=["inferred"],
            category_c=["gap1"],
            created_at=datetime.now(timezone.utc),
        )
        assert r.match_score == 0.73

    def test_match_score_bounds(self):
        """match_score must be in [0.0, 1.0]."""
        from pydantic import ValidationError
        from applire.schemas.gap import GapAnalysisResponse
        import uuid
        from datetime import datetime, timezone

        base = dict(
            id=uuid.uuid4(),
            job_analysis_id=uuid.uuid4(),
            profile_id=uuid.uuid4(),
            critical_gaps=[],
            minor_gaps=[],
            strengths=[],
            keyword_gaps=[],
            created_at=datetime.now(timezone.utc),
        )
        with pytest.raises(ValidationError):
            GapAnalysisResponse(**base, match_score=1.5)
        with pytest.raises(ValidationError):
            GapAnalysisResponse(**base, match_score=-0.1)

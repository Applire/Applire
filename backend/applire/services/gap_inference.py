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

# Prompt version: N/A — pure Python, no LLM calls
# Used by: services/gap.py and services/interview/coverage_judge.py → the EXPERIENCE FACTS
#   block of the gap classifier prompt (prompts/gap_analysis.py)
#
# Founder ruling SF-3 (2026-11-28, issue 859; ADR-062 clause 3): only facts remain. This
# module computes durations from the profile's dates and nothing else:
#   * total years of experience (the de-overlapped union of work, projects, volunteering —
#     ADR-044 / US172),
#   * the length of each position,
#   * the posting's seniority threshold in years and whether the total meets it.
# It no longer judges a requirement. Withdrawn: the substring skill match that labelled a
# requirement "matched (direct)" (a skill "R" matched "Stakeholder Management", "JavaScript"
# matched "Java"), the token-overlap "inferred_b" reasons (a requirement's word inside a
# 4-year role's text "suggests domain familiarity") and the DACH keyword signal. Which
# requirement a fact bears on, and whether the profile states a competence, is the
# classifier's judgement; code may only lower a verdict afterwards.

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass
class PositionDuration:
    """How long one dated profile entry lasted — a fact, not evidence of what was done."""

    position: str
    years: float
    kind: str = "work"  # work | project | volunteer


@dataclass
class ExperienceFacts:
    """Durations computed from the profile's dates, handed to the gap classifier."""

    total_experience_years: float = 0.0
    positions: list[PositionDuration] = field(default_factory=list)
    seniority_level: str | None = None
    seniority_threshold_years: float | None = None
    seniority_threshold_met: bool | None = None

    def as_prompt_dict(self) -> dict[str, Any]:
        positions: list[dict[str, Any]] = []
        for p in self.positions:
            item: dict[str, Any] = {"position": p.position, "years": p.years}
            if p.kind != "work":
                item["kind"] = p.kind
            positions.append(item)
        return {
            "total_experience_years": self.total_experience_years,
            "positions": positions,
            "seniority": {
                "posting_level": self.seniority_level,
                "threshold_years": self.seniority_threshold_years,
                "met": self.seniority_threshold_met,
            },
        }


def experience_facts(job_analysis: dict, profile: dict) -> ExperienceFacts:
    """The EXPERIENCE FACTS for one (posting, profile) pair. Pure; tolerant of gaps."""
    job_analysis = job_analysis if isinstance(job_analysis, dict) else {}
    profile = profile if isinstance(profile, dict) else {}
    work = _entries(profile, "work_experience")
    projects = _entries(profile, "projects")
    volunteering = _entries(profile, "volunteer_activities")

    total = round(_total_experience_years(work + projects + volunteering), 1)

    positions: list[PositionDuration] = []
    for kind, entries in (("work", work), ("project", projects), ("volunteer", volunteering)):
        for entry in entries:
            start = _parse_date(entry.get("start_date"))
            end = _parse_date(entry.get("end_date")) if entry.get("end_date") else date.today()
            if start is None or end is None or end < start:
                continue  # no computable duration: no fact
            positions.append(
                PositionDuration(position=_position_label(entry), years=round(_tenure_years(entry), 1), kind=kind)
            )

    level = str(job_analysis.get("seniority_level") or "").strip()
    threshold = _seniority_threshold(level)
    return ExperienceFacts(
        total_experience_years=total,
        positions=positions,
        # Only a word of code's own table reaches the unfenced facts block: the
        # posting's string is posting text and stays inside the fenced JOB
        # ANALYSIS block (ADR-084, SF-UNTRUSTED.2).
        seniority_level=_seniority_key(level),
        seniority_threshold_years=threshold,
        seniority_threshold_met=(total >= threshold) if threshold is not None else None,
    )


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _entries(profile: dict, key: str) -> list[dict]:
    return [e for e in (profile.get(key) or []) if isinstance(e, dict)]


def _position_label(entry: dict) -> str:
    title = entry.get("role") or entry.get("name") or entry.get("title") or "entry"
    org = entry.get("company") or entry.get("organization")
    return f"{title} @ {org}" if org else str(title)


def _parse_date(value: str | None) -> date | None:
    """Parse YYYY-MM, YYYY, or ISO date strings into a date object."""
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            return datetime.strptime(str(value), fmt).date()
        except ValueError:
            continue
    return None


def _tenure_years(entry: dict) -> float:
    """Return the duration of a dated entry in years. Treats a missing end_date as today;
    an end_date that does not parse gives no duration (0.0), never a guessed one."""
    start = _parse_date(entry.get("start_date"))
    if start is None:
        return 0.0
    end_raw = entry.get("end_date")
    end = _parse_date(end_raw) if end_raw else date.today()
    if end is None:
        return 0.0
    delta_days = (end - start).days
    return max(0.0, delta_days / 365.25)


def _total_experience_years(entries: list[dict]) -> float:
    """Total experience as the de-overlapped union of all entry date-spans
    (jobs, projects, volunteering). Concurrent spans are NOT double-counted."""
    spans = []
    for e in entries:
        start = _parse_date(e.get("start_date"))
        if start is None:
            continue
        end_raw = e.get("end_date")
        end = _parse_date(end_raw) if end_raw else date.today()
        if end is None or end < start:
            continue
        spans.append((start, end))
    if not spans:
        return 0.0
    spans.sort()
    merged_days = 0
    cur_start, cur_end = spans[0]
    for s, e in spans[1:]:
        if s <= cur_end:
            cur_end = max(cur_end, e)
        else:
            merged_days += (cur_end - cur_start).days
            cur_start, cur_end = s, e
    merged_days += (cur_end - cur_start).days
    return max(0.0, merged_days / 365.25)


_SENIORITY_THRESHOLDS: dict[str, float] = {
    "junior": 0.0,
    "entry": 0.0,
    "mid": 3.0,
    "intermediate": 3.0,
    "senior": 5.0,
    "lead": 8.0,
    "principal": 8.0,
    "staff": 8.0,
    "director": 10.0,
    "vp": 10.0,
    "head": 10.0,
}


def _seniority_key(seniority_level: str) -> str | None:
    """The table key the posting's level matches, or None — a closed vocabulary."""
    level = (seniority_level or "").lower()
    for key in _SENIORITY_THRESHOLDS:
        if key in level:
            return key
    return None


def _seniority_threshold(seniority_level: str) -> float | None:
    """Years the posting's seniority level stands for, or None for a level the table
    does not know (never a guessed bar)."""
    level = (seniority_level or "").lower()
    for key, threshold in _SENIORITY_THRESHOLDS.items():
        if key in level:
            return threshold
    return None


def _seniority_threshold_met(seniority_level: str, total_years: float) -> bool:
    """True if candidate's total experience meets the JD's seniority level threshold."""
    threshold = _seniority_threshold(seniority_level)
    return threshold is not None and total_years >= threshold

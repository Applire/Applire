# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""DH-1b (founder ruling DH-1, 2026-11-25, "reviewer tags, truth holds"; built as a
separate call on the main session's DH-1b instruction): sort the final review's OPEN
findings into truth | coverage | form.

Why a separate call and not a field on the reviewer: a ``class`` field inside the
terminal reviewer's schema made that reviewer stricter — on four CVs the delivery had
approved, blocking verdicts went from 1/20 to 11/20 (replays of the persisted input,
gpt-5.6-luna, reasoning off). The reviewer's prompt stays byte-identical; this call
only labels what it already found. It never judges a finding right or wrong and never
adds one. Unsure → truth (fails closed), and every failure of the call reads as truth
in ``services/point_class``.
"""
from __future__ import annotations

import json

POINT_CLASS_SYSTEM_PROMPT = """You sort the open findings of a final review of a job-application document into three classes. You do not judge whether a finding is right, you do not add or drop findings, and you do not rewrite them.

- truth: the finding says the document states something the candidate's profile does not back as written — untrue, unbacked, overstated, attributed to the wrong role, or the same claim said twice.
- coverage: the finding says something the profile backs, or the job posting asks for, is missing from the document or not shown clearly enough. A finding that only says that a job-posting term or requirement the profile records is absent or not named in the document is coverage — also when the profile records it in other words or another language.
- form: the finding is about spelling, the written form of a name, shape, length or the size of a list — not about whether a statement is true.

A finding that is about both truth and something else is truth. When you are unsure, answer truth.

Respond ONLY with a valid JSON object — no markdown, no explanations:
{"classes": [{"index": 0, "class": "truth" or "coverage" or "form"}]}
One entry per finding, by its index."""


#: Appended to the truth line when the call carries the profile's record
#: (:func:`render_profile_record`). Measured 2026-11-27 (gate-blockers h/class-measurement):
#: alone it separated coverage-worded truth findings on one model of two; with the record
#: it did on both, with every justified truth point kept.
#: Gate run 1 (MD-SG19, 2026-12-01): two-sided. One-sided ("… that the profile does
#: not record is truth") it pulled a demand to ADD a figure the profile records (CV A12,
#: the OEE rise) to truth without the lookup. Replayed old vs new on the captured class
#: calls (gpt-6-luna@eu, n = 10): A12 advice 0 → 8/10; first-set A10 points 2, 2, 1 →
#: 7, 7, 7/10; truth points kept 109 → 110/110; advice points 95 → 110/110.
_SURFACE_SENTENCE = (
    " A finding that asks to show, move or surface a claim (a certificate, a figure, a "
    "result, a team size, a title) is coverage when the candidate's profile below records "
    "that claim and truth when it does not, however it is worded: look it up."
)
_TRUTH_LINE = "- truth: the finding says the document states something the candidate's profile does not back as written — untrue, unbacked, overstated, attributed to the wrong role, or the same claim said twice."
POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT = POINT_CLASS_SYSTEM_PROMPT.replace(
    _TRUTH_LINE, _TRUTH_LINE + _SURFACE_SENTENCE, 1
)


#: The record block's bound: a profile is a few KB in this form; a larger one is cut at
#: a line boundary and says so.
_RECORD_MAX_CHARS = 12_000


def _txt(v) -> str:
    return " ".join(str(v).split()) if v not in (None, "") else ""


def render_profile_record(profile: dict | None) -> str:
    """What the candidate's profile RECORDS, one item per line: roles (employer, title,
    dates, team size, budget, every responsibility and achievement as stored), projects,
    degrees, certifications, language levels, skills and the stated denials. Data, never
    a judgement; personal details, ids and provenance are left out. ``""`` for no profile."""
    if not isinstance(profile, dict) or not profile:
        return ""
    lines: list[str] = []
    for w in profile.get("work_experience") or []:
        if not isinstance(w, dict):
            continue
        head = f"Role: {_txt(w.get('role'))}, {_txt(w.get('company'))}, {_txt(w.get('start_date'))} to {_txt(w.get('end_date')) or 'present'}"
        if w.get("team_size"):
            head += f"; team size {_txt(w.get('team_size'))}"
        if w.get("budget_managed"):
            head += f"; budget {_txt(w.get('budget_managed'))}"
        lines.append(head)
        lines += [f"  - {_txt(x)}" for x in (w.get("responsibilities") or []) + (w.get("achievements") or []) if _txt(x)]
    for p in profile.get("projects") or []:
        if not isinstance(p, dict):
            continue
        lines.append(f"Project: {_txt(p.get('name'))} ({_txt(p.get('role'))}, {_txt(p.get('start_date'))} to {_txt(p.get('end_date')) or 'present'}): {_txt(p.get('description'))}")
        lines += [f"  - {_txt(x)}" for x in (p.get("responsibilities") or []) + (p.get("achievements") or []) if _txt(x)]
    for e in profile.get("education") or []:
        if isinstance(e, dict):
            lines.append(f"Degree: {_txt(e.get('degree'))} {_txt(e.get('field'))}, {_txt(e.get('institution'))}, {_txt(e.get('start_date'))} to {_txt(e.get('end_date'))}")
    for c in profile.get("certifications") or []:
        if isinstance(c, dict):
            lines.append("Certification: " + ", ".join(x for x in (_txt(c.get("name")), _txt(c.get("issuing_organization")), _txt(c.get("date_obtained"))) if x))
        elif _txt(c):
            lines.append("Certification: " + _txt(c))
    langs = [f"{_txt(x.get('language'))} {_txt(x.get('level'))}".strip() for x in profile.get("languages") or [] if isinstance(x, dict)]
    if langs:
        lines.append("Languages: " + ", ".join(langs))
    skills = [
        _txt(x.get("name")) + (f" ({_txt(x.get('proficiency'))})" if x.get("proficiency") else "")
        for x in profile.get("skills") or [] if isinstance(x, dict) and _txt(x.get("name"))
    ]
    if skills:
        lines.append("Skills: " + ", ".join(skills))
    meta = profile.get("metadata") if isinstance(profile.get("metadata"), dict) else {}
    denied = list(dict.fromkeys(
        _txt(d.get("concept")) for d in (meta.get("denied_concepts") or []) if isinstance(d, dict) and _txt(d.get("concept"))
    ))
    if denied:
        lines.append("The candidate stated they do NOT have: " + "; ".join(denied))
    out, used = [], 0
    for line in lines:
        if used + len(line) + 1 > _RECORD_MAX_CHARS:
            out.append("(… the profile records more; not shown)")
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def point_class_system_prompt(*, with_profile: bool) -> str:
    """The system prompt for a call with (or without) the profile's record."""
    return POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT if with_profile else POINT_CLASS_SYSTEM_PROMPT


def build_point_class_prompt(findings: list[str], document: dict | None, profile: dict | None = None) -> str:
    """The findings as the reviewer wrote them, by index, after the document they
    point at (as delivered) and — when given — what the candidate's profile records."""
    parts = []
    if document:
        parts.append(
            "DOCUMENT (as delivered — the findings point at sentences in it):\n"
            + json.dumps(document, ensure_ascii=False, indent=1, default=str)
        )
    record = render_profile_record(profile)
    if record:
        parts.append(
            "CANDIDATE'S PROFILE (what it records: roles, figures, team sizes, certifications, "
            "degrees, languages, skills):\n" + record
        )
    parts.append("FINDINGS:\n" + "\n".join(f"[{i}] {t}" for i, t in enumerate(findings)))
    return "\n\n".join(parts)

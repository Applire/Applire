# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the person stands with a job, and the conversation that closes the gaps."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel

from .llm import LLM, Call
from .models import Job, Match, Profile, Question, Requirement, Source, Verdict, VerdictStatus
from .prompts import LANGUAGE_NAMES, prompt
from .record import Patch, record_text, sources_text


class VerdictOut(BaseModel):
    requirement: str
    status: VerdictStatus
    facts: list[str]
    note: str


class QuestionOut(BaseModel):
    kind: Literal["gap", "detail", "practical"]
    text: str
    requirements: list[str]
    starters: list[str]


class MatchOut(BaseModel):
    verdicts: list[VerdictOut]
    summary: str
    questions: list[QuestionOut]
    why: str = ""


class AnswerOut(Patch):
    heard: str
    verdicts: list[VerdictOut] = []
    follow_up: str = ""


def job_text(job: Job) -> str:
    def requirement(r: Requirement) -> str:
        words = f" [ad's terms: {', '.join(r.keywords)}]" if r.keywords else ""
        return f"  {r.id} ({'must' if r.must else 'plus'}): {r.text}{words}"

    return "\n".join(
        [
            f"{job.title} at {job.client or job.company}, {job.location}"
            + (f" (reference number: {job.reference})" if job.reference else ""),
            *(
                [f"The ad was placed by {job.company}, a recruiter, who is not the employer."]
                if job.client
                else []
            ),
            f"What it is really about: {job.essence}",
            "Requirements, most decisive first:",
            *map(requirement, job.requirements),
        ]
    )


def verdicts_text(match: Match) -> str:
    return "\n".join(
        f"  {v.requirement}: {v.status}; shown by {', '.join(v.facts) or 'nothing'}. {v.note}"
        for v in match.verdicts
    )


async def assess(
    llm: LLM,
    profile: Profile,
    job: Job,
    ui: str,
    on_partial: Callable[[dict[str, Any]], None] | None = None,
) -> Match:
    out = await llm.ask(
        Call(
            task="match",
            system=prompt("match", ui_language=LANGUAGE_NAMES[ui]),
            user=f"<record>\n{record_text(profile)}\n</record>\n\n<job>\n{job_text(job)}\n</job>",
            schema=MatchOut,
            effort="medium",
            max_tokens=16_000,
        ),
        MatchOut,
        on_partial,
    )
    match = Match(summary=out.summary)
    known = known_ids(profile)
    wanted = {r.id for r in job.requirements}
    match.verdicts = [_verdict(v, known) for v in out.verdicts if v.requirement in wanted]
    seen = {v.requirement for v in match.verdicts}
    match.verdicts += [Verdict(requirement=r.id) for r in job.requirements if r.id not in seen]
    questions = [
        Question(
            id="",
            kind=q.kind,
            text=q.text,
            requirements=[r for r in q.requirements if r in wanted],
            starters=q.starters[:3],
        )
        for q in out.questions[:5]
    ]
    questions.append(
        Question(id="", kind="motivation", text=out.why.strip(), starters=job.hooks[:5])
    )
    if job.asks_salary or job.asks_start:
        questions.append(Question(id="", kind="terms", text=""))
    for number, question in enumerate(questions, start=1):
        question.id = f"a{number}"
    match.questions = questions
    return match


def known_ids(profile: Profile) -> set[str]:
    return {
        *profile.facts(),
        *(s.id for s in profile.skills),
        *(s.id for s in profile.languages),
        *(c.id for c in profile.certificates),
        *(s.id for s in profile.stations),
    }


def _verdict(out: VerdictOut, known: set[str], refs: dict[str, str] | None = None) -> Verdict:
    facts = [(refs or {}).get(f, f) for f in out.facts]
    facts = [f for f in dict.fromkeys(facts) if f in known]
    status = out.status
    if status in ("yes", "partly") and not facts:
        status = "open"  # nothing to show means nothing shown
    return Verdict(requirement=out.requirement, status=status, facts=facts, note=out.note)


async def listen(
    llm: LLM, profile: Profile, job: Job, question: Question, answer: Source, ui: str
) -> AnswerOut:
    language = LANGUAGE_NAMES[ui]
    return await llm.ask(
        Call(
            task="answer",
            system=prompt(
                "answer", absorb=prompt("absorb", ui_language=language), ui_language=language
            ),
            user=(
                f"<record>\n{record_text(profile)}\n</record>\n\n<job>\n{job_text(job)}\n</job>\n\n"
                f'<question requirements="{", ".join(question.requirements)}">\n{question.text}\n'
                f"</question>\n\n{sources_text([answer])}"
            ),
            schema=AnswerOut,
            effort="low",
            max_tokens=12_000,
        ),
        AnswerOut,
    )


def update_verdicts(
    match: Match, out: list[VerdictOut], profile: Profile, refs: dict[str, str]
) -> None:
    known = known_ids(profile)
    fresh = {v.requirement: _verdict(v, known, refs) for v in out}
    match.verdicts = [fresh.get(v.requirement, v) for v in match.verdicts]


def rule_out(match: Match, question: Question) -> None:
    for verdict in match.verdicts:
        if verdict.requirement in question.requirements and verdict.status == "open":
            verdict.status = "no"

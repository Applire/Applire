# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading a job ad, and marking in its own text what matters."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel

from .llm import LLM, Call
from .models import Job, JobContact, Requirement
from .prompts import LANGUAGE_NAMES, prompt


class RequirementOut(BaseModel):
    label: str
    text: str
    quote: str
    must: bool
    keywords: list[str]


class Passage(BaseModel):
    first: int
    last: int


class JobOut(BaseModel):
    ad: list[Passage]  # comes first, so that everything after it is read from the ad alone
    title: str
    company: str
    client: str
    company_address: str
    website: str
    location: str
    language: Literal["de", "en"]
    formal: bool
    reference: str
    contact: JobContact
    essence: str
    requirements: list[RequirementOut]
    hooks: list[str]
    papers: str = ""
    asks_salary: bool
    asks_start: bool


# Nobody finds anyone by these, and nobody is missing them.
_EVERYDAY = {
    "analyse", "analytics", "architecture", "architektur", "business", "change", "data", "daten",
    "digital", "erfahrung", "experience", "innovation", "kommunikation", "communication",
    "leadership", "organisation", "organization", "prozesse", "processes", "projects", "projekte",
    "quality", "qualität", "roadmap", "strategie", "strategy", "team", "technology", "transformation",
}  # fmt: skip


def search_terms(words: list[str]) -> list[str]:
    """Without the words that stand in every CV. Models list them however often they are told."""
    return [x for x in words if x.strip().casefold() not in _EVERYDAY]


async def read_ad(
    llm: LLM, text: str, ui: str, on_partial: Callable[[dict[str, Any]], None] | None = None
) -> tuple[Job, str]:
    """What the ad says, and the ad itself without the page it was found on."""
    numbered = "\n".join(f"{n}| {x}" if x else "" for n, x in enumerate(text.splitlines(), 1))
    out = await llm.ask(
        Call(
            task="job",
            system=prompt("job", ui_language=LANGUAGE_NAMES[ui]),
            user=f"<page>\n{numbered}\n</page>",
            schema=JobOut,
            effort="low",
            max_tokens=12_000,
        ),
        JobOut,
        on_partial,
    )
    job = Job.model_validate(out.model_dump(exclude={"ad", "requirements"}))
    job.website = re.sub(r"^https?://", "", job.website.strip()).split("/")[0]
    quotes = [re.sub(r"(?m)^\s*\d+\| ?", "", r.quote) for r in out.requirements]
    ad = cut(text, [p.model_dump() for p in out.ad])
    if sum(bool(locate(q, ad)) for q in quotes) < sum(bool(locate(q, text)) for q in quotes) * 0.7:
        ad = text  # what matters lies outside, so the cut was wrong
    job.requirements = [
        Requirement(
            id=f"r{n}",
            **{
                **r.model_dump(),
                "quote": locate(quote, ad),
                "keywords": search_terms(r.keywords),
            },
        )
        for n, (r, quote) in enumerate(zip(out.requirements, quotes, strict=True), start=1)
    ]
    return job, ad


def cut(text: str, passages: list[dict[str, Any]]) -> str:
    """The lines that belong to the ad, word for word. All of them if that leaves next to nothing."""
    lines = text.splitlines()
    wanted = {
        n
        for p in passages
        if isinstance(p.get("first"), int) and isinstance(p.get("last"), int)
        for n in range(max(1, p["first"]), min(len(lines), p["last"]) + 1)
    }
    kept: list[str] = []
    last = ""
    for n, line in enumerate(lines, 1):
        if n in wanted and line and line == last:
            continue  # a name under its own picture
        if n in wanted:
            kept.append(line)
            last = line or last
        elif kept and kept[-1]:
            kept.append("")
    found = "\n".join(kept).strip()
    return found if len(found) > 200 else text


def locate(quote: str, text: str) -> str:
    """The quote exactly as the ad has it, so that it can be marked there. Empty if it is not there."""
    words = re.findall(r"\w+", quote)
    if not words:
        return ""
    pattern = r"[\W_]*".join(map(re.escape, words))
    match = re.search(pattern, text, re.IGNORECASE)
    if match:
        return match.group(0)
    if len(words) > 6:  # the ending is what models get wrong
        return locate(" ".join(words[: len(words) * 2 // 3]), text)
    return ""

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


class JobOut(BaseModel):
    title: str
    company: str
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
    asks_salary: bool
    asks_start: bool


async def read_ad(
    llm: LLM, text: str, ui: str, on_partial: Callable[[dict[str, Any]], None] | None = None
) -> Job:
    out = await llm.ask(
        Call(
            task="job",
            system=prompt("job", ui_language=LANGUAGE_NAMES[ui]),
            user=f"<ad>\n{text}\n</ad>",
            schema=JobOut,
            effort="low",
            max_tokens=12_000,
        ),
        JobOut,
        on_partial,
    )
    job = Job.model_validate(out.model_dump(exclude={"requirements"}))
    job.website = re.sub(r"^https?://", "", job.website.strip()).split("/")[0]
    job.requirements = [
        Requirement(id=f"r{n}", **{**r.model_dump(), "quote": locate(r.quote, text)})
        for n, r in enumerate(out.requirements, start=1)
    ]
    return job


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

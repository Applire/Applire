# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reads the finished PDF the way applicant tracking software does, and reports what arrives."""

from __future__ import annotations

from typing import Literal

import pypdfium2 as pdfium
from pydantic import BaseModel

from .check import bare as _bare
from .check import mentions
from .models import CV, Job, Letter, Profile
from .record import shown_text
from .write import lines_of, on_page

# In the CV; in the record, but not in the CV; nowhere.
Standing = Literal["found", "could", "lacking"]


class Term(BaseModel):
    word: str
    state: Standing


class Report(BaseModel):
    readable: bool
    problems: list[str]
    terms: list[Term]
    other_language: bool = False  # the ad's words then have little chance to be found
    own: int = 0  # lines the person wrote, which nobody has checked


def text_of(pdf: bytes) -> str:
    document = pdfium.PdfDocument(pdf)
    try:
        return "\n".join(page.get_textpage().get_text_bounded() for page in document)
    finally:
        document.close()


def inspect(pdf: bytes, doc: CV | Letter, profile: Profile, job: Job) -> Report:
    text = text_of(pdf)
    bare = _bare(text)
    problems = [
        name
        for name, value in (
            ("name", profile.contact.name),
            ("email", profile.contact.email),
            ("phone", profile.contact.phone),
        )
        if value and _bare(value) not in bare
    ]
    lost = [line.id for line in on_page(doc, profile) if _bare(line.text) not in bare]
    if lost:
        problems.append("text")
    if isinstance(doc, CV):
        missing = [k for k in ("name", "email", "phone") if not getattr(profile.contact, k)]
        problems += [f"no_{k}" for k in missing]
    record = shown_text(profile)
    terms: dict[str, Term] = {}
    for requirement in job.requirements:
        for word in requirement.keywords:
            key = _bare(word)
            if key and key not in terms:
                state: Standing = (
                    "found"
                    if mentions(text, word)
                    else "could"
                    if mentions(record, word)
                    else "lacking"
                )
                terms[key] = Term(word=word, state=state)
    skills = doc.skills if isinstance(doc, CV) else []
    own = sum(x.by == "user" for x in [*lines_of(doc), *skills])
    return Report(
        readable=not problems,
        problems=problems,
        terms=list(terms.values()),
        other_language=doc.language != job.language,
        own=own,
    )

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reads the finished PDF the way applicant tracking software does, and reports what arrives."""

from __future__ import annotations

import re
from typing import Literal

import pypdfium2 as pdfium
from pydantic import BaseModel

from .models import CV, Job, Letter, Profile
from .record import shown_text
from .write import lines_of

# In the CV; in the record, but not in the CV; nowhere.
Standing = Literal["found", "could", "lacking"]


class Term(BaseModel):
    word: str
    state: Standing


class Report(BaseModel):
    readable: bool
    problems: list[str]
    terms: list[Term]
    own: int = 0  # lines the person wrote, which nobody has checked


def text_of(pdf: bytes) -> str:
    document = pdfium.PdfDocument(pdf)
    try:
        return "\n".join(page.get_textpage().get_text_bounded() for page in document)
    finally:
        document.close()


def _bare(text: str) -> str:
    """Without spaces, hyphens and case, so that a word broken at a line end still counts."""
    return re.sub(r"[\W_]+", "", text.replace("\ufffe", "").casefold())


def _stem(word: str) -> str:
    return _bare(word)[: max(5, len(_bare(word)) - 2)]


def inspect(pdf: bytes, doc: CV | Letter, profile: Profile, job: Job) -> Report:
    bare = _bare(text_of(pdf))
    problems = [
        name
        for name, value in (
            ("name", profile.contact.name),
            ("email", profile.contact.email),
            ("phone", profile.contact.phone),
        )
        if value and _bare(value) not in bare
    ]
    lost = [line.id for line in lines_of(doc) if _bare(line.text) not in bare]
    if lost:
        problems.append("text")
    if isinstance(doc, CV):
        missing = [k for k in ("name", "email", "phone") if not getattr(profile.contact, k)]
        problems += [f"no_{k}" for k in missing]
    record = _bare(shown_text(profile))
    terms: dict[str, Term] = {}
    for requirement in job.requirements:
        for word in requirement.keywords:
            key = _bare(word)
            if key and key not in terms:
                found = key in bare or all(_stem(w) in bare for w in word.split() if len(w) > 2)
                state: Standing = "found" if found else "could" if key in record else "lacking"
                terms[key] = Term(word=word, state=state)
    skills = doc.skills if isinstance(doc, CV) else []
    own = sum(x.by == "user" for x in [*lines_of(doc), *skills])
    return Report(readable=not problems, problems=problems, terms=list(terms.values()), own=own)

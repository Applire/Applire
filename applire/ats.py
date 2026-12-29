# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reads the finished PDF the way applicant tracking software does, and reports what arrives.

Such software cuts a CV into fields: who, which job, at whom, from when to when. It can only do
that if the parts of a station stand side by side in the text of the file, whatever the page looks
like. That is what is checked here. It is no promise about the software of any one employer.
"""

from __future__ import annotations

from itertools import permutations
from typing import Literal

import pypdfium2 as pdfium
from pydantic import BaseModel

from .check import alternatives, mentions
from .check import bare as _bare
from .models import CV, Job, Letter, Match, Profile
from .record import shown_text
from .render import cv_data
from .write import lines_of, on_page

# In the CV; in the record, but not in the CV; what it stands for is there under another name; nowhere.
Standing = Literal["found", "could", "met", "lacking"]


class Term(BaseModel):
    word: str
    state: Standing


class Entry(BaseModel):
    """One station as the fields it is cut into."""

    title: str
    place: str
    dates: str
    whole: bool  # its parts arrive together


class Report(BaseModel):
    readable: bool
    problems: list[str]
    entries: list[Entry]
    terms: list[Term]
    other_language: bool = False  # the ad's words then have little chance to be found
    own: int = 0  # lines the person wrote, which nobody has checked


def text_of(pdf: bytes) -> str:
    document = pdfium.PdfDocument(pdf)
    try:
        return "\n".join(page.get_textpage().get_text_bounded() for page in document)
    finally:
        document.close()


def entries_of(bare: str, cv: CV, profile: Profile) -> list[Entry]:
    """The stations, and whether title, employer and dates are found side by side in the text."""
    found = []
    for section in cv_data(cv, profile)["sections"]:
        for entry in section["entries"]:
            parts = [_bare(entry[k]) for k in ("title", "place", "dates") if entry[k]]
            whole = any("".join(order) in bare for order in permutations(parts))
            found.append(Entry(**{k: entry[k] for k in ("title", "place", "dates")}, whole=whole))
    return found


def inspect(pdf: bytes, doc: CV | Letter, profile: Profile, job: Job, match: Match) -> Report:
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
    entries: list[Entry] = []
    if isinstance(doc, CV):
        entries = entries_of(bare, doc, profile)
        first = next((x for x in text.splitlines() if x.strip()), "")
        if "name" not in problems and _bare(first) != _bare(profile.contact.name):
            problems.append("name")  # whatever shares its line is taken for a part of it
        if not all(x.whole for x in entries):
            problems.append("station")
        missing = [k for k in ("name", "email", "phone") if not getattr(profile.contact, k)]
        jobs = (profile.station(s.station) for s in doc.stations)
        if any(s.kind == "work" and not (s.start or s.end) for s in jobs if s):
            missing.append("dates")  # years of experience are added up from these
        problems += [f"no_{k}" for k in missing]
    record = shown_text(profile)
    terms: dict[str, Term] = {}
    met = {v.requirement for v in match.verdicts if v.status == "yes"}

    def says(where: str, term: str) -> bool:
        return any(mentions(where, x) for x in alternatives(term))

    for requirement in job.requirements:
        for word in requirement.keywords:
            key = _bare(word)
            if key and key not in terms:
                state: Standing = (
                    "found"
                    if says(text, word)
                    else "could"
                    if says(record, word)
                    else "met"
                    if requirement.id in met
                    else "lacking"
                )
                terms[key] = Term(word=word, state=state)
    skills = doc.skills if isinstance(doc, CV) else []
    own = sum(x.by == "user" for x in [*lines_of(doc), *skills])
    return Report(
        readable=not problems,
        problems=problems,
        entries=entries,
        terms=list(terms.values()),
        other_language=doc.language != job.language,
        own=own,
    )

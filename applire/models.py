# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The domain in one file: a person's profile, a job, and the documents made from both.

Everything Applire claims about a person is a `Fact` with `Evidence`. Documents never
carry free-floating statements: each `Line` names the facts it rests on. That single
relation is what makes a document checkable, explainable and safe to defend in an
interview.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- Profile -----------------------------------------------------------------------


class Evidence(BaseModel):
    source: str
    quote: str


class Fact(BaseModel):
    id: str
    text: str
    evidence: list[Evidence] = []


StationKind = Literal["work", "education", "project", "volunteer", "other"]


class Station(BaseModel):
    """Anything with a place and a time: a job, a degree, a project."""

    id: str
    kind: StationKind = "work"
    title: str = ""
    aliases: list[str] = []
    organisation: str = ""
    location: str = ""
    start: str = ""  # "2019-04", "2019" or ""
    end: str = ""  # as start, or "now"
    context: str = ""
    facts: list[Fact] = []


class Skill(BaseModel):
    id: str
    name: str
    group: str = ""
    evidence: list[Evidence] = []


class LanguageSkill(BaseModel):
    id: str
    name: str
    level: str = ""
    evidence: list[Evidence] = []


class Certificate(BaseModel):
    id: str
    name: str
    issuer: str = ""
    date: str = ""
    evidence: list[Evidence] = []


class Limit(BaseModel):
    """Something the person said they cannot or have not done. Never claimed, never asked again."""

    id: str
    text: str
    source: str = ""


class ConflictOption(BaseModel):
    value: str
    source: str = ""


class Twin(BaseModel):
    """Two facts that become one if the person says yes. `text` is a proposal for both together."""

    gone: str
    kept: str
    text: str = ""


class Conflict(BaseModel):
    """Two sources disagree. Only the person can settle it, with one tap."""

    id: str
    target: str
    # "same": is `target` the same work as the entry whose id is the value of an option?
    field: Literal[
        "start", "end", "title", "organisation", "location", "text", "level", "date", "same"
    ]
    question: str
    options: list[ConflictOption]
    text: str = ""  # for "same": how both together could be worded
    twins: list[Twin] = []  # for "same": what else becomes one with it


class Contact(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    street: str = ""
    city: str = ""
    links: list[str] = []
    birth_date: str = ""
    birth_place: str = ""
    nationality: str = ""


class Removed(BaseModel):
    """What the person took out. The next old CV must not bring it back."""

    id: str
    text: str


class Profile(BaseModel):
    contact: Contact = Contact()
    stations: list[Station] = []
    general: list[Fact] = []
    skills: list[Skill] = []
    languages: list[LanguageSkill] = []
    certificates: list[Certificate] = []
    limits: list[Limit] = []
    conflicts: list[Conflict] = []
    removed: list[Removed] = []
    merged: dict[str, str] = {}  # facts that became part of another one; documents still cite them
    apart: list[list[str]] = []  # pairs the person said are two things; never asked again
    # Stations whose title the person settled, with what they turned down. Old files cannot reopen it.
    titled: dict[str, list[str]] = {}
    next_id: int = 1

    def new_id(self, prefix: str) -> str:
        value = f"{prefix}{self.next_id}"
        self.next_id += 1
        return value

    def station(self, station_id: str) -> Station | None:
        return next((s for s in self.stations if s.id == station_id), None)

    def facts(self) -> dict[str, tuple[Fact, Station | None]]:
        """Every fact by id, with the station it belongs to."""
        found: dict[str, tuple[Fact, Station | None]] = {f.id: (f, None) for f in self.general}
        for station in self.stations:
            found.update({f.id: (f, station) for f in station.facts})
        return found | {old: found[new] for old, new in self.merged.items() if new in found}

    @property
    def is_empty(self) -> bool:
        return not (self.stations or self.general or self.skills)


# --- Job -----------------------------------------------------------------------------


class Requirement(BaseModel):
    id: str
    label: str
    text: str
    quote: str = ""
    must: bool = True
    keywords: list[str] = []


class JobContact(BaseModel):
    name: str = ""
    salutation: Literal["Frau", "Herr", ""] = ""
    email: str = ""


class Job(BaseModel):
    title: str = ""
    company: str = ""
    client: str = ""  # who the job is with, if the company is only the recruiter
    company_address: str = ""
    recipient: str = ""  # who the letter goes to in the person's own words, line by line
    website: str = ""
    location: str = ""
    language: Literal["de", "en"] = "de"
    formal: bool = True
    reference: str = ""
    contact: JobContact = JobContact()
    essence: str = ""
    requirements: list[Requirement] = []
    hooks: list[str] = []
    papers: str = ""  # which documents they want, and which they say they do not need
    asks_salary: bool = False
    asks_start: bool = False


# --- Match and conversation ------------------------------------------------------------

VerdictStatus = Literal["yes", "partly", "open", "no"]


class Verdict(BaseModel):
    requirement: str
    status: VerdictStatus = "open"
    facts: list[str] = []
    note: str = ""


class Question(BaseModel):
    id: str
    kind: Literal["gap", "detail", "practical", "motivation", "terms"] = "gap"
    text: str
    requirements: list[str] = []
    starters: list[str] = []
    state: Literal["open", "working", "answered", "no", "skipped", "failed"] = "open"
    answer: str = ""
    heard: str = ""
    noted: str = ""  # what an agent passed on, waiting for the person to confirm it
    via: str = ""  # the agent's name


class Match(BaseModel):
    summary: str = ""
    verdicts: list[Verdict] = []
    questions: list[Question] = []

    def verdict(self, requirement_id: str) -> Verdict | None:
        return next((v for v in self.verdicts if v.requirement == requirement_id), None)


# --- Documents -----------------------------------------------------------------------


class Line(BaseModel):
    """One statement on paper and the facts it rests on."""

    id: str
    text: str
    facts: list[str] = []
    weight: int = 2  # 3 = decisive for this job, 1 = first to go when space is short
    by: Literal["ai", "user"] = "ai"


class CVStation(BaseModel):
    station: str
    title: str = ""
    lines: list[Line] = []


class SkillGroup(BaseModel):
    """Skills are claims as well: whoever reads "SAP" will ask about SAP."""

    id: str
    label: str
    items: list[str]
    facts: list[str] = []
    by: Literal["ai", "user"] = "ai"


class CV(BaseModel):
    language: Literal["de", "en"] = "de"
    angle: str = ""
    headline: Line
    summary: Line
    stations: list[CVStation] = []
    skills: list[SkillGroup] = []
    languages: list[LanguageSkill] = []
    certificates: list[Certificate] = []
    skills_first: bool = False
    pages: int = 0  # at most, if the person asked for it


class Letter(BaseModel):
    language: Literal["de", "en"] = "de"
    subject: Line
    salutation: Line
    paragraphs: list[Line] = []
    closing: str = ""


class Style(BaseModel):
    template: Literal["klar", "kante", "seite", "satz"] = "klar"
    accent: str = "#2b2f36"
    palette: list[str] = []
    font: Literal["sans", "plex", "serif", ""] = ""
    photo: bool = True


Status = Literal["draft", "sent", "talk", "offer", "closed"]


class Wish(BaseModel):
    """What the person asked to have changed, and what they were told came of it."""

    doc: Literal["cv", "letter"]
    wish: str
    line: str = ""
    via: str = ""
    reply: str = ""


class Application(BaseModel):
    id: str
    person: str
    status: Status = "draft"
    job: Job = Job()
    job_text: str = ""
    url: str = ""
    language: Literal["de", "en", ""] = ""  # overrides the job's language
    match: Match = Match()
    motivation: str = ""
    terms: str = ""
    cv: CV | None = None
    letter: Letter | None = None
    style: Style = Style()
    attachments: list[str] = []
    wishes: list[Wish] = []  # the latest, so that "yes, since May" can be understood
    note: str = ""
    task: str = ""
    problem: str = ""  # why the ad could not be read, as a code the interface can explain
    created: str = Field(default_factory=now)
    updated: str = Field(default_factory=now)
    sent: str = ""

    @property
    def lang(self) -> Literal["de", "en"]:
        return self.language or self.job.language


class Source(BaseModel):
    """A file the person gave us or an answer they typed. Its text is what quotes are checked against."""

    id: str
    person: str
    kind: Literal["file", "answer", "note"] = "file"
    name: str = ""
    text: str = ""
    via: str = ""  # the agent who passed it on; the person has confirmed it
    created: str = Field(default_factory=now)


class Agent(BaseModel):
    """Another program that works for one person. It carries their words; it is never the source."""

    id: str
    person: str
    name: str
    created: str = Field(default_factory=now)
    used: str = ""


class Values(BaseModel, extra="forbid"):
    """What an entry is to say. Which of these fit depends on what kind of entry it is."""

    text: str = ""
    name: str = ""
    title: str = ""
    organisation: str = ""
    location: str = ""
    start: str = ""
    end: str = ""
    issuer: str = ""
    date: str = ""
    level: str = ""


class Shown(BaseModel):
    """An entry as the person sees it in a suggestion."""

    text: str
    start: str = ""
    end: str = ""
    lines: list[str] = []


class Suggestion(BaseModel):
    """A correction an agent has prepared. It is not in the profile, and only the person can put it there.

    `before` and `after` are what they are shown. If the profile has changed meanwhile so that this
    is no longer what would happen, the suggestion is void.
    """

    id: str
    change: Literal["reword", "merge", "remove", "add"]
    entries: list[str] = []  # merge: the first one stays. add: the station it belongs to, if any
    kind: Literal["fact", "skill", "language", "certificate"] = "fact"  # of what is added
    values: Values = Values()
    words: str  # what the person said
    via: str  # the agent
    place: str = ""
    before: list[Shown] = []
    after: list[Shown] = []
    own: list[str] = []  # words in `after` that are the agent's, neither known nor said


class Person(BaseModel):
    id: str
    name: str = ""
    profile: Profile = Profile()
    suggestions: list[Suggestion] = []
    declined: list[Suggestion] = []  # so that nobody asks again
    has_photo: bool = False
    task: str = ""
    created: str = Field(default_factory=now)
    updated: str = Field(default_factory=now)

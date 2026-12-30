# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writing the documents: one author, one critical last reader, and a program that counts.

Write, examine, correct once, examine again. A line that still says more than its facts is
replaced by the plain fact or removed. The person never has to clean up after the model.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from .check import (
    Remark,
    Statement,
    Yardstick,
    alternatives,
    bare,
    examine,
    mentions,
    numbers,
    rank,
    repeated,
    unknown_terms,
)
from .llm import LLM, Call
from .models import (
    CV,
    Certificate,
    CVStation,
    Job,
    LanguageSkill,
    Letter,
    Line,
    Match,
    Profile,
    Question,
    Skill,
    SkillGroup,
    Station,
)
from .prompts import LANGUAGE_NAMES, prompt
from .record import career_months, in_order, months, record_text, shown_text
from .talk import job_text, known_ids, verdicts_text

log = logging.getLogger("applire")
Partial = Callable[[dict[str, Any]], None]
Doc = CV | Letter


@dataclass(frozen=True)
class Brief:
    """Everything a writer needs to know."""

    profile: Profile
    job: Job
    match: Match
    language: Literal["de", "en"]
    ui: str
    motivation: str = ""
    terms: str = ""
    told: str = ""
    ad: str = ""
    core: str = ""  # what the job will be judged by, in the words of the letter's writer
    bridge: str = ""  # what the letter is to be built on, in the words of its writer

    @property
    def style(self) -> str:
        return prompt(f"style_{self.language}")

    def dossier(self) -> str:
        asked = next(
            (q.text for q in self.match.questions if q.kind == "motivation" and q.text), ""
        )
        wishes = self.motivation or "(the person said nothing about this)"
        if asked and self.motivation:
            wishes = f"Q: {asked}\nA: {self.motivation}"
        terms = f"\n\n<terms>\n{self.terms}\n</terms>" if self.terms else ""
        return (
            f"<record>\n{record_text(self.profile)}\n</record>\n\n"
            f"<ad>\n{self.ad}\n</ad>\n\n<job>\n{job_text(self.job)}\n</job>\n\n"
            f"<fit>\n{self.match.summary}\n{verdicts_text(self.match)}\n</fit>\n\n"
            f"<answers>\n{self.answers()}\n</answers>\n\n"
            f"<motivation>\n{wishes}\n</motivation>{terms}"
        )

    def answers(self) -> str:
        """What the person was asked for this very job, with the facts it became."""
        facts = self.profile.facts()
        rows = [
            f"Q: {q.text}\nA: {q.answer}\n   in the record: "
            + (", ".join(i for i in answered(q, self.profile) if i in facts) or "nothing new")
            for q in self.match.questions
            if q.state == "answered" and q.text and q.answer
            if q.kind in ("gap", "detail")
        ]
        return "\n\n".join(rows) or "(none)"


def answered(question: Question, profile: Profile) -> list[str]:
    """The facts that rest on what the person said to this question."""
    said = bare(question.answer) if question.state == "answered" else ""
    return [
        i
        for i, (fact, _) in profile.facts().items()
        if any(e.quote and bare(e.quote) in said for e in fact.evidence)
    ]


# --- What the model returns ---------------------------------------------------------------------


class LineOut(BaseModel):
    text: str
    facts: list[str]


class BulletOut(LineOut):
    weight: Literal[1, 2, 3]


class CVStationOut(BaseModel):
    station: str
    title: str
    lines: list[BulletOut]


class SkillItemOut(BaseModel):
    name: str
    facts: list[str]


class SkillGroupOut(BaseModel):
    label: str
    items: list[SkillItemOut]


class NamedOut(BaseModel):
    id: str
    name: str
    detail: str


class CVOut(BaseModel):
    angle: str
    headline: LineOut
    summary: LineOut
    stations: list[CVStationOut]
    skills: list[SkillGroupOut]
    languages: list[NamedOut]
    certificates: list[NamedOut]


class LetterOut(BaseModel):
    core: str = ""  # these two first, so that they are thought before anything is written
    bridge: str = ""
    subject: str
    salutation: str
    paragraphs: list[LineOut]


class EditOut(BaseModel):
    id: str
    text: str
    facts: list[str]


class CorrectionOut(EditOut):
    reason: str


class ProofOut(BaseModel):
    corrections: list[CorrectionOut]


# --- CV -------------------------------------------------------------------------------------------


def _length_hint(profile: Profile) -> str:
    years = career_months(profile, f"{date.today():%Y-%m}") / 12
    if years < 3:
        return "one page, that is about 10 to 14 lines across all stations."
    return "two pages, that is about 18 to 26 lines across all stations, most of them for the last ten years."


async def write_cv(
    llm: LLM,
    brief: Brief,
    on_partial: Partial | None = None,
    on_written: Callable[[CV], None] | None = None,
) -> CV:
    """`on_written` gets the CV before it is proofread. A letter can be started from that."""
    out = await llm.ask(
        Call(
            task="cv",
            system=prompt(
                "cv",
                length=_length_hint(brief.profile),
                language=LANGUAGE_NAMES[brief.language],
                style=brief.style,
            ),
            user=brief.dossier(),
            schema=CVOut,
            effort="medium",
            max_tokens=24_000,
        ),
        CVOut,
        on_partial,
    )
    cv = _build_cv(out, brief)
    if on_written:
        on_written(cv.model_copy(deep=True))
    cv = await finish(llm, brief, cv)
    _name_skills(cv, brief)
    return cv


def _build_cv(out: CVOut, brief: Brief) -> CV:
    profile = brief.profile
    ids = _Ids()
    chosen = {s.station: s for s in out.stations}
    stations: list[CVStation] = []
    for station in in_order(profile.stations):
        pick = chosen.get(station.id)
        if pick is None and station.kind != "work":
            continue  # leaving out a job would open a gap, leaving out the rest is a choice
        stations.append(
            CVStation(
                station=station.id,
                title=_title(pick.title, station) if pick else station.title,
                lines=[
                    Line(id=ids(), text=_bullet(b.text), facts=b.facts, weight=b.weight)
                    for b in (pick.lines if pick else [])
                    if b.text.strip()
                ],
            )
        )
    named = {x.id: x for x in [*out.languages, *out.certificates]}
    return CV(
        language=brief.language,
        angle=out.angle,
        headline=Line(id=ids(), text=out.headline.text.strip(), facts=out.headline.facts),
        summary=Line(id=ids(), text=out.summary.text.strip(), facts=out.summary.facts),
        stations=stations,
        skills=_skills(out.skills, profile, ids),
        languages=[
            LanguageSkill(
                id=x.id, name=named[x.id].name, level=_level(named[x.id].detail, x, brief)
            )
            if x.id in named
            else x
            for x in profile.languages
        ],
        certificates=[
            Certificate(
                id=c.id,
                name=_without_year(named[c.id].name, c.date),
                issuer=_without_year(named[c.id].detail, c.date),
                date=c.date,
            )
            for c in sorted(profile.certificates, key=lambda c: c.date, reverse=True)
            if c.id in named
        ],
    )


# How LinkedIn puts it, and what that is on a CV. Many profiles come from there.
_LINKEDIN = {
    "elementary": ("Grundkenntnisse", "Basic"),
    "limited working": ("Gute Kenntnisse", "Intermediate"),
    "professional working": ("Fließend", "Fluent"),
    "full professional": ("Verhandlungssicher", "Business fluent"),
    "native or bilingual": ("Muttersprache", "Native"),
}
_CEFR = re.compile(r"\b[ABC][12]\b")
_TOP = re.compile(r"verhandlungssicher|business.fluent|mutter|native|bilingual|zweisprach", re.I)


def _level(written: str, own: LanguageSkill, brief: Brief) -> str:
    """The level as high as the person gave it. In a CV nobody gets better at a language."""
    plain = own.level.casefold().replace("proficiency", "").strip()
    if known := _LINKEDIN.get(plain):
        return known[brief.language != "de"]
    raised = _TOP.search(written) and not _TOP.search(own.level)
    if not written.strip() or raised or _CEFR.findall(written) != _CEFR.findall(own.level):
        return own.level
    return written.strip()


def _skills(groups: list[SkillGroupOut], profile: Profile, ids: _Ids) -> list[SkillGroup]:
    result = []
    for group in groups:
        items = [i for i in group.items if i.name.strip() and skill_holds(i.name, i.facts, profile)]
        if items:
            result.append(
                SkillGroup(
                    id=ids(),
                    label=group.label,
                    items=[i.name.strip() for i in items],
                    facts=list(dict.fromkeys(f for i in items for f in i.facts)),
                )
            )
    return result


def skill_holds(name: str, facts: list[str], profile: Profile) -> bool:
    """A skill rests on something in the record, and names no tool or norm that is not in there."""
    if not set(facts) & known_ids(profile):
        return False
    quotes = " ".join(
        e.quote for i, (f, _) in profile.facts().items() if i in facts for e in f.evidence
    )
    return not unknown_terms(name, shown_text(profile) + " " + quotes)


def _title(title: str, station: Station) -> str:
    """The person's own title, or a translation of it. Nobody is promoted on paper."""
    if not title.strip() or rank(title) > max(map(rank, [station.title, *station.aliases])):
        return station.title
    return title.strip()


def sketch(partial: dict[str, Any], brief: Brief) -> CV | None:
    """What there is of a CV that is still being written, good enough to look at."""

    def text_of(name: str) -> dict[str, Any]:
        value = partial.get(name)
        value = value if isinstance(value, dict) else {}
        return {"text": str(value.get("text") or ""), "facts": []}

    def lines(value: Any) -> list[dict[str, Any]]:
        found = value if isinstance(value, list) else []
        return [
            {"text": x["text"], "facts": [], "weight": 2}
            for x in found
            if isinstance(x, dict) and isinstance(x.get("text"), str)
        ]

    begun = [s for s in partial.get("stations") or [] if isinstance(s, dict) and s.get("station")]
    if not text_of("headline")["text"]:
        return None
    known = {s.id for s in brief.profile.stations}
    out = CVOut(
        angle="",
        headline=LineOut(**text_of("headline")),
        summary=LineOut(**text_of("summary")),
        stations=[
            CVStationOut(
                station=s["station"],
                title=str(s.get("title") or ""),
                lines=[BulletOut(**x) for x in lines(s.get("lines"))],
            )
            for s in begun
            if s["station"] in known
        ],
        skills=[],
        languages=[],
        certificates=[],
    )
    cv = _build_cv(out, brief)
    reached = {s["station"] for s in begun}
    cv.stations = [s for s in cv.stations if s.station in reached]
    cv.languages = []
    return cv


def _bullet(text: str) -> str:
    return re.sub(r"^[-•–*]\s*", "", text.strip()).rstrip(".")


def _without_year(text: str, date_: str) -> str:
    """The date gets its own place on paper. Years that belong to a name (ISO 9001:2015) stay."""
    return re.sub(rf"[\s,(]+{date_[:4]}\)?$", "", text).strip(" ,;") if date_ else text


class _Ids:
    def __init__(self, start: int = 0) -> None:
        self.n = start

    def __call__(self) -> str:
        self.n += 1
        return f"l{self.n}"


def fresh_ids(doc: Doc) -> _Ids:
    taken = [line.id for line in lines_of(doc)]
    if isinstance(doc, CV):
        taken += [g.id for g in doc.skills]
    return _Ids(max((int(i[1:]) for i in taken if i[1:].isdigit()), default=0))


# --- Letter -------------------------------------------------------------------------------------------


async def write_letter(
    llm: LLM, brief: Brief, cv: CV | None, on_partial: Partial | None = None
) -> Letter:
    de = brief.language == "de"
    address = ""
    if de:
        address = (
            "Address the company as „Sie“."
            if brief.job.formal
            else "The company says „du“; do the same: „ihr“, „euch“."
        )
    contact = brief.job.contact
    if contact.name:
        address += f" The contact is {contact.salutation} {contact.name}."
    if brief.job.client:
        yours = "„Ihr Mandant“ oder „Ihr Kunde“" if de else "“your client”"
        address += (
            f" **This letter goes to a recruiter.** {brief.job.company} fills the job for someone"
            f" else: {brief.job.client}. Write to the recruiter about their client ({yours}), and"
            f" never as if the person wanted to work at {brief.job.company}."
        )
    out = await llm.ask(
        Call(
            task="letter",
            system=prompt(
                "letter",
                words="230 to 320 words" if de else "200 to 300 words",
                language=LANGUAGE_NAMES[brief.language],
                address=address,
                style=brief.style,
            ),
            user=brief.dossier() + (f"\n\n<cv>\n{outline(cv)}\n</cv>" if cv else ""),
            schema=LetterOut,
            effort="medium",
            max_tokens=12_000,
        ),
        LetterOut,
        on_partial,
    )
    ids = _Ids()
    letter = Letter(
        language=brief.language,
        subject=Line(id=ids(), text=out.subject.strip()),
        salutation=Line(id=ids(), text=out.salutation.strip()),
        paragraphs=[
            Line(id=ids(), text=text, facts=p.facts)
            for p in out.paragraphs
            if (text := _body(p.text))
        ],
        closing=_closing(brief),
    )
    return await finish(
        llm, replace(brief, core=out.core.strip(), bridge=out.bridge.strip()), letter
    )


_GREETING = re.compile(
    r"(sehr geehrte|guten tag|hallo|liebe[rs]?|dear|hello|hi)\b[^.!?]{0,80}[,:!]?"
    r"|(mit )?(freundliche|beste|viele|herzliche|liebe|schöne)n? grü(ß|ss)en?\b[^.!?]{0,60}"
    r"|((kind|best|warm) )?regards\b[^.!?]{0,60}|(yours )?(sincerely|faithfully)( yours)?\b[^.!?]{0,60}",
    re.IGNORECASE,
)


def _body(text: str) -> str:
    """A paragraph without the greetings around it. Those have their own place in the letter."""
    lines = text.strip().splitlines()
    while lines and (not lines[0].strip() or _GREETING.fullmatch(lines[0].strip())):
        lines.pop(0)
    end = next((i for i, x in enumerate(lines) if _GREETING.fullmatch(x.strip())), len(lines))
    return "\n".join(lines[:end]).strip()


def _closing(brief: Brief) -> str:
    if brief.language == "de":
        return "Mit freundlichen Grüßen" if brief.job.formal else "Viele Grüße"
    return "Kind regards"


# --- Looking at a document line by line -------------------------------------------------------------------


def lines_of(doc: Doc) -> list[Line]:
    if isinstance(doc, Letter):
        return [doc.subject, doc.salutation, *doc.paragraphs]
    return [doc.headline, doc.summary, *(line for s in doc.stations for line in s.lines)]


def outline(doc: Doc, profile: Profile | None = None) -> str:
    """The document as text with line ids; with a profile, each line shows its facts."""
    facts = profile.facts() if profile else {}
    names = (
        {s.id: f"{s.organisation or s.title} ({s.start} to {s.end})" for s in profile.stations}
        if profile
        else {}
    )

    def show(line: Line, label: str = "") -> str:
        text = f"[{line.id}{label}] {line.text}"
        if profile:
            for fact_id in line.facts:
                if fact_id in facts:
                    fact, home = facts[fact_id]
                    where = f" @ {names[home.id]}" if home else ""
                    text += f"\n      {fact_id}: {fact.text}{where}"
        return text

    if isinstance(doc, Letter):
        return "\n\n".join(
            [
                show(doc.subject, " subject"),
                show(doc.salutation, " salutation"),
                *map(show, doc.paragraphs),
                doc.closing,
            ]
        )
    parts = [show(doc.headline, " headline"), show(doc.summary, " summary")]
    for s in doc.stations:
        own = profile.station(s.station) if profile else None
        titles = f" (in the record: {'; '.join([own.title, *own.aliases])})" if own else ""
        parts.append(
            f"## [{s.station} title] {s.title}{titles}, {names.get(s.station, '')}\n"
            + "\n".join(map(show, s.lines))
        )
    known = {i: fact.text for i, (fact, _) in facts.items()}
    known |= {s.id: s.name for s in profile.skills} if profile else {}
    for group in doc.skills:
        text = f"[{group.id} skills] {group.label}: {', '.join(group.items)}"
        cited = [f"\n      {i}: {known[i]}" for i in group.facts if i in known]
        parts.append(text + "".join(cited))
    return "\n\n".join(parts)


def _spans(profile: Profile, stations: list[Station], whole: bool) -> frozenset[float]:
    """Years that follow from the dates: 'six years at Bayer' needs no fact of its own."""
    today = f"{date.today():%Y-%m}"
    spans = [months(s.start, s.end, today) for s in stations]
    years: set[float] = set()
    for total in spans + ([career_months(profile, today), sum(spans)] if whole else []):
        years |= {float(total // 12), float(round(total / 12)), float(-(-total // 12))}
    for s in stations:
        years |= {float(d[:4]) for d in (s.start, s.end) if d[:4].isdigit()}
    return frozenset(years)


def on_page(doc: Doc, profile: Profile) -> list[Line]:
    """The lines that get printed. A station the person has removed since takes its lines along."""
    if isinstance(doc, Letter):
        return lines_of(doc)
    gone = {x.id for s in doc.stations if not profile.station(s.station) for x in s.lines}
    return [x for x in lines_of(doc) if x.id not in gone]


def unbacked(doc: Doc, brief: Brief) -> list[str]:
    """What is still on paper although the person has corrected or removed it in the record since."""
    removed = {x.id: bare(x.text) for x in brief.profile.removed}
    hard = {r.line for r in review(doc, brief) if r.hard}
    found = [
        x.text
        for x in on_page(doc, brief.profile)
        if x.by == "ai" and (x.id in hard or not removed.keys().isdisjoint(x.facts))
    ]
    if isinstance(doc, CV):
        record = bare(shown_text(brief.profile))
        items = [x for g in doc.skills if g.by == "ai" for x in g.items]
        found += [x for x in items if bare(x) in removed.values() and bare(x) not in record]
    return found


def statements(doc: Doc, brief: Brief) -> list[Statement]:
    profile = brief.profile
    facts = profile.facts()
    known = known_ids(profile)
    skills = {s.id: s.name for s in profile.skills}
    skills |= {x.id: f"{x.name} {x.level}" for x in profile.languages}
    skills |= {c.id: f"{c.name} {c.issuer} {c.date}" for c in profile.certificates}
    job = f"{brief.job.title} {brief.job.company} {brief.job.reference} {brief.job.location}"
    extra = {
        "motivation": f"{brief.motivation} {job} {' '.join(brief.job.hooks)}",
        "told": brief.told,
    }
    home = (
        {line.id: s.station for s in doc.stations for line in s.lines}
        if isinstance(doc, CV)
        else {}
    )

    def support(station: Station) -> str:
        names = " ".join([station.title, *station.aliases, station.organisation, station.context])
        return f"{names} {station.location}"

    result = []
    for line in lines_of(doc):
        cited = [i for i in line.facts if i in known or (i in extra and extra[i].strip())]
        texts, stations, foreign = [], [], []
        for i in cited:
            if i in facts:
                fact, station = facts[i]
                texts.append(fact.text + " " + " ".join(e.quote for e in fact.evidence))
                if station:
                    stations.append(station)
                    if home.get(line.id) not in (None, station.id):
                        foreign.append(f"{i} belongs to {station.organisation or station.title}")
            elif station := profile.station(i):
                stations.append(station)
            else:
                texts.append(skills.get(i) or extra.get(i, ""))
        if line.id in home and (own := profile.station(home[line.id])):
            stations.append(own)
        letter = isinstance(doc, Letter)
        if letter:
            texts += [job, brief.terms, *(f"{r.text} {r.quote}" for r in brief.job.requirements)]
            texts.append(_said_of_them(line.text, brief))
        formal = letter and line.id in (doc.subject.id, doc.salutation.id)
        result.append(
            Statement(
                id=line.id,
                text=line.text,
                support=" ".join([*texts, *map(support, stations)]),
                cited=bool(cited) or formal or letter or line.by == "user",
                foreign=", ".join(foreign),
                spans=_spans(profile, stations or profile.stations, whole=line.id not in home),
                bullet=line.id in home,
            )
        )
    return result


_THEM = re.compile(
    r"\b([Yy]ours?|[Yy]ou|Ihr(e[mnrs]?)?|Ihnen|Sie|[Ee]uch|[Ee]uer|[Ee]ure[mnrs]?)\b"
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„“\"])")


def _said_of_them(text: str, brief: Brief) -> str:
    """Figures and names from the ad in sentences that speak to the employer about the employer.

    "Your 2032 target" is theirs. The same figure in a sentence about the person needs a fact.
    """
    name = _core_name(brief.job.client or brief.job.company).casefold()
    theirs, own = [], []
    for sentence in _SENTENCE.split(text):
        to_them = _THEM.search(sentence) or (name and name in sentence.casefold())
        (theirs if to_them else own).append(sentence)
    about, rest = " ".join(theirs), " ".join(own)
    figures = (numbers(about) & numbers(brief.ad)) - numbers(rest)
    names = set(unknown_terms(about, "")) - set(unknown_terms(about, brief.ad))
    names -= set(unknown_terms(rest, ""))
    return " ".join([*(f"{n:g}" for n in sorted(figures) if n < 1e6), *sorted(names)])


def _untold(doc: CV, brief: Brief) -> list[Remark]:
    """The person took the trouble to answer, and no line says it. The last reader decides."""
    facts = brief.profile.facts()
    used = {i for x in [*lines_of(doc), *doc.skills] for i in x.facts}

    def words(*texts: str) -> set[str]:
        return set(re.findall(r"\w{4,}", " ".join(texts).casefold()))

    def closeness(line: Line, about: set[str]) -> int:
        return len(about & words(line.text, *(facts[i][0].text for i in line.facts if i in facts)))

    remarks = []
    for question in brief.match.questions:
        for i in answered(question, brief.profile):
            fact, home = facts[i]
            lines = [x for s in doc.stations if home and s.station == home.id for x in s.lines]
            if i in used or not lines:
                continue
            about = words(fact.text, question.text)
            near = max(lines, key=lambda x: closeness(x, about))
            remarks.append(
                Remark(
                    near.id,
                    f"asked about this for this job, the person said ({i}): {fact.text} No line"
                    " says so. Work it in here if it is about the same thing and helps",
                )
            )
    return remarks


def review(doc: Doc, brief: Brief) -> list[Remark]:
    """Everything a program can object to in this document. Lines the person wrote are theirs."""
    record = shown_text(brief.profile) + " " + brief.motivation + " " + brief.told
    rule = Yardstick(
        language=brief.language,
        record=record,
        # Where the person meets a requirement, its words are no borrowed feathers.
        keywords=[
            x
            for r in brief.job.requirements
            if r.id not in _met(brief)
            for k in r.keywords
            for x in alternatives(k)
        ],
    )
    remarks = [r for s in statements(doc, brief) for r in examine(s, rule)]
    lines = lines_of(doc)
    if isinstance(doc, CV):
        remarks += repeated([(x.id, x.text) for x in lines[2:]])
        remarks += _untold(doc, brief)
        remarks += _in_brackets(doc, brief)
        remarks += _other_words(doc, brief)
        remarks += _how_long(doc, brief.profile)
        remarks += _bare_skills(doc, brief)
        for word in _unsaid(doc, brief):
            row, there = _row_for(doc, word, brief.profile)
            skill = _skill_called(word, brief.profile)
            where = f" ({skill.id})" if skill else ""
            text = f"the ad asks for “{word}”, the record has it{where}, this page does not say so"
            if said := _narrowed(word, brief):
                text = (
                    f"the person meets “{word}” only in part and said: “{'; '.join(said)}”. If a line can say"
                    " how far it goes, say it there, never as a bare skill"
                )
            if there:
                text = f"has “{word}” under another name; call it what the ad calls it, only once"
            remarks.append(Remark(row.id if row else doc.summary.id, text))
    else:
        remarks += _letter_remarks(doc, brief)
    rows = doc.skills if isinstance(doc, CV) else []
    claims = [(x.id, x.text, x.facts) for x in lines]
    claims += [(g.id, ", ".join(g.items), g.facts) for g in rows]
    remarks += [
        Remark(
            x.id,
            f"“{hit.group(0)}”: do the facts show that there are two, or could they be about the"
            " same one? If in doubt, do not count",
        )
        for x in lines
        if (hit := _ANOTHER.search(x.text))
    ]
    remarks += _old_counts(claims, brief.profile)
    dashes = [x.id for x in lines if re.search(r"\s[–—]\s", x.text)]
    remarks += [Remark(i, "another dash; restructure the sentence") for i in dashes[1:]]
    mine = {x.id for x in lines if x.by == "user"}
    return [r for r in remarks if r.line not in mine]


_ANOTHER = re.compile(
    r"\b((weitere|zweite|andere)[nmrs]? (\w+[ -])?projekt\w*|(another|a second|a separate) (\w+ )?project)\b",
    re.IGNORECASE,
)


def _in_brackets(doc: CV, brief: Brief) -> list[Remark]:
    """'Built up a team (people leadership)': a word for the search engine, not for the reader."""
    facts = brief.profile.facts()
    remarks = []
    for line in [doc.summary, *(x for s in doc.stations for x in s.lines)]:
        said = " ".join(facts[i][0].text for i in line.facts if i in facts).casefold()
        for hit in re.findall(r"\(([^()]+)\)", line.text):
            wanted = {k.casefold() for r in brief.job.requirements for k in r.keywords}
            if re.search(r"\d|,", hit) or (hit.casefold() in said and hit.casefold() not in wanted):
                continue
            remarks.append(
                Remark(
                    line.id,
                    f"“({hit})” looks like a search term hung on at the end. Say it in the sentence,"
                    " in place of the word that means the same, or leave it out",
                )
            )
    return remarks


def _old_counts(claims: list[tuple[str, str, list[str]]], profile: Profile) -> list[Remark]:
    """'13+ years' was true when that CV was written. The dates know better."""
    today = career_months(profile, f"{date.today():%Y-%m}") // 12
    facts = profile.facts()
    remarks = []
    for claim, text, cited in claims:
        for count in re.findall(r"\b(\d{1,2})\s*\+?\s*(?:Jahre|years)", text):
            said = rf"\b{count}\s*\+?\s*(?:Jahre|years)"
            old = any(
                facts[i][1] is None and re.search(said, facts[i][0].text)
                for i in cited
                if i in facts
            )
            if old and 3 < int(count) < today:
                remarks.append(
                    Remark(
                        claim,
                        f"“{count} years” comes from an older CV. By the dates of their jobs it is"
                        f" {today} years by now; say so, if all of those jobs count here",
                    )
                )
    return remarks


def _how_long(doc: CV, profile: Profile) -> list[Remark]:
    """A summary that rests on "8 years of leadership" and keeps the eight years to itself."""
    if _YEARS.search(doc.summary.text):
        return []
    facts = profile.facts()
    return [
        Remark(
            doc.summary.id,
            f"rests on “{facts[i][0].text}” ({i}) but does not say how long. If this job asks for"
            " that experience, say it, as far as the dates bear it out",
        )
        for i in doc.summary.facts
        if i in facts and facts[i][1] is None and _YEARS.search(facts[i][0].text)
    ][:1]


_YEARS = re.compile(
    r"\b(\d{1,2}|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|two|three|four|five|six"
    r"|seven|eight|nine|ten|eleven|twelve)\s*\+?[\s-]*(Jahre|years?\b|jährig)|\b(seit|since)\b",
    re.IGNORECASE,
)


def _unsaid(doc: CV, brief: Brief) -> list[str]:
    """Keywords of the ad that the record can back and the page forgot."""
    page = " ".join([outline(doc), *(s.title for s in doc.stations)])
    record = shown_text(brief.profile)
    unsaid = []
    for term in dict.fromkeys(k for r in brief.job.requirements for k in r.keywords):
        words = alternatives(term)
        if not any(mentions(page, x) for x in words):
            unsaid += [x for x in words if mentions(record, x)][:1]
    return unsaid


def _met(brief: Brief) -> dict[str, list[str]]:
    """The requirements the person meets, with the facts that show it."""
    return {v.requirement: v.facts for v in brief.match.verdicts if v.status == "yes"}


def _other_words(doc: CV, brief: Brief) -> list[Remark]:
    """What the person can do but calls something else. Whoever searches types the ad's word."""
    page = " ".join([outline(doc), *(s.title for s in doc.stations)])
    record = shown_text(brief.profile)
    met = _met(brief)
    remarks = []
    for requirement in brief.job.requirements:
        shown = set(met.get(requirement.id, []))
        line = next((x for x in lines_of(doc)[2:] if shown & set(x.facts)), None)
        absent = [
            " or ".join(f"“{x}”" for x in alternatives(term))
            for term in requirement.keywords
            if not any(mentions(page, x) or mentions(record, x) for x in alternatives(term))
        ]
        if line and absent:
            remarks.append(
                Remark(
                    line.id,
                    f"people search for {', '.join(absent)}, and this page does not say it although"
                    f" the person meets “{requirement.label}”. Where the word names exactly what the"
                    " facts show, use it in place of the present wording: here, or in the summary"
                    f" ({doc.summary.id}) if it is about the person as a whole",
                )
            )
    return remarks


_GENERIC = re.compile(
    r"management|erfahrung\w*|experience\w*|kenntnis\w*|knowledge|projekt\w*|projects?|arbeit\w*|bereich\w*"
    r"|bisher|eigene\w*|keine\w*|never|without|nicht|worked|working|gemacht",
    re.IGNORECASE,
)


def _stems(text: str) -> set[str]:
    """What a text is about, roughly: the beginnings of its longer words, and norms such as 45001."""
    words = re.findall(r"[^\W_]{5,}|\d{4,}", text.casefold())
    return {w[:6] for w in words if not _GENERIC.fullmatch(w)}


def _narrowed(word: str, brief: Brief) -> list[str]:
    """What the person said against this term of the ad, if they meet the requirement only in part.

    A limit counts if it names the term. It also counts if no fact shows the term in use, and the
    limit is about the same thing as the requirement or the facts that were found for it.
    """
    asked = [
        (r, v)
        for r in brief.job.requirements
        if any(word in alternatives(k) for k in r.keywords) and (v := brief.match.verdict(r.id))
    ]
    if any(v.status == "yes" for _, v in asked):
        return []
    facts = {i: fact.text for i, (fact, _) in brief.profile.facts().items()}
    used = any(mentions(text, word) for text in facts.values())
    about = _stems(word)
    for r, v in asked:
        if v.status in ("partly", "no"):
            about |= _stems(" ".join([r.text, *(facts.get(i, "") for i in v.facts)]))
    if not any(v.status in ("partly", "no") for _, v in asked):
        return []
    return [
        x.text
        for x in brief.profile.limits
        if mentions(x.text, word) or (not used and about & _stems(x.text))
    ]


def _bare_skills(doc: CV, brief: Brief) -> list[Remark]:
    """ "IFRS" in a row of skills, from someone who said it was one course."""
    asked = {x for r in brief.job.requirements for k in r.keywords for x in alternatives(k)}
    narrowed = {x: said for x in sorted(asked) if (said := _narrowed(x, brief))}
    remarks = []
    for row in doc.skills:
        for item in row.items:
            said = [x.text for x in brief.profile.limits if mentions(x.text, item)]
            said += [t for x, texts in narrowed.items() if mentions(item, x) for t in texts]
            if said:
                remarks.append(
                    Remark(
                        row.id,
                        f"“{item}” stands here without a limit. The person said:"
                        f" “{'; '.join(dict.fromkeys(said))}”. If that is about this skill, take it out"
                        " of the row, unless its name itself says how far it goes",
                    )
                )
    return remarks


def _name_skills(doc: CV, brief: Brief) -> None:
    """A tool the ad asks for and the person has must not be missing because a model forgot it."""
    ruled_out = bare(" ".join(x.text for x in brief.profile.limits))
    for word in _unsaid(doc, brief):
        row, there = _row_for(doc, word, brief.profile)
        skill = _skill_called(word, brief.profile)
        known = bare(word) not in ruled_out and not _narrowed(word, brief)
        if row and skill and not there and known:
            row.items.append(skill.name)
            row.facts.append(skill.id)


def _skill_called(word: str, profile: Profile) -> Skill | None:
    return next((s for s in profile.skills if mentions(s.name, word)), None)


def _row_for(doc: CV, word: str, profile: Profile) -> tuple[SkillGroup | None, bool]:
    """Where a skill belongs, and whether it is there already, perhaps in another language."""
    skill = _skill_called(word, profile)
    if not doc.skills or skill is None:
        return (doc.skills[-1] if doc.skills else None), False
    for row in doc.skills:
        if skill.id in row.facts:
            return row, True
    kin = {s.id for s in profile.skills if s.group == skill.group}
    return max(reversed(doc.skills), key=lambda g: len(kin & set(g.facts))), False


def _core_name(company: str) -> str:
    """The word people know a company by, without GmbH and the like."""
    name = re.sub(r"\b(GmbH|AG|SE|KGaA|Ltd|Inc|KG|e\.V\.|& Co\.?)(?=\W|$)", "", company)
    return next((w for w in re.findall(r"[\w-]{3,}", name)), "")


def _letter_remarks(letter: Letter, brief: Brief) -> list[Remark]:
    remarks = []
    text = " ".join(p.text for p in letter.paragraphs)
    count = len(text.split())
    if count > 350:
        remarks.append(
            Remark(letter.paragraphs[-1].id, f"the letter has {count} words; cut to 320")
        )
    if brief.job.reference and brief.job.reference not in letter.subject.text:
        remarks.append(
            Remark(letter.subject.id, f"the reference number {brief.job.reference} is missing")
        )
    core = _core_name(brief.job.company)
    known = core and not brief.job.client  # a recruiter need not be named
    if known and core.casefold() not in text.casefold() and letter.paragraphs:
        remarks.append(Remark(letter.paragraphs[0].id, f"never names the company ({core})"))
    if brief.core and letter.paragraphs:
        remarks.append(
            Remark(
                letter.paragraphs[0].id,
                f"the writer settled that this job will be judged by this: “{brief.core}”. If the"
                " first paragraph tells of something the person did that meets this, and what came"
                " of it, leave its order alone. Only if it is about something else altogether, or"
                " only lists duties, begin with the deed that meets it",
            )
        )
    why = next((p for p in letter.paragraphs if "motivation" in p.facts), None)
    plan = f" The letter was to be built on this: {brief.bridge}" if brief.bridge else ""
    if brief.motivation and not why and letter.paragraphs:
        remarks.append(
            Remark(
                letter.paragraphs[-1].id,
                f"nowhere does the letter say why the person wants this job. They said:"
                f" “{brief.motivation}”. Say it where the letter speaks about this employer, tied to"
                f" one concrete thing there, and cite `motivation`.{plan}",
            )
        )
    if why and brief.motivation:
        remarks.append(
            Remark(
                why.id,
                f"here the letter says why this job. The person's words were: “{brief.motivation}”."
                " A reason of their own stays in, whole. General words that are only repeated or"
                " translated have to be tied to one concrete thing this ad names and to what the"
                " person has done that meets it. What fits every job (to develop further, to help"
                " shape an industry) goes, even though they said it; that they want this job, and"
                f" what in it, stays. Add no feelings.{plan}",
            )
        )
    return remarks


# --- Correcting -----------------------------------------------------------------------------------------------


def theirs(doc: Doc) -> set[str]:
    """What the person wrote with their own hands. Nobody else changes that."""
    skills = doc.skills if isinstance(doc, CV) else []
    return {x.id for x in [*lines_of(doc), *skills] if x.by == "user"}


async def finish[D: Doc](llm: LLM, brief: Brief, doc: D) -> D:
    """Two readings at most. The second only happens if something is still unsupported."""
    remarks = review(doc, brief)
    own = theirs(doc)
    for _ in range(2):
        found = await _proofread(llm, brief, doc, remarks)
        apply_edits(doc, [e for e in found if e.id not in own], brief.profile)
        remarks = [r for r in review(doc, brief) if r.hard]
        if not remarks:
            break
    return settle(doc, brief)


async def _proofread(llm: LLM, brief: Brief, doc: Doc, remarks: list[Remark]) -> list[EditOut]:
    listed = "\n".join(f"- {r.line}: {r.text}" for r in remarks) or "- none"
    limits = "\n".join(x.text for x in brief.profile.limits)
    out = await llm.ask(
        Call(
            task="proof",
            system=prompt("proof", language=LANGUAGE_NAMES[brief.language], style=brief.style),
            user=(
                f"<ad>\n{brief.ad}\n</ad>\n\n<job>\n{job_text(brief.job)}\n</job>\n\n"
                f"<motivation>\n{brief.motivation}\n</motivation>\n\n"
                f"<terms>\n{brief.terms}\n</terms>\n\n<ruled_out>\n{limits}\n</ruled_out>\n\n"
                f"<document>\n{outline(doc, brief.profile)}\n</document>\n\n"
                f"<remarks>\n{listed}\n</remarks>"
            ),
            schema=ProofOut,
            effort="medium",
            max_tokens=16_000,
        ),
        ProofOut,
    )
    for c in out.corrections:
        log.info("proof %s: %s", c.id, c.reason)
    return list(out.corrections)


def apply_edits(
    doc: Doc, edits: list[EditOut], profile: Profile, by: Literal["ai", "user"] = "ai"
) -> int:
    lines = {line.id: line for line in lines_of(doc)}
    fixed = (
        {doc.headline.id, doc.summary.id}
        if isinstance(doc, CV)
        else {doc.subject.id, doc.salutation.id}
    )
    changed = 0
    for edit in edits:
        line = lines.get(edit.id)
        if line is None and isinstance(doc, CV):
            changed += _edit_frame(doc, edit, profile)
        if line is None or (not edit.text.strip() and line.id in fixed):
            continue
        if edit.id in fixed:
            line.text = edit.text.strip()
        elif isinstance(doc, CV):
            line.text = _bullet(edit.text)
        else:
            line.text = _body(edit.text) if by == "ai" else edit.text.strip()
        line.facts = edit.facts or line.facts
        line.by = by
        changed += 1
    drop_empty(doc)
    return changed


def _edit_frame(doc: CV, edit: EditOut, profile: Profile) -> int:
    """Corrections to what is not a line: a title, or a row of skills."""
    for station in doc.stations:
        if station.station == edit.id and edit.text.strip() and (own := profile.station(edit.id)):
            station.title = _title(edit.text, own)
            return 1
    for group in doc.skills:
        if group.id == edit.id:
            label, group.items, _ = row_of_skills(edit, group.items, profile)
            group.label = label or group.label
            doc.skills = [g for g in doc.skills if g.items]
            return 1
    return 0


def row_of_skills(
    edit: EditOut, already: list[str], profile: Profile
) -> tuple[str, list[str], list[str]]:
    """'Software: SAP, Jira' as a label, the skills that hold, and those that do not."""
    label, _, tail = edit.text.rpartition(":")
    record = shown_text(profile)
    good, missing = [], []
    for name in filter(None, (x.strip() for x in re.split(r",(?![^(]*\))", tail))):
        holds = name.casefold() in record.casefold() or (
            skill_holds(name, edit.facts, profile) and numbers(name) <= numbers(record)
        )
        (good if holds or name in already else missing).append(name)
    return label.strip(), good, missing


def drop_empty(doc: Doc) -> None:
    if isinstance(doc, Letter):
        doc.paragraphs = [p for p in doc.paragraphs if p.text]
    else:
        for s in doc.stations:
            s.lines = [x for x in s.lines if x.text]


def settle[D: Doc](doc: D, brief: Brief) -> D:
    """Last line of defence, without a model: what is still unsupported says only the fact, or goes."""
    if isinstance(doc, Letter):
        _unsign(doc, brief.profile.contact.name)
        _go_on(doc)
    hard = {r.line: r.text for r in review(doc, brief) if r.hard}
    fixed = {x.id for x in (lines_of(doc)[:2])}
    for line in lines_of(doc):
        if line.id not in hard:
            continue
        log.warning("unsupported line %s (%s): %s", line.id, hard[line.id], line.text)
        if isinstance(doc, Letter):
            line.text = _without_unsupported(line, brief, doc)
        elif line.id in fixed:
            line.text = _without_unsupported(line, brief, doc) or line.text
        else:
            own = next(s.station for s in doc.stations if line in s.lines)
            home = brief.profile.station(own)
            native = {f.id: f for f in home.facts} if home else {}
            fact = next((native[i] for i in line.facts if i in native), None)
            usable = fact and len(fact.text) < 230 and speaks(fact.text) == brief.language
            line.text = _bullet(fact.text) if fact and usable else ""
            line.facts = [fact.id] if fact else []
    drop_empty(doc)
    return doc


_OPENERS = re.compile(
    r"(Als|Am|An|Auf|Aus|Bei|Beim|Da|Damit|Das|Dass|Dem|Den|Der|Die|Durch|Ein|Eine|Einen|Für|Heute|Ich|Im|In"
    r"|Mein|Meine|Mit|Nach|Ob|Seit|Um|Unter|Von|Vor|Was|Weil|Wenn|Wer|Wie|Wir|Zu|Zum|Zur|Zurzeit|Zuletzt)\b"
)


def _go_on(letter: Letter) -> None:
    """After "Guten Tag," German goes on in lower case. Only words that are never a noun."""
    if letter.language != "de" or not letter.salutation.text.endswith(","):
        return
    for first in letter.paragraphs[:1]:
        if first.by == "ai" and _OPENERS.match(first.text):
            first.text = first.text[0].lower() + first.text[1:]


def _unsign(letter: Letter, name: str) -> None:
    """The signature comes with the layout. Some models put the name under their text as well."""
    for paragraph in letter.paragraphs:
        lines = paragraph.text.splitlines()
        while lines and paragraph.by == "ai" and bare(lines[-1]) in ("", bare(name)):
            lines.pop()
        if paragraph.by == "ai":
            paragraph.text = "\n".join(lines)


def speaks(text: str) -> str:
    """German or English? Small words give it away."""
    words = re.findall(r"[a-zäöüß]+", text.casefold())
    de = sum(w in _GERMAN or bool(re.search("[äöüß]", w)) for w in words)
    return "de" if de >= sum(w in _ENGLISH for w in words) else "en"


_GERMAN = frozenset(
    [
        "und",
        "der",
        "die",
        "das",
        "des",
        "dem",
        "den",
        "ein",
        "eine",
        "einer",
        "eines",
        "für",
        "mit",
        "von",
        "auf",
        "im",
        "in",
        "zur",
        "zum",
        "bei",
        "nach",
        "über",
        "als",
        "durch",
        "am",
        "an",
        "aus",
    ]
)
_ENGLISH = frozenset(
    [
        "and",
        "the",
        "of",
        "for",
        "with",
        "a",
        "an",
        "to",
        "on",
        "at",
        "from",
        "by",
        "using",
        "in",
        "as",
        "into",
        "across",
        "per",
        "their",
        "its",
        "our",
    ]
)


def _without_unsupported(line: Line, brief: Brief, doc: Doc) -> str:
    """Keep the sentences of a paragraph that hold up on their own."""
    statement = next(s for s in statements(doc, brief) if s.id == line.id)
    rule = Yardstick(brief.language, shown_text(brief.profile))
    kept = []
    for sentence in _SENTENCE.split(line.text):
        part = Statement(statement.id, sentence, statement.support, True, "", statement.spans)
        if not any(r.hard for r in examine(part, rule)):
            kept.append(sentence)
    return " ".join(kept)


def tidy_line(doc: Doc, text: str) -> str:
    return _bullet(text) if isinstance(doc, CV) else _body(text)


def insert(doc: Doc, after: str, line: Line) -> bool:
    if isinstance(doc, Letter):
        index = next(
            (i for i, p in enumerate(doc.paragraphs) if p.id == after), len(doc.paragraphs) - 1
        )
        doc.paragraphs.insert(index + 1, line)
        return True
    for s in doc.stations:
        if s.station == after:
            s.lines.insert(0, line)
            return True
        for index, other in enumerate(s.lines):
            if other.id == after:
                s.lines.insert(index + 1, line)
                return True
    return False

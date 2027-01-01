# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The career record: reading new material into it, and keeping it honest.

The model proposes a `Patch`. This module checks each proposed fact against the source it
claims to come from before anything is stored.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel

from .check import LED, at_odds, numbers, rank, unfinished, unknown_terms, whose
from .llm import LLM, Call
from .models import (
    Certificate,
    Conflict,
    ConflictOption,
    Contact,
    Evidence,
    Fact,
    LanguageSkill,
    Limit,
    Profile,
    Removed,
    Skill,
    Source,
    Station,
    StationKind,
)
from .prompts import LANGUAGE_NAMES, prompt

# --- What the model returns -----------------------------------------------------------------


class QuoteOut(BaseModel):
    source: str
    quote: str


class FactOut(BaseModel):
    ref: str = ""
    text: str
    evidence: list[QuoteOut] = []


class StationOut(BaseModel):
    ref: str
    kind: StationKind
    title: str
    aliases: list[str] = []
    organisation: str = ""
    location: str = ""
    start: str = ""
    end: str = ""
    context: str = ""
    facts: list[FactOut] = []


class AddedFactOut(FactOut):
    station: str = ""


class RefinedFactOut(BaseModel):
    id: str
    text: str
    evidence: list[QuoteOut] = []


class RefinedStationOut(BaseModel):
    id: str
    start: str = ""
    end: str = ""
    location: str = ""
    context: str = ""
    aliases: list[str] = []


class SkillOut(BaseModel):
    ref: str = ""
    name: str
    group: str = ""
    evidence: list[QuoteOut] = []


class LanguageOut(BaseModel):
    name: str
    level: str = ""


class CertificateOut(BaseModel):
    name: str
    issuer: str = ""
    date: str = ""
    evidence: list[QuoteOut] = []


class ConflictOut(BaseModel):
    target: str
    field: Literal[
        "start", "end", "title", "organisation", "location", "text", "level", "date", "same"
    ]
    question: str
    options: list[QuoteValue]


class QuoteValue(BaseModel):
    value: str
    source: str = ""


class Patch(BaseModel):
    contact: Contact = Contact()
    new_stations: list[StationOut] = []
    added_facts: list[AddedFactOut] = []
    refined_facts: list[RefinedFactOut] = []
    refined_stations: list[RefinedStationOut] = []
    skills: list[SkillOut] = []
    languages: list[LanguageOut] = []
    certificates: list[CertificateOut] = []
    limits: list[str] = []
    conflicts: list[ConflictOut] = []


class CorrectionOut(BaseModel):
    id: str
    field: Literal["text", "start", "end", "date", "level"]
    value: str
    evidence: list[QuoteOut] = []
    question: str = ""


class Said(Patch):
    """What the person says themselves. Unlike a file, it can put the record right."""

    corrections: list[CorrectionOut] = []


ConflictOut.model_rebuild()
Patch.model_rebuild()
Said.model_rebuild()


# --- Telling the model what we know -----------------------------------------------------------


def record_text(profile: Profile, files: dict[str, str] | None = None) -> str:
    """The whole record as compact text. Every prompt sees people through this one view.

    With `files`, the names of the sources by id, it shows the quotes as well.
    """

    def quotes(evidence: list[Evidence]) -> str:
        known = files or {}
        return "".join(
            f'\n      [{e.source} {known[e.source]}] "{e.quote}"'
            for e in evidence
            if e.source in known
        )

    def _facts_text(facts: Iterable[Fact]) -> str:
        return "\n".join(f"  {fact.id}: {fact.text}{quotes(fact.evidence)}" for fact in facts)

    if profile.is_empty:
        return "(empty)"
    parts = [f"Name: {profile.contact.name or '?'}; lives in: {profile.contact.city or '?'}"]
    for s in in_order(profile.stations):
        head = " | ".join(
            x
            for x in (
                s.kind,
                s.title + (f" (also: {'; '.join(s.aliases)})" if s.aliases else ""),
                ", ".join(x for x in (s.organisation, s.location) if x),
                " to ".join(x for x in (s.start, s.end) if x),
            )
            if x
        )
        context = f"\n  context: {s.context}" if s.context else ""
        parts.append(f"{s.id} | {head}{context}\n{_facts_text(s.facts)}".rstrip())
    if profile.general:
        parts.append("general facts\n" + _facts_text(profile.general))
    if profile.skills:
        parts.append(
            "skills named in the CVs\n"
            + "\n".join(f"  {s.id}: {s.name} ({s.group})" for s in profile.skills)
        )
    if profile.languages:
        parts.append(
            "languages\n" + "\n".join(f"  {x.id}: {x.name}, {x.level}" for x in profile.languages)
        )
    if profile.certificates:
        parts.append(
            "certificates\n"
            + "\n".join(
                f"  {c.id}: {c.name}, {c.issuer}, {c.date}{quotes(c.evidence)}"
                for c in profile.certificates
            )
        )
    if profile.limits:
        parts.append(
            "ruled out by the person (never claim)\n"
            + "\n".join(f"  - {limit.text}" for limit in profile.limits)
        )
    return "\n\n".join(parts)


def shown_text(profile: Profile) -> str:
    """The record without what the person ruled out. A tool named only in a "no" is not a skill."""
    return record_text(profile.model_copy(update={"limits": []}))


def in_order(stations: Iterable[Station]) -> list[Station]:
    """Latest first, ongoing before ended."""

    def key(s: Station) -> tuple[str, str]:
        end = "9999" if s.end == "now" else (s.end or s.start)
        return (end, s.start)

    return sorted(stations, key=key, reverse=True)


def sources_text(sources: Iterable[Source]) -> str:
    return "\n\n".join(
        f'<source id="{s.id}" kind="{s.kind}" name="{s.name}">\n{s.text}\n</source>'
        for s in sources
    )


async def absorb(
    llm: LLM,
    profile: Profile,
    sources: list[Source],
    ui: str,
    on_partial: Callable[[dict[str, Any]], None] | None = None,
) -> Patch:
    known = f"<record>\n{record_text(profile)}\n</record>"
    if removed := _removed(profile, sources):
        known += "\n\n<taken_out>\n" + "\n".join(f"- {x}" for x in removed) + "\n</taken_out>"
    call = Call(
        task="absorb",
        system=prompt("absorb", ui_language=LANGUAGE_NAMES[ui]),
        user=f"{known}\n\n{sources_text(sources)}",
        schema=Patch,
        effort="low",
        max_tokens=48_000,
    )
    return await llm.ask(call, Patch, on_partial)


def _removed(profile: Profile, sources: list[Source]) -> list[str]:
    """What an old file must not bring back. What the person says themselves always counts."""
    files_only = all(s.kind == "file" for s in sources)
    return [x.text for x in profile.removed] if files_only else []


# --- Checking what came back ---------------------------------------------------------------------


def _plain(text: str) -> str:
    return re.sub(r"[^0-9a-zäöüßà-ž%€$+#]+", " ", text.casefold().replace("-\n", "")).strip()


def quote_holds(quote: str, text: str) -> bool:
    """Is the quote really in the source? Tolerates line breaks and punctuation, not invention."""
    needle, hay = _plain(quote), _plain(text)
    if not needle:
        return False
    if needle in hay or needle.replace(" ", "") in hay.replace(" ", ""):
        return True
    words, known = needle.split(), set(hay.split())
    share = sum(word in known for word in words) / len(words)
    return len(words) >= 4 and share >= 0.85 and all(w in known for w in words if w.isdigit())


@dataclass
class Applied:
    refs: dict[str, str] = field(default_factory=dict)
    stations: int = 0
    facts: int = 0
    corrected: int = 0
    dropped: list[str] = field(default_factory=list)


class _Reader:
    """Applies a patch to a profile, one checked piece at a time."""

    def __init__(self, profile: Profile, sources: list[Source], ui: str) -> None:
        self.profile, self.ui = profile, ui
        self.texts = {s.id: s.text for s in sources}
        self.files_only = all(s.kind == "file" for s in sources)
        self.removed = {_plain(x) for x in _removed(profile, sources)}
        self.done = Applied()

    def evidence(self, quotes: list[QuoteOut]) -> list[Evidence]:
        good: list[Evidence] = []
        for q in quotes:
            home = q.source if quote_holds(q.quote, self.texts.get(q.source, "")) else ""
            if not home:  # right quote, wrong file name: find where it really is
                home = next((i for i, t in self.texts.items() if quote_holds(q.quote, t)), "")
            if home:
                good.append(Evidence(source=home, quote=q.quote.strip()))
        return good

    def supported(self, text: str, evidence: list[Evidence]) -> bool:
        """At least one real quote, and no number that its sources do not contain."""
        if not evidence:
            return False
        known = numbers(" \n ".join(self.texts[e.source] for e in evidence))
        return numbers(text) <= known

    def fact(self, out: FactOut) -> Fact | None:
        evidence = self.evidence(out.evidence)
        text = out.text.strip()
        if text and evidence and not self.supported(text, evidence):
            # A number too many in the wording. What the source says is still true.
            text = "; ".join(e.quote for e in evidence if len(e.quote.split()) > 2)
        if not text or not evidence or _plain(out.text) in self.removed:
            self.done.dropped.append(out.text)
            return None
        if sentence := self.whose(text, evidence):
            text = sentence
            twin = next((i for i, (f, _) in self.profile.facts().items() if f.text == text), "")
            if twin:  # two figures in one sentence
                self.done.refs[out.ref] = twin
                return None
        fact = Fact(id=self.profile.new_id("f"), text=text, evidence=evidence)
        if out.ref:
            self.done.refs[out.ref] = fact.id
        self.done.facts += 1
        return fact

    def whose(self, text: str, evidence: list[Evidence]) -> str:
        """In an answer people tell what the team or the plant achieved. It stays theirs."""
        said = "\n".join(dict.fromkeys(self.texts[e.source] for e in evidence))
        return "" if self.files_only else whose(text, said)

    def twin(self, out: StationOut) -> Station | None:
        """The same station under another name, in case the model missed that we have it."""
        for s in self.profile.stations:
            same_place = _plain(s.organisation) == _plain(out.organisation)
            if s.kind == out.kind and same_place and s.start == out.start and s.start:
                return s
        return None

    def station(self, out: StationOut) -> None:
        station = self.twin(out)
        if station and self.files_only:
            known = [station.title, *station.aliases]
            names = [out.title, *out.aliases]
            self.found_titles(station, [x for x in names if any(at_odds(x, k) for k in known)])
        if station is None:
            station = Station(
                id=self.profile.new_id("p"),
                **out.model_dump(exclude={"ref", "facts", "start", "end", "aliases"}),
                start=clean_date(out.start),
                end=clean_date(out.end),
            )
            self.profile.stations.append(station)
            self.found_titles(station, out.aliases)
            self.done.stations += 1
        self.done.refs[out.ref] = station.id
        station.facts += [f for f in map(self.fact, out.facts) if f]

    def run(self, patch: Patch) -> Applied:
        profile = self.profile
        for name, value in patch.contact:
            if value and not getattr(profile.contact, name):
                setattr(profile.contact, name, value)
        for out in patch.new_stations:
            self.station(out)
        for out in patch.added_facts:
            if fact := self.fact(out):
                home = profile.station(self.done.refs.get(out.station, out.station))
                (home.facts if home else profile.general).append(fact)
        self.refine(patch.refined_facts)
        for out in patch.refined_stations:
            if station := profile.station(out.id):
                more = Station(id="", **out.model_dump(exclude={"id"}))
                more.start, more.end = clean_date(out.start), clean_date(out.end)
                _fill(station, more)
                self.titles(station, out.aliases)
        known = {_plain(s.name): s.id for s in profile.skills}
        for out in patch.skills:
            key = _plain(out.name)
            new = key and key not in known and key not in self.removed
            if new and (evidence := self.evidence(out.evidence)):
                known[key] = profile.new_id("k")
                profile.skills.append(
                    Skill(id=known[key], name=out.name, group=out.group, evidence=evidence)
                )
            if out.ref and key in known:
                self.done.refs[out.ref] = known[key]
        self.simple(patch)
        if isinstance(patch, Said):
            for out in patch.corrections:
                self.correct(out)
        for out in patch.conflicts:
            self.conflict(out)
        return self.done

    def titles(self, station: Station, names: list[str]) -> None:
        """Another name for the same job. A higher one is asked about, if the person spoke of it."""
        if self.files_only:
            self.found_titles(station, names)
            return
        said = "\n".join(self.texts.values())
        self.done.dropped += [x for x in names if promotes(x, station) and not claims(said, x)]
        names = [x for x in names if x not in self.done.dropped]
        add_titles(self.profile, station, names, self.ui)

    def found_titles(self, station: Station, names: list[str]) -> None:
        known = [station.title, *station.aliases]
        for name in names:  # a model's own translation must not make a leader of a deputy
            if any(at_odds(name, x) for x in known) and not self.home(name, known):
                self.done.dropped.append(name)
        names = [x for x in names if x not in self.done.dropped]
        found_titles(self.profile, station, names, self.ui, lambda x: self.home(x, known))

    def home(self, name: str, known: list[str]) -> str:
        """The source with this title. In "Stellvertretende Stationsleitung", "Stationsleitung" is none."""
        longer = [_plain(x) for x in known if _plain(name) in _plain(x) and x != name]
        for source, text in self.texts.items():
            words = _plain(text)
            for title in longer:
                words = words.replace(title, "|")
            if quote_holds(name, words):
                return source
        return ""

    def refine(self, refined: list[RefinedFactOut]) -> None:
        facts = self.profile.facts()
        for out in refined:
            evidence = self.evidence(out.evidence)
            if out.id not in facts or not evidence:
                continue
            fact, _ = facts[out.id]
            fresh = numbers(out.text) - numbers(fact.text)
            known = numbers(" \n ".join(self.texts[e.source] for e in evidence))
            if self.files_only and unfinished(fact.text) and not unfinished(out.text):
                continue  # an old file does not finish what the person said is on hold
            if fresh <= known and numbers(fact.text) <= numbers(out.text):
                sentence = self.whose(out.text, evidence) if fresh else ""
                fact.text = f"{fact.text}; {sentence}" if sentence else out.text.strip()
                fact.evidence += [e for e in evidence if e not in fact.evidence]

    def simple(self, patch: Patch) -> None:
        profile = self.profile
        languages = {_plain(x.name) for x in profile.languages} | self.removed
        for out in patch.languages:
            for known in profile.languages:
                if _plain(known.name) == _plain(out.name):
                    known.level = known.level or out.level
            if _plain(out.name) not in languages:
                languages.add(_plain(out.name))
                profile.languages.append(
                    LanguageSkill(id=profile.new_id("s"), name=out.name, level=out.level)
                )
        for out in patch.certificates:
            self.certificate(out)
        limits = {_plain(x.text) for x in profile.limits}
        answers = [i for i in self.texts if i]
        for text in patch.limits:
            if text.strip() and _plain(text) not in limits:
                profile.limits.append(
                    Limit(id=profile.new_id("n"), text=text.strip(), source=answers[-1])
                )

    def certificate(self, out: CertificateOut) -> None:
        """Issuer and year count only if a source has them. Two of one name can be two things."""
        evidence = self.evidence(out.evidence or [QuoteOut(source="", quote=out.name)])
        if not evidence or not _plain(out.name) or _plain(out.name) in self.removed:
            self.done.dropped.append(out.name)
            return
        text = "\n".join(self.texts[e.source] for e in evidence)
        date = clean_date(out.date)
        new = Certificate(
            id="",
            name=out.name.strip(),
            issuer=out.issuer.strip() if quote_holds(out.issuer, text) else "",
            date=date if _year_in(date, text) else "",
            evidence=evidence,
        )
        for known in self.profile.certificates:
            if _plain(known.name) == _plain(new.name) and one_certificate(known, new):
                _fill(known, new)
                return
        new.id = self.profile.new_id("c")
        self.profile.certificates.append(new)

    def correct(self, out: CorrectionOut) -> None:
        """The person contradicts the record. They are right, but the model may have misheard."""
        thing = find(self.profile, out.id)
        evidence = self.evidence(out.evidence)
        value = out.value.strip()
        if out.field in ("start", "end", "date"):
            value = clean_date(value)
        fits = thing is not None and out.field in type(thing).model_fields
        if not fits or not value or not evidence or isinstance(thing, Limit):
            self.done.dropped.append(out.value)
            return
        before = str(getattr(thing, out.field))
        if value == before:
            return
        said = "\n".join(self.texts[e.source] for e in evidence)
        if heard_right(thing, out.field, before, value, said):
            change(self.profile, out.id, {out.field: value})
            if isinstance(thing, Fact):
                thing.evidence += [e for e in evidence if e not in thing.evidence]
            settled(self.profile, getattr(thing, "id", ""), out.field)
            self.done.corrected += 1
        elif before and out.question.strip():
            self.conflict(
                ConflictOut(
                    target=out.id,
                    field=out.field,
                    question=out.question,
                    options=[
                        QuoteValue(value=value, source=evidence[0].source),
                        QuoteValue(value=before),
                    ],
                )
            )
        else:
            self.done.dropped.append(out.value)

    def conflict(self, out: ConflictOut) -> None:
        target = self.done.refs.get(out.target, out.target)
        if out.field == "same":
            self.same(target, out)
            return
        is_date = out.field in ("start", "end", "date")
        options: list[ConflictOption] = []
        for option in out.options:
            value = clean_date(option.value) if is_date else option.value.strip()
            if value and value not in [o.value for o in options]:
                options.append(ConflictOption(value=value, source=option.source))
        thing = find(self.profile, target)
        if out.field == "title" and isinstance(thing, Station):
            if self.files_only and target in self.profile.titled:
                return
            if title_question(self.profile, target):
                ask_title(self.profile, thing, options, self.ui)
                return
        if len(options) > 1 and thing is not None:
            self.profile.conflicts.append(
                Conflict(
                    id=self.profile.new_id("w"),
                    target=target,
                    field=out.field,
                    question=out.question,
                    options=options,
                )
            )

    def same(self, target: str, out: ConflictOut) -> None:
        """Perhaps one piece of work under two names. Only the person knows."""
        others = [self.done.refs.get(o.value, o.value) for o in out.options]
        other = next((i for i in others if i != target and find(self.profile, i)), "")
        if other and find(self.profile, target):
            self.profile.conflicts.append(
                Conflict(
                    id=self.profile.new_id("w"),
                    target=target,
                    field="same",
                    question=out.question,
                    options=[ConflictOption(value=other), ConflictOption(value="")],
                )
            )


def _year_in(date: str, text: str) -> bool:
    return bool(date) and bool(re.search(rf"{date[:4]}|['’/.]{date[2:4]}\b", text))


def heard_right(thing: Any, name: str, before: str, value: str, said: str) -> bool:
    """Nothing in the correction that nobody said, and no number that quietly went missing."""
    if name in ("start", "end", "date"):
        start = value if name == "start" else getattr(thing, "start", "")
        end = value if name == "end" else getattr(thing, "end", "")
        backwards = "now" not in (start, end) and start and end and end[:4] < start[:4]
        known = value == "now" or _year_in(value, said) or value[:4] == before[:4]
        return known and not backwards
    if name == "text":
        fresh, lost = numbers(value) - numbers(before), numbers(before) - numbers(value)
        return (
            fresh <= numbers(said)
            and len(lost) <= len(fresh)
            and not unknown_terms(value, f"{said} {before}")
        )
    return quote_holds(value, said)


def dropped(before: str, value: str, said: str) -> list[str]:
    """Numbers and names that would go missing although nobody said that they are wrong."""
    told, new = numbers(said), numbers(value)
    lost = sorted(numbers(before) - new - told)
    if len(lost) <= len(told & new):  # another number was said to be the right one
        lost = []
    return [f"{n:g}" for n in lost] + unknown_terms(before, f"{value} {said}")


def apply_patch(profile: Profile, patch: Patch, sources: list[Source], ui: str = "de") -> Applied:
    return _Reader(profile, sources, ui).run(patch)


# --- Titles ------------------------------------------------------------------------------------------

_WHICH_TITLE = {
    "de": "Welche Bezeichnung stimmt für deine Stelle{}?",
    "en": "Which is your correct job title{}?",
}


def promotes(title: str, station: Station) -> bool:
    return rank(title) > max(map(rank, [station.title, *station.aliases]))


def claims(said: str, title: str) -> bool:
    """Do these words speak of a rank this high? "I have led the team since May" does."""
    leads = LED.search(said) or re.search(r"\b(?:ich leite|leite ich|i lead|i run)\b", said, re.I)
    return quote_holds(title, said) or max(rank(said), 2 * bool(leads)) >= rank(title)


def add_titles(
    profile: Profile, station: Station, names: Iterable[str], ui: str, ask: bool = True
) -> None:
    """More names for one job. With `ask`, a higher rank becomes a question: it is not a translation."""
    for name in dict.fromkeys(x.strip() for x in names):
        if not name or name == station.title or name in station.aliases:
            continue
        if not (ask and station.title and promotes(name, station)):
            station.aliases.append(name)
        else:
            options = [ConflictOption(value=station.title), ConflictOption(value=name)]
            ask_title(profile, station, options, ui)


def found_titles(
    profile: Profile,
    station: Station,
    names: Iterable[str],
    ui: str,
    home: Callable[[str], str] = lambda _: "",
) -> None:
    """Names that old files have for one job. Only a deputy who also leads is asked about.

    Asking about every higher rank would bother people whose names are both right: every tenth
    pair, such as "Personalreferentin" and "HR Manager", looks like a promotion.
    """
    for name in dict.fromkeys(x.strip() for x in names):
        known = [station.title, *station.aliases]
        if not name or name in known or name in profile.titled.get(station.id, []):
            continue
        clash = next((x for x in known if at_odds(x, name)), None)
        if clash is None:
            station.aliases.append(name)
        elif station.id not in profile.titled:
            titles = [x for x in dict.fromkeys((station.title, clash, name)) if x]
            options = [ConflictOption(value=x, source=home(x)) for x in titles]
            ask_title(profile, station, options, ui)


def join_titles(profile: Profile, gone: Station, kept: Station, ui: str) -> None:
    """Two entries from old files turn out to be one job. An answer about either of them holds."""
    names = [gone.title, *gone.aliases]
    if gone.id in profile.titled and kept.id not in profile.titled:
        names = [kept.title, *kept.aliases, *gone.aliases]
        kept.title, kept.aliases = gone.title, []
        profile.titled[kept.id] = profile.titled[gone.id]
        profile.conflicts = [c for c in profile.conflicts if c != title_question(profile, kept.id)]
    found_titles(profile, kept, names, ui)
    if open_one := title_question(profile, gone.id):
        profile.conflicts.remove(open_one)
        if kept.id not in profile.titled:
            ask_title(profile, kept, open_one.options, ui)


def title_question(profile: Profile, station_id: str) -> Conflict | None:
    return next(
        (c for c in profile.conflicts if (c.target, c.field) == (station_id, "title")), None
    )


def ask_title(profile: Profile, station: Station, options: list[ConflictOption], ui: str) -> None:
    """One question for one job, however many names turn up."""
    if asked := title_question(profile, station.id):
        known = {o.value for o in asked.options}
        asked.options += [o for o in options if o.value not in known]
        return
    place = f" bei {station.organisation}" if ui == "de" else f" at {station.organisation}"
    profile.conflicts.append(
        Conflict(
            id=profile.new_id("w"),
            target=station.id,
            field="title",
            question=_WHICH_TITLE[ui].format(place if station.organisation else ""),
            options=options,
        )
    )


_MONTHS = (
    "jan",
    "feb",
    "mär mar",
    "apr",
    "mai may",
    "jun",
    "jul",
    "aug",
    "sep",
    "okt oct",
    "nov",
    "dez dec",
)


def clean_date(value: str) -> str:
    """2019-03, 03/2019, 1.3.2019, März 2019 or March 2019 as 2019-03. Empty if it is none of them."""
    value = value.strip()
    if value.casefold() in ("now", "heute", "present", "today", "aktuell", "ongoing"):
        return "now"
    if match := re.fullmatch(r"(\d{4})(?:-(\d{1,2}))?(?:-\d{1,2})?", value):
        year, month = match.groups()
        return f"{year}-{int(month):02d}" if month and 1 <= int(month) <= 12 else year
    if match := re.fullmatch(r"(?:\d{1,2}\.\s?)?(\d{1,2})[./]\s?(\d{4})", value):
        return f"{match[2]}-{int(match[1]):02d}" if 1 <= int(match[1]) <= 12 else ""
    if match := re.fullmatch(r"(?:\d{1,2}\.?\s)?([^\W\d]{3,9})\.?\s(\d{4})", value):
        start = match[1].casefold()[:3]
        month = next((n for n, names in enumerate(_MONTHS, 1) if start in names.split()), 0)
        return f"{match[2]}-{month:02d}" if month else ""
    return ""


# --- Edits by the person ---------------------------------------------------------------------------

Thing = Station | Fact | Skill | LanguageSkill | Certificate | Limit


def find(profile: Profile, thing_id: str) -> Thing | None:
    if found := profile.facts().get(thing_id):
        return found[0]
    pools: list[list[Any]] = [
        profile.stations,
        profile.skills,
        profile.languages,
        profile.certificates,
        profile.limits,
    ]
    return next((x for pool in pools for x in pool if x.id == thing_id), None)


def change(profile: Profile, thing_id: str, values: dict[str, Any]) -> bool:
    """Set fields on anything in the record. What the person writes counts as said by them."""
    thing = find(profile, thing_id)
    if thing is None:
        return False
    allowed = set(type(thing).model_fields) - {"id", "facts", "evidence", "source"}
    for name, value in values.items():
        if name not in allowed:
            raise ValueError(name)
        if name in ("start", "end", "date"):
            value = clean_date(str(value))
        setattr(thing, name, value)
    type(thing).model_validate(thing.model_dump())
    return True


def settled(profile: Profile, thing_id: str, name: str) -> None:
    """The person has said it, so a question about it is answered."""
    profile.conflicts = [c for c in profile.conflicts if (c.target, c.field) != (thing_id, name)]
    thing = find(profile, thing_id)
    if name == "title" and isinstance(thing, Station):
        thing.aliases = [x for x in thing.aliases if not at_odds(x, thing.title)]
        profile.titled.setdefault(thing_id, [])


def remove(profile: Profile, thing_id: str, for_good: bool = True) -> bool:
    pools: list[list[Any]] = [
        profile.stations,
        profile.general,
        profile.skills,
        profile.languages,
        profile.certificates,
        profile.limits,
        *(s.facts for s in profile.stations),
    ]
    for pool in pools:
        for index, item in enumerate(pool):
            if item.id == thing_id:
                del pool[index]
                parts = [item, *getattr(item, "facts", [])]
                gone = {x.id for x in parts}
                if for_good and not isinstance(item, Limit):
                    profile.removed += [Removed(id=x.id, text=label(x)) for x in parts]
                profile.conflicts = [
                    c
                    for c in profile.conflicts
                    if c.target not in gone and not gone & {o.value for o in c.options}
                ]
                return True
    return False


def label(thing: Thing) -> str:
    if isinstance(thing, Station):
        return ", ".join(x for x in (thing.title, thing.organisation) if x)
    return thing.text if isinstance(thing, Fact | Limit) else thing.name


def _adds(text: str, known: str) -> bool:
    """Does it say something the other one does not? Then it must not get lost with it."""
    new, old = (set(re.findall(r"\w{4,}", x.casefold())) for x in (text, known))
    return bool(numbers(text) - numbers(known)) or len(new - old) > 0.3 * len(new)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def same_name(a: str, b: str) -> bool:
    """One of two names may be longer: "IHK" and "IHK Oldenburg", or not given at all."""
    return _words(a) <= _words(b) or _words(b) <= _words(a)


def same_date(a: str, b: str) -> bool:
    return a.startswith(b) or b.startswith(a)


def one_certificate(a: Certificate, b: Certificate) -> bool:
    return same_name(a.issuer, b.issuer) and same_date(a.date, b.date)


def _fill(kept: Any, gone: Any) -> None:
    """What the other version knows and this one does not, or knows more precisely."""
    for name in ("organisation", "location", "context", "issuer", "group", "level", "start", "end", "date"):  # fmt: skip
        ours, theirs = getattr(kept, name, ""), getattr(gone, name, "")
        dated = name in ("start", "end", "date") and theirs.startswith(ours)
        if theirs and (not ours or dated):
            setattr(kept, name, theirs)
    if hasattr(kept, "evidence"):
        kept.evidence += [e for e in gone.evidence if e not in kept.evidence]


def joint_text(first: str, second: str, proposal: str = "") -> str:
    """Both versions in one. A proposal counts only if it kept everything and added nothing."""
    both = f"{first}\n{second}"
    if (
        proposal.strip()
        and numbers(proposal) == numbers(first) | numbers(second)
        and not unknown_terms(proposal, both)
        and not unknown_terms(both, proposal)
        and unfinished(proposal) == unfinished(both)
    ):
        return proposal.strip()
    return f"{first.rstrip('. ')}; {second}" if _adds(second, first) else first


def lost_numbers(profile: Profile) -> dict[str, list[float]]:
    """Numbers in the quotes of a fact that are told nowhere at its station. Years do not count."""
    lost: dict[str, list[float]] = {}
    for station in [None, *profile.stations]:
        facts = station.facts if station else profile.general
        told = numbers("\n".join([f.text for f in facts] + ([station.context] if station else [])))
        for fact in facts:
            quoted = numbers("\n".join(e.quote for e in fact.evidence))
            if gone := [n for n in sorted(quoted - told) if not 1900 < n < 2100]:
                lost[fact.id] = gone
    return lost


def complete(profile: Profile, fact_id: str, text: str) -> bool:
    """Put back what the quotes say, and nothing else."""
    found = profile.facts().get(fact_id)
    if not found:
        return False
    fact = found[0]
    quotes = "\n".join(e.quote for e in fact.evidence)
    known = f"{fact.text}\n{quotes}"
    if (
        not numbers(fact.text) < numbers(text) <= numbers(known)
        or unknown_terms(text, known)
        or unknown_terms(fact.text, text)
        or unfinished(text) != unfinished(fact.text)
    ):
        return False
    fact.text = text.strip()
    return True


def _head(station: Station, home: Station | None) -> str:
    """What a project says besides its facts. Its name can be in the title or the organisation."""
    period = " – ".join(x for x in (station.start, station.end) if x and x != "now")
    place = station.organisation
    if home and same_name(place, home.organisation):
        place = ""
    return ", ".join(x for x in (place, station.title, period, station.context) if x)


def merge(
    profile: Profile,
    gone_id: str,
    kept_id: str,
    text: str = "",
    ui: str = "de",
    by_person: bool = True,
) -> bool:
    """Two entries are one: what the first one knows moves to where the second is."""
    gone, kept = find(profile, gone_id), find(profile, kept_id)
    facts = profile.facts()
    home = kept if isinstance(kept, Station) else facts.get(kept_id, (None, None))[1]
    if gone is None or kept is None or gone in (kept, home):
        return False
    place = home.facts if home else profile.general
    if isinstance(gone, Station) and isinstance(kept, Station | Fact):
        known = {_plain(f.text) for f in place}
        moved = [f for f in gone.facts if _plain(f.text) not in known]
        if isinstance(kept, Station) and kept.kind == gone.kind:
            if by_person:
                add_titles(profile, kept, [gone.title, *gone.aliases], ui)
            else:
                join_titles(profile, gone, kept, ui)
            _fill(kept, gone)
        else:  # the project keeps its name and time, now as part of the job
            named = kept if isinstance(kept, Fact) else next(iter(moved), None)
            head = _head(gone, home)
            names = [x for x in (gone.title, gone.organisation) if x and x in head]
            if named and (_adds(head, named.text) or any(x not in named.text for x in names)):
                named.text = f"{named.text.rstrip('. ')} ({head})"
        place += moved
        gone.facts = []
    elif isinstance(gone, Fact) and isinstance(kept, Fact):
        kept.text = joint_text(kept.text, gone.text, text)
        _fill(kept, gone)
        profile.merged = {k: kept.id if v == gone.id else v for k, v in profile.merged.items()}
        profile.merged[gone.id] = kept.id
    elif isinstance(gone, Fact):
        if not isinstance(kept, Station):
            return False
        remove(profile, gone_id, for_good=False)
        place.append(gone)
        return True
    elif type(gone) is type(kept) and not isinstance(gone, Limit):
        _fill(kept, gone)
    else:
        return False
    _pass_on(profile, gone.id, kept.id)
    return remove(profile, gone.id, for_good=False)


def _pass_on(profile: Profile, gone: str, kept: str) -> None:
    """Open questions about an entry are now about the one it became part of."""
    for conflict in profile.conflicts:
        if conflict.field == "same" and kept in (conflict.target, *_others(conflict)):
            continue  # between the two of them, so it is settled
        if conflict.target == gone:
            conflict.target = kept
        for option in conflict.options:
            if conflict.field == "same" and option.value == gone:
                option.value = kept
    profile.apart = [[kept if i == gone else i for i in pair] for pair in profile.apart]
    if gone in profile.titled:
        profile.titled.setdefault(kept, profile.titled.pop(gone))


def _others(conflict: Conflict) -> list[str]:
    return [o.value for o in conflict.options if o.value] if conflict.field == "same" else []


def resolve(profile: Profile, conflict_id: str, value: str, ui: str = "de") -> bool:
    conflict = next((c for c in profile.conflicts if c.id == conflict_id), None)
    if conflict is None:
        return False
    if value and conflict.field == "same":
        if find(profile, conflict.target) is None or find(profile, value) is None:
            return False
        for twin in conflict.twins:  # first, so that the name of the project is added only once
            merge(profile, twin.gone, twin.kept, twin.text, ui)
        if not merge(profile, conflict.target, value, conflict.text, ui):
            return False
    elif conflict.field == "same":
        profile.apart += [[conflict.target, other] for other in _others(conflict)]
        profile.apart += [[twin.gone, twin.kept] for twin in conflict.twins]
    elif value and not change(profile, conflict.target, {conflict.field: value}):
        return False
    profile.conflicts = [c for c in profile.conflicts if c is not conflict]
    job = find(profile, conflict.target)
    if conflict.field == "title" and isinstance(job, Station):
        turned_down = [o.value for o in conflict.options if o.value != job.title]
        job.aliases = [x for x in job.aliases if x not in turned_down]
        settled(profile, job.id, "title")
        profile.titled[job.id] = turned_down
    return True


# --- Time --------------------------------------------------------------------------------------------


def months(start: str, end: str, today: str) -> int:
    def index(value: str, fallback: int) -> int:
        year, _, month = value.partition("-")
        return int(year) * 12 + (int(month) if month else fallback)

    if not start:
        return 0
    last = today if end in ("now", "") else end
    return max(0, index(last, 12) - index(start, 1) + 1)


def career_months(profile: Profile, today: str) -> int:
    """Time at work, overlaps counted once."""
    spans = sorted(
        (
            (months("0001-01", s.start, today), months("0001-01", s.end or s.start, today))
            for s in profile.stations
            if s.kind == "work" and s.start
        ),
    )
    total, reach = 0, 0
    for start, end in spans:
        start = max(start, reach + 1)
        if end >= start:
            total += end - start + 1
        reach = max(reach, end)
    return total

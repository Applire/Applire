# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""After an import: a second look at the record alone, for what is in it twice or run together.

Reading eight files and noticing that three lines are one project are two jobs, and a model does
the second one better with nothing else on its mind. It only points at things. Whether they are
joined quietly or the person is asked is decided here: if the accounts disagree, only the person
knows, and what they once called two things is not brought up again.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from .check import disagree, numbers
from .llm import LLM, Call
from .models import (
    Certificate,
    Conflict,
    ConflictOption,
    Evidence,
    Fact,
    LanguageSkill,
    Profile,
    Skill,
    Source,
    Station,
    Twin,
)
from .prompts import LANGUAGE_NAMES, prompt
from .record import (
    ConflictOut,
    QuoteOut,
    Thing,
    clean_date,
    complete,
    find,
    lost_numbers,
    merge,
    one_certificate,
    quote_holds,
    record_text,
    same_date,
    same_name,
)

_ASK = {
    "de": "Ist das dasselbe: „{}“ und „{}“?",
    "en": "Are these the same thing: “{}” and “{}”?",
}


class SameOut(BaseModel):
    ids: list[str]
    text: str = ""
    question: str = ""


class PartOut(BaseModel):
    text: str
    issuer: str = ""
    date: str = ""
    evidence: list[QuoteOut] = []


class MixedOut(BaseModel):
    id: str
    parts: list[PartOut]


class CompletedOut(BaseModel):
    id: str
    text: str


class Comparison(BaseModel):
    completed: list[CompletedOut] = []
    mixed: list[MixedOut] = []
    same: list[SameOut] = []
    questions: list[ConflictOut] = []


@dataclass
class Sorted:
    joined: int = 0
    split: int = 0
    completed: int = 0
    asked: int = 0
    left: list[str] = field(default_factory=list)  # proposals that did not hold


async def compare(llm: LLM, profile: Profile, sources: Iterable[Source], ui: str) -> Comparison:
    files = {s.id: s.name if s.kind == "file" else "said by the person" for s in sources}
    known = [f"{a} and {b}: two things" for a, b in profile.apart]
    known += [
        f"{c.target}, {c.field}: {c.question} ({' / '.join(o.value or 'no' for o in c.options)})"
        for c in profile.conflicts
    ]
    settled = "\n\n<settled>\n" + "\n".join(known) + "\n</settled>" if known else ""
    missing = "\n".join(
        f"{i}: {', '.join(f'{n:g}' for n in lost)}" for i, lost in lost_numbers(profile).items()
    )
    if missing:
        settled += f"\n\n<missing>\n{missing}\n</missing>"
    call = Call(
        task="compare",
        system=prompt("compare", ui_language=LANGUAGE_NAMES[ui]),
        user=f"<record>\n{record_text(profile, files)}\n</record>{settled}",
        schema=Comparison,
        effort="medium",
        max_tokens=16_000,
    )
    return await llm.ask(call, Comparison)


def sort_out(profile: Profile, found: Comparison, sources: list[Source], ui: str) -> Sorted:
    return _Sorter(profile, sources, ui).run(found)


class _Sorter:
    def __init__(self, profile: Profile, sources: list[Source], ui: str) -> None:
        self.profile = profile
        self.texts = {s.id: s.text for s in sources}
        self.ui = ui
        self.done = Sorted()

    def run(self, found: Comparison) -> Sorted:
        for mixed in found.mixed:
            self.split(mixed)
        for out in found.completed:
            if complete(self.profile, out.id, out.text):
                self.done.completed += 1
            else:
                self.done.left.append(out.id)
        for question in found.questions:
            self.ask(question)
        # Stations first: whether two facts are one can hang on whether their places are one.
        for group in sorted(found.same, key=lambda g: not any(self._station(i) for i in g.ids)):
            self.unite(group)
        self.word_for_word()
        return self.done

    def _station(self, thing_id: str) -> Station | None:
        return self.profile.station(thing_id)

    # --- one entry that is really two ---

    def split(self, out: MixedOut) -> None:
        thing = find(self.profile, out.id)
        parts = [(p, e) for p in out.parts if p.text.strip() and (e := self._evidence(p))]
        if len(parts) < 2 or len(parts) != len(out.parts):
            self.done.left.append(out.id)
        elif isinstance(thing, Certificate):
            self._split_certificate(thing, parts)
        elif isinstance(thing, Fact):
            self._split_fact(thing, parts)

    def _evidence(self, part: PartOut) -> list[Evidence]:
        return [
            Evidence(source=q.source, quote=q.quote.strip())
            for q in part.evidence
            if quote_holds(q.quote, self.texts.get(q.source, ""))
        ]

    def _split_certificate(
        self, thing: Certificate, parts: list[tuple[PartOut, list[Evidence]]]
    ) -> None:
        new = [
            Certificate(
                id="", name=p.text.strip(), issuer=p.issuer, date=clean_date(p.date), evidence=e
            )
            for p, e in parts
        ]
        for one in new:
            text = "\n".join(self.texts[e.source] for e in one.evidence)
            backed = quote_holds(one.name, text) and one.date[:4] in text
            if not backed or (one.issuer and not quote_holds(one.issuer, text)):
                self.done.left.append(thing.id)
                return
        if thing.date and not any(same_date(c.date, thing.date) and c.date for c in new):
            self.done.left.append(thing.id)
            return
        pool = self.profile.certificates
        at = pool.index(thing)
        for index, one in enumerate(new):
            one.id = self.profile.new_id("c") if index else thing.id
        pool[at : at + 1] = new
        self.done.split += 1

    def _split_fact(self, thing: Fact, parts: list[tuple[PartOut, list[Evidence]]]) -> None:
        said = numbers("\n".join(p.text for p, _ in parts))
        backed = all(
            numbers(p.text) <= numbers("\n".join(self.texts[x.source] for x in e)) for p, e in parts
        )
        if not backed or not numbers(thing.text) <= said:
            self.done.left.append(thing.id)
            return
        home = self.profile.facts()[thing.id][1]
        place = home.facts if home else self.profile.general
        at = place.index(thing)
        thing.text, thing.evidence = parts[0][0].text.strip(), parts[0][1]
        place[at + 1 : at + 1] = [
            Fact(id=self.profile.new_id("f"), text=p.text.strip(), evidence=e) for p, e in parts[1:]
        ]
        self.done.split += 1

    # --- two entries that are really one ---

    def unite(self, group: SameOut) -> None:
        ids = dict.fromkeys(self.profile.merged.get(i, i) for i in group.ids)
        things = sorted((t for i in ids if (t := find(self.profile, i))), key=_age)
        if len(things) < 2:
            return
        # The model's question names all of them. It fits a pair only if they are the pair.
        question = group.question.strip() if len(things) == 2 else ""
        facts = [t for t in things if isinstance(t, Fact)]
        stations = [t for t in things if isinstance(t, Station)]
        if len(facts) == len(things):
            self._facts(facts, group.text, question)
        elif len(facts) + len(stations) == len(things):
            self._stations(stations, facts, question)
        elif len({type(t) for t in things}) == 1:
            self._entries(things, question)

    def _entries(self, things: Sequence[Thing], question: str) -> None:
        """Skills, languages, certificates: the oldest stays, documents may cite it."""
        kept = things[0]
        for thing in things[1:]:
            if isinstance(kept, Certificate) and isinstance(thing, Certificate):
                fits = one_certificate(kept, thing)
            elif isinstance(kept, LanguageSkill) and isinstance(thing, LanguageSkill):
                fits = same_name(kept.level, thing.level)
            else:
                fits = isinstance(kept, Skill)
            self._join_or_ask(thing, kept, fits, question)

    def _stations(self, stations: list[Station], facts: list[Fact], question: str) -> None:
        jobs = [s for s in stations if s.kind != "project"]
        projects = [s for s in stations if s.kind == "project"]
        if jobs:
            kept = jobs[0]
            for job in jobs[1:]:
                fits = (
                    job.kind == kept.kind
                    and same_name(job.organisation, kept.organisation)
                    and same_date(job.start, kept.start)
                    and same_date(job.end, kept.end)
                )
                self._join_or_ask(job, kept, fits, question)
        # A project belongs to the very task, if it is known, or else to the job.
        homes = self.profile.facts()
        tasks = [f for f in facts if (h := homes[f.id][1]) and h.kind != "project"]
        goal = next(iter([*tasks, *jobs, *projects]), None)
        for project in projects:
            if goal and project is not goal and find(self.profile, project.id):
                fits = isinstance(goal, Station) and _one_project(project, goal)
                self._join_or_ask(project, goal, fits, question)

    def _facts(self, facts: list[Fact], text: str, question: str) -> None:
        homes = self.profile.facts()
        jobs = {h.id for f in facts if (h := homes[f.id][1]) and h.kind != "project"}
        if len(jobs) > 1:  # the same words at two employers are two things
            return

        def rank(fact: Fact) -> int:
            home = homes[fact.id][1]
            return 2 if home is None else int(home.kind == "project")

        facts = sorted(facts, key=rank)  # what stays is what is told at the job
        kept, at = facts[0], homes[facts[0].id][1]
        for fact in facts[1:]:
            home = homes[fact.id][1]
            clash = disagree(fact.text, kept.text)
            if home is None or home is at:
                open_text = any(
                    c.field == "text" and c.target in (fact.id, kept.id)
                    for c in self.profile.conflicts
                )
                self._join_or_ask(fact, kept, not clash and not open_text, question, text)
            elif at:
                self._across(fact, home, kept, at, question, text)

    def _across(
        self, fact: Fact, project: Station, kept: Fact, job: Station, question: str, text: str
    ) -> None:
        """One thing told in a project and at a job: then the project is part of the job."""
        if self._settled(fact.id, kept.id):
            return
        inside = {job.id, *(f.id for f in job.facts)}
        known = next(
            (
                c
                for c in self.profile.conflicts
                if c.field == "same"
                and c.target == project.id
                and inside & {o.value for o in c.options}
            ),
            None,
        )
        if known is None:
            if self._settled(project.id, kept.id) or self._settled(project.id, job.id):
                return
            known = self._question(
                project.id, kept.id, question or self._wording(project, kept), ""
            )
        known.twins.append(Twin(gone=fact.id, kept=kept.id, text=text))

    def _join_or_ask(
        self, gone: Thing, kept: Thing, fits: bool, question: str, text: str = ""
    ) -> None:
        if self._settled(gone.id, kept.id):
            return
        if fits and merge(self.profile, gone.id, kept.id, text, self.ui, by_person=False):
            self.done.joined += 1
        elif not fits:
            self._question(gone.id, kept.id, question or self._wording(gone, kept), text)

    def _settled(self, a: str, b: str) -> bool:
        """The person has answered this already, or is about to be asked."""
        return any({a, b} == set(pair) for pair in self.profile.apart) or any(
            c.field == "same" and {a, b} <= {c.target, *(o.value for o in c.options)}
            for c in self.profile.conflicts
        )

    def _question(self, gone: str, kept: str, question: str, text: str) -> Conflict:
        conflict = Conflict(
            id=self.profile.new_id("w"),
            target=gone,
            field="same",
            question=question,
            options=[ConflictOption(value=kept), ConflictOption(value="")],
            text=text,
        )
        self.profile.conflicts.append(conflict)
        self.done.asked += 1
        return conflict

    def _wording(self, a: Thing, b: Thing) -> str:
        return _ASK[self.ui].format(_name(a), _name(b))

    def ask(self, out: ConflictOut) -> None:
        """Where the model itself is not sure."""
        if out.field == "same":
            other = next((o.value for o in out.options if o.value), "")
            a, b = find(self.profile, out.target), find(self.profile, other)
            if a and b and a is not b and not self._settled(a.id, b.id) and _can_be_one(a, b):
                gone, kept = (a, b) if isinstance(a, Station) else sorted((a, b), key=_age)[::-1]
                self._question(gone.id, kept.id, out.question.strip() or self._wording(a, b), "")
            return
        thing = find(self.profile, out.target)
        known = any((c.target, c.field) == (out.target, out.field) for c in self.profile.conflicts)
        known = known or (out.field == "title" and out.target in self.profile.titled)
        if thing is None or known or out.field not in type(thing).model_fields:
            return
        dated = out.field in ("start", "end", "date")
        values = [clean_date(o.value) if dated else o.value.strip() for o in out.options]
        said = numbers("\n".join(self.texts.values()))
        options = [
            ConflictOption(value=v)
            for v in dict.fromkeys(values)
            if v and (dated or numbers(v) <= said)
        ]
        if len(options) > 1 and out.question.strip():
            self.profile.conflicts.append(
                Conflict(
                    id=self.profile.new_id("w"),
                    target=thing.id,
                    field=out.field,
                    question=out.question,
                    options=options,
                )
            )
            self.done.asked += 1

    def word_for_word(self) -> None:
        """What needs no model: the same words twice in one place."""
        for place in [self.profile.general, *(s.facts for s in self.profile.stations)]:
            seen: dict[str, Fact] = {}
            for fact in list(place):
                words = " ".join(fact.text.casefold().rstrip(". ").split())
                kept = seen.setdefault(words, fact)
                if (
                    kept is not fact
                    and not self._settled(fact.id, kept.id)
                    and merge(self.profile, fact.id, kept.id)
                ):
                    self.done.joined += 1


def _age(thing: Thing) -> int:
    return int(thing.id[1:]) if thing.id[1:].isdigit() else 0


def _one_project(a: Station, b: Station) -> bool:
    dates = same_date(a.start, b.start) and same_date(a.end, b.end)
    return a.kind == b.kind == "project" and same_name(a.title, b.title) and dates


def _can_be_one(a: Thing, b: Thing) -> bool:
    places = isinstance(a, Station | Fact) and isinstance(b, Station | Fact)
    return places or type(a) is type(b)


def _name(thing: Thing) -> str:
    if isinstance(thing, Station):
        text = ", ".join(x for x in (thing.title, thing.organisation) if x)
    elif isinstance(thing, Certificate):
        text = ", ".join(x for x in (thing.name, thing.issuer, thing.date[:4]) if x)
    elif isinstance(thing, LanguageSkill):
        text = " ".join(x for x in (thing.name, thing.level) if x)
    else:
        text = getattr(thing, "text", "") or getattr(thing, "name", "")
    return text if len(text) <= 110 else text[:108].rsplit(" ", 1)[0] + " …"

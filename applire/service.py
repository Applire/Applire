# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What Applire does, step by step, independent of how it is asked."""

from __future__ import annotations

import asyncio
import contextlib
import re
import secrets
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from . import compare, record, render, revise, suggest, talk, write
from .ats import Report, inspect
from .config import Config
from .ingest import Document, UnreadableFile, read, tidy
from .job import cut, read_ad
from .llm import LLM, Call, LLMError, Usage, connect
from .models import (
    CV,
    Application,
    Evidence,
    Letter,
    Line,
    Person,
    Profile,
    Question,
    Source,
    Style,
    Suggestion,
    Wish,
    now,
)
from .prompts import LANGUAGE_NAMES, prompt
from .render import colour
from .render.pdf import bind, label
from .render.word import to_docx
from .store import Store, new_key
from .tasks import Task, Tasks
from .web import ad_from_html, company_colours, fetch, normal_hex

DocName = Literal["cv", "letter"]
MAX_TEXT = 400_000
MAX_FOLLOW_UPS = 2
HANDOUT = 15 * 60  # seconds
PALETTE = ["#1f4e79", "#0f5c4d", "#7a2e3a", "#4a3f7a", "#8a4b14", "#2b2f36"]


class NotFound(Exception):
    pass


class Refused(Exception):
    """The request makes no sense right now. `code` picks the sentence the person reads."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Transcript(BaseModel):
    text: str


class Greeting(BaseModel):
    sentence: str


# Which person and which application the work at hand is about.
_ABOUT: ContextVar[tuple[str, str]] = ContextVar("about", default=("", ""))


def _address(text: str) -> str:
    """Line by line, without the empty ones. Nothing means: as the ad has it."""
    return "\n".join(line for x in text.splitlines()[:8] if (line := " ".join(x.split())))


def _link_or_text(typed: str) -> tuple[str, str]:
    """There is one box for both. Returns the text and the address, one of them empty."""
    found = re.fullmatch(r"\s*(https?://\S+|www\.\S+)\s*", typed)
    return ("", found[1]) if found else (typed, "")


class Applire:
    def __init__(self, store: Store, config: Config) -> None:
        self.store = store
        self.config = config
        self.tasks = Tasks()
        self.drafts: dict[str, CV | Letter] = {}
        self._editing = threading.RLock()  # the browser's requests run in threads of their own
        self._person_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._listening: defaultdict[str, set[str]] = defaultdict(set)
        self._removed: dict[str, tuple[Profile, str]] = {}  # the last removal, so it can be undone
        self._handouts: dict[str, tuple[str, str, str, float]] = {}
        self._recover()

    def _recover(self) -> None:
        """Work that was under way when the process stopped is over. Nothing may wait for it."""
        for person in self.store.people():
            if person.task:
                person.task = ""
                self.store.save_person(person)
            for app in self.store.applications(person.id):
                cut_off = [q for q in app.match.questions if q.state == "working"]
                if app.task or cut_off:
                    app.task = ""
                    for question in cut_off:
                        question.state = "failed"
                    self.store.save_application(app)

    # --- settings ---

    @property
    def ui(self) -> str:
        return self.store.setting("ui") or "de"

    def llm_settings(self) -> dict[str, str]:
        """What the operator fixed by environment wins over what was set in the app."""
        c = self.config
        if c.provider:
            return {
                "provider": c.provider,
                "key": c.api_key,
                "model": c.model,
                "base_url": c.base_url,
            }
        return self.store.setting("llm") or {}

    @property
    def configured(self) -> bool:
        return bool(self.llm_settings().get("model"))

    def llm(self) -> LLM:
        s = self.llm_settings()
        if not s.get("model"):
            raise LLMError("not_configured")
        return connect(
            s["provider"], s.get("key", ""), s["model"], s.get("base_url", ""), self._log
        )

    async def try_model(self, choice: dict[str, str]) -> None:
        """Not every model on offer can write. Better to find out now than in the middle of a CV."""
        llm = connect(
            choice["provider"], choice["key"], choice["model"], choice["base_url"], self._log
        )
        call = Call(
            task="try",
            system="You help with job applications.",
            user=f"Write one friendly sentence in {LANGUAGE_NAMES[self.ui]} that wishes good luck.",
            schema=Greeting,
            effort="low",
            max_tokens=4000,
        )
        try:
            sentence = (await llm.ask(call, Greeting)).sentence
        except LLMError as error:
            if error.code in ("invalid", "rejected", "length"):
                raise LLMError("unfit", error.detail) from error
            raise  # a wrong key or an empty account says nothing about the model
        if len(sentence.split()) < 3:
            raise LLMError("unfit", sentence)

    def _log(self, task: str, model: str, usage: Usage) -> None:
        self._note("reply", task=task, model=model, reply=usage.reply)
        self.store.log_usage(task, model, usage.tokens_in, usage.tokens_out, usage.cost)

    # --- loading ---

    def person(self, person_id: str) -> Person:
        if person := self.store.person(person_id):
            return person
        raise NotFound(person_id)

    def application(self, app_id: str) -> Application:
        if app := self.store.application(app_id):
            return app
        raise NotFound(app_id)

    @contextmanager
    def editing(self, app_id: str) -> Iterator[Application]:
        """Load, change, save, without anything else getting in between. Never await inside."""
        app = self.application(app_id)
        yield app
        self.store.save_application(app)

    @contextmanager
    def editing_person(self, person_id: str) -> Iterator[Person]:
        with self._editing:
            person = self.person(person_id)
            yield person
            self.store.save_person(person)

    # --- journal ---

    def _note(self, what: str, app: Application | None = None, **data: Any) -> None:
        about = (app.person, app.id) if app else _ABOUT.get()
        self.store.note(what, data, *about)

    def _start(
        self, work: Any, after: Callable[[Task], None], person_id: str, app_id: str = ""
    ) -> Task:
        """Everything that takes a while goes through here, so that the journal knows how it went."""

        async def noted(task: Task) -> None:
            _ABOUT.set((person_id, app_id))  # a task has its own context, this ends with it
            began = time.monotonic()
            try:
                await work(task)
            except Exception as error:
                self._note(
                    "failed", step=task.step, error=type(error).__name__, detail=str(error)[:600]
                )
                raise
            self._note("done", step=task.step, seconds=round(time.monotonic() - began, 1))

        return self.tasks.start(noted, after)

    # --- corrections to the profile ---

    def merge(self, person_id: str, gone: str, kept: str) -> None:
        with self.editing_person(person_id) as person:
            if not record.merge(person.profile, gone, kept, ui=self.ui):
                raise NotFound(gone)

    def suggest(self, person_id: str, new: Suggestion) -> list[Suggestion]:
        """An agent prepares a correction. The profile stays as it is until the person decides."""
        new.id = new_key()
        with self.editing_person(person_id) as person:
            replaced = suggest.suggest(person, new)
        self.store.note("suggested", new.model_dump(exclude_defaults=True), person_id)
        return replaced

    def decide(self, person_id: str, accepted: list[str], declined: list[str]) -> bool:
        """What the person says to suggestions they have seen, each by its id. False: some were left."""
        with self.editing_person(person_id) as person:
            sources: dict[tuple[str, str], str] = {}
            missed = False
            for chosen, taken in [(i, True) for i in accepted] + [(i, False) for i in declined]:
                # Asked again each time: the one before may have changed what this one is about.
                one = next((s for s in suggest.waiting(person) if s.id == chosen), None)
                if one and one.own and taken and len(accepted) > 1:
                    missed = (
                        True  # words that are not theirs are agreed to one by one, never in bulk
                    )
                    continue
                person.suggestions = [s for s in person.suggestions if s.id != chosen]
                if one is None:
                    missed = True
                elif not taken:
                    suggest.decline(person, one)
                elif one.change == "remove":
                    suggest.accept(person, one, "")
                else:
                    said = (one.via, one.words)
                    if said not in sources:
                        source = Source(
                            id="", person=person_id, kind="note", text=one.words, via=one.via
                        )
                        sources[said] = self.store.add_source(source).id
                    suggest.accept(person, one, sources[said])
        self.store.note("decided", {"accepted": accepted, "declined": declined}, person_id)
        return not missed

    # --- CVs in ---

    def remove(self, person_id: str, thing_id: str) -> None:
        with self.editing_person(person_id) as person:
            before = person.profile.model_copy(deep=True)
            if not record.remove(person.profile, thing_id):
                raise NotFound(thing_id)
            self._removed[person_id] = (before, person.profile.model_dump_json())

    def restore(self, person_id: str) -> None:
        """Take back the last removal, as long as nothing else has happened to the profile since."""
        with self.editing_person(person_id) as person:
            before, after = self._removed.pop(person_id, (None, ""))
            if before is None or person.profile.model_dump_json() != after:
                raise Refused("nothing_to_undo")
            person.profile = before

    def import_files(self, person_id: str, files: list[tuple[str, bytes]]) -> Task:
        self.person(person_id)
        llm = self.llm()

        async def work(task: Task) -> None:
            async with self._person_locks[person_id]:
                await self._import(task, llm, person_id, files)

        def after(_: Task) -> None:
            with contextlib.suppress(NotFound), self.editing_person(person_id) as person:
                person.task = ""

        task = self._start(work, after, person_id)
        with self.editing_person(person_id) as person:
            person.task = task.id
        return task

    async def _import(
        self, task: Task, llm: LLM, person_id: str, files: list[tuple[str, bytes]]
    ) -> None:
        task.tell("read", files=[name for name, _ in files])
        documents, unreadable = [], []
        for name, content in files:
            try:
                documents.append(await asyncio.to_thread(read, name, content))
            except UnreadableFile as error:
                unreadable.append({"name": error.name, "code": error.code})
        task.tell(unreadable=unreadable)
        if not documents:
            raise UnreadableFile(files[0][0], unreadable[0]["code"])
        await asyncio.gather(*(self._transcribe(llm, d) for d in documents if d.scans))
        if sum(len(d.text) for d in documents) > MAX_TEXT:
            raise UnreadableFile(documents[0].name, "too_much_text")
        sources = [
            self.store.add_source(Source(id="", person=person_id, name=d.name, text=d.text))
            for d in documents
            if d.text
        ]
        task.tell("understand")

        def show(partial: dict[str, Any]) -> None:
            stations = [s for s in partial.get("new_stations", []) if isinstance(s, dict)]
            task.tell(
                stations=[
                    {
                        "title": s.get("title", ""),
                        "organisation": s.get("organisation", ""),
                        "facts": len(s.get("facts") or []),
                    }
                    for s in stations
                    if s.get("title")
                ],
                name=(partial.get("contact") or {}).get("name", ""),
            )

        try:
            profile = self.person(person_id).profile
            patch = await record.absorb(llm, profile, sources, self.ui, show)
        except BaseException:
            for source in sources:
                self.store.delete_source(person_id, source.id)
            raise
        with self.editing_person(person_id) as person:
            done = record.apply_patch(person.profile, patch, sources, self.ui)
            person.name = person.name or person.profile.contact.name
            task.tell(added={"stations": done.stations, "facts": done.facts})
        await self._compare(llm, person_id)
        if not self.store.photo(person_id) and (
            portrait := next((d.portrait for d in documents if d.portrait), None)
        ):
            self.store.set_photo(person_id, portrait)

    async def _compare(self, llm: LLM, person_id: str) -> None:
        """What is now in the record twice or run together. Without it, the import still counts."""
        sources = self.store.sources(person_id)
        try:
            found = await compare.compare(llm, self.person(person_id).profile, sources, self.ui)
        except LLMError as error:
            self._note(
                "failed", step="compare", error=type(error).__name__, detail=str(error)[:600]
            )
            found = compare.Comparison()
        with self.editing_person(person_id) as person:
            done = compare.sort_out(person.profile, found, sources, self.ui)
        self._note(
            "compared",
            joined=done.joined,
            split=done.split,
            completed=done.completed,
            asked=done.asked,
            left=done.left,
        )

    async def _transcribe(self, llm: LLM, document: Document) -> None:
        call = Call(
            "transcribe",
            prompt("transcribe"),
            "The pages follow.",
            Transcript,
            "low",
            document.scans,
        )
        document.text = (await llm.ask(call, Transcript)).text

    # --- job ad in ---

    def add_application(
        self, person_id: str, text: str = "", url: str = "", file: tuple[str, bytes] | None = None
    ) -> Application:
        self.person(person_id)
        llm = self.llm()
        if not url:
            text, url = _link_or_text(text)
        if not (text.strip() or url or file):
            raise Refused("no_ad")
        app = Application(id=new_key(), person=person_id, job_text=tidy(text), url=url)
        self.store.save_application(app)
        self._prepare(app.id, llm, file)
        return self.application(app.id)

    def prepare_again(self, app_id: str, text: str = "") -> Task:
        """After something went wrong, possibly with the ad's text put in by hand."""
        with self.editing(app_id) as app:
            if text.strip() and not app.job.title:
                text, url = _link_or_text(text)
                app.job_text, app.url = tidy(text), url or app.url
        return self._prepare(app_id, self.llm(), None)

    def _prepare(self, app_id: str, llm: LLM, file: tuple[str, bytes] | None) -> Task:
        async def work(task: Task) -> None:
            app = self.application(app_id)
            if not app.job.title:
                await self._read_job(task, llm, app_id, app, file)
            async with self._person_locks[app.person]:  # an import under way comes first
                pass
            await self._assess(task, llm, app_id)

        return self._run(app_id, work)

    async def _read_job(
        self, task: Task, llm: LLM, app_id: str, app: Application, file: tuple[str, bytes] | None
    ) -> None:
        text = app.job_text
        if file:
            task.tell("read_ad")
            document = await asyncio.to_thread(read, *file)
            if document.scans:
                await self._transcribe(llm, document)
            text = document.text
        elif not text:
            task.tell("fetch")
            url = app.url if "://" in app.url else f"https://{app.url}"
            page, _ = await fetch(url)
            text = ad_from_html(page)
        text = text[:60_000]
        task.tell("read_ad")

        def show(partial: dict[str, Any]) -> None:
            if "title" in partial and "ad" not in task.live:
                task.tell(ad=cut(text, partial.get("ad", [])))
            labels = [
                r.get("label", "") for r in partial.get("requirements", []) if isinstance(r, dict)
            ]
            task.tell(
                title=partial.get("title", ""),
                company=partial.get("company", ""),
                requirements=[x for x in labels if x],
            )

        job, ad = await read_ad(llm, text, self.ui, show)
        with self.editing(app_id) as app:
            app.job, app.job_text = job, ad
            app.style.accent = PALETTE[sum(map(ord, job.company)) % len(PALETTE)]
        # A recruiter's colours say nothing about where the person will work.
        colours = [] if job.client else await company_colours(job.website)
        if colours:
            with self.editing(app_id) as app:
                app.style.palette, app.style.accent = colours, colours[0]

    async def _assess(self, task: Task, llm: LLM, app_id: str) -> None:
        task.tell("match")
        app = self.application(app_id)
        profile = self.person(app.person).profile
        match = await talk.assess(llm, profile, app.job, self.ui)
        with self.editing(app_id) as app:
            app.match = match

    def _run(self, app_id: str, work: Any) -> Task:
        """One piece of work at a time per application; the page can always find it again."""

        def after(task: Task) -> None:
            self.drafts.pop(app_id, None)
            with contextlib.suppress(NotFound), self.editing(app_id) as app:
                if app.task == task.id:
                    app.task = ""
                if not app.job.title:
                    app.problem = task.error

        app = self.application(app_id)
        running = self.tasks.get(app.task)
        if running and running.state == "running":
            raise Refused("still_working")
        task = self._start(work, after, app.person, app_id)
        with self.editing(app_id) as app:
            app.task, app.problem = task.id, ""
        return task

    # --- conversation ---

    def answer(
        self,
        app_id: str,
        question_id: str,
        text: str = "",
        way: Literal["say", "no", "skip"] = "say",
    ) -> Task | None:
        """Answers that need thought are thought about while the next question is already asked."""
        with self.editing(app_id) as app:
            question = self._question(app, question_id)
            self._note("answer", app, asked=question.text, said=text.strip(), way=way)
            question.answer = text.strip()
            question.heard = ""
            if way != "say" or question.answer != question.noted:
                question.via = ""  # not what the agent brought, so it is theirs alone
            question.noted = ""
            if way == "skip" or (way == "say" and not question.answer):
                question.state = "skipped"
                return None
            if question.kind == "motivation":
                app.motivation = question.answer
            elif question.kind in ("terms", "practical"):
                self._note_terms(app)
            if way == "no":
                question.state = "no"
                if question.kind in ("gap", "detail"):
                    talk.rule_out(app.match, question)
                    self._rule_out(app, question)
                return None
            question.state = "answered"
            if question.kind in ("motivation", "terms"):
                return None
            question.state = "working"
        return self._listen(app_id, question)

    def note_answer(self, app_id: str, question_id: str, words: str, via: str) -> None:
        """An agent brings what the person said. It counts once the person has confirmed it here."""
        with self.editing(app_id) as app:
            question = self._question(app, question_id)
            if question.state not in ("open", "failed", "skipped"):
                raise Refused("already_answered")
            question.noted, question.via, question.state = words.strip(), via, "open"

    @staticmethod
    def _question(app: Application, question_id: str) -> Question:
        for question in app.match.questions:
            if question.id == question_id:
                return question
        raise NotFound(question_id)

    @staticmethod
    def _note_terms(app: Application) -> None:
        app.terms = "\n".join(
            f"{q.text} {q.answer}".strip()
            for q in app.match.questions
            if q.kind in ("terms", "practical") and q.answer
        )

    def _rule_out(self, app: Application, question: Question) -> None:
        """A plain no is remembered for good: never claimed, never asked again."""
        texts = [
            r.text
            for r in app.job.requirements
            if r.id in question.requirements and (v := app.match.verdict(r.id)) and v.status == "no"
        ]
        with self.editing_person(app.person) as person:
            known = {limit.text for limit in person.profile.limits}
            for text in texts:
                if text not in known:
                    person.profile.limits.append(
                        record.Limit(id=person.profile.new_id("n"), text=text)
                    )

    def _listen(self, app_id: str, question: Question) -> Task:
        llm = self.llm()

        async def work(task: Task) -> None:
            app = self.application(app_id)
            source = self.store.add_source(
                Source(
                    id="",
                    person=app.person,
                    kind="answer",
                    name=question.text,
                    text=question.answer,
                    via=question.via,
                )
            )
            profile = self.person(app.person).profile
            heard = await talk.listen(llm, profile, app.job, question, source, self.ui)
            with self.editing_person(app.person) as person:
                done = record.apply_patch(person.profile, heard, [source], self.ui)
            with self.editing(app_id) as app:
                current = self._question(app, question.id)
                current.state, current.heard = "answered", heard.heard
                talk.update_verdicts(app.match, heard.verdicts, person.profile, done.refs)
                if heard.limits and not (done.facts or done.corrected):
                    talk.rule_out(app.match, question)
                    current.state = "no"
                self._follow_up(app, current, heard.follow_up)

        def after(task: Task) -> None:
            self._listening[app_id].discard(task.id)
            if task.state == "failed":
                with contextlib.suppress(NotFound), self.editing(app_id) as app:
                    self._question(app, question.id).state = "failed"

        task = self._start(work, after, self.application(app_id).person, app_id)
        self._listening[app_id].add(task.id)
        return task

    @staticmethod
    def _follow_up(app: Application, question: Question, text: str) -> None:
        questions = app.match.questions
        asked = sum("+" in q.id for q in questions)
        if not text.strip() or "+" in question.id or asked >= MAX_FOLLOW_UPS:
            return
        later = [i for i, q in enumerate(questions) if q.kind in ("motivation", "terms")]
        extra = Question(
            id=f"{question.id}+",
            kind="detail",
            text=text.strip(),
            requirements=question.requirements,
        )
        questions.insert(later[0] if later else len(questions), extra)

    # --- documents ---

    def brief(self, app: Application, person: Person, told: str = "") -> write.Brief:
        return write.Brief(
            profile=person.profile,
            job=app.job,
            match=app.match,
            language=app.lang,
            ui=self.ui,
            motivation=app.motivation,
            terms=app.terms,
            told=told,
            ad=app.job_text,
        )

    def write(self, app_id: str, only: DocName | None = None) -> Task:
        llm = self.llm()

        async def work(task: Task) -> None:
            task.tell("listen")
            for task_id in list(self._listening[app_id]):  # answers still being understood
                if running := self.tasks.get(task_id):
                    async for _ in running.follow():
                        pass
            app = self.application(app_id)
            person = self.person(app.person)
            brief = self.brief(app, person)
            photo = self.store.photo(person.id)
            letter: asyncio.Task[Letter] | None = None

            def begin_letter(cv: CV | None) -> None:
                nonlocal letter
                letter = asyncio.create_task(write.write_letter(llm, brief, cv))

            try:
                if only == "letter":
                    begin_letter(app.cv)
                else:
                    task.tell("cv")
                    cv = await write.write_cv(
                        llm,
                        brief,
                        self._draft(task, app_id, brief),
                        begin_letter if only is None else None,
                    )
                    cv = await asyncio.to_thread(render.trim, cv, app, person.profile, photo)
                    self._keep(app_id, "cv", cv)
                if letter:
                    task.tell("letter")
                    self._keep(app_id, "letter", await letter)
            finally:
                if letter:
                    letter.cancel()

        return self._run(app_id, work)

    def _draft(self, task: Task, app_id: str, brief: write.Brief) -> write.Partial:
        """While the model writes, the page is already being set."""

        def show(partial: dict[str, Any]) -> None:
            if cv := write.sketch(partial, brief):
                self.drafts[app_id] = cv
                task.tell(draft=task.live.get("draft", 0) + 1)

        return show

    def _keep(self, app_id: str, name: DocName, doc: CV | Letter) -> None:
        self.drafts.pop(app_id, None)
        with self.editing(app_id) as app:
            if (old := getattr(app, name)) is not None:
                self.store.remember(app_id, name, old.model_dump_json())
            setattr(app, name, doc)

    def doc(self, app: Application, name: DocName) -> CV | Letter:
        doc = app.cv if name == "cv" else app.letter
        if doc is None:
            raise NotFound(name)
        return doc

    def revise(
        self, app_id: str, name: DocName, request: str, only: str = "", via: str = ""
    ) -> Task:
        llm = self.llm()
        self.doc(self.application(app_id), name)

        async def work(task: Task) -> None:
            task.tell("revise")
            app = self.application(app_id)
            person = self.person(app.person)
            doc = self.doc(app, name)
            wish = Wish(doc=name, wish=request, line=only, via=via)
            earlier = [w for w in app.wishes if w.doc == name and w.via == via][-4:]
            source = self.store.add_source(
                Source(id="", person=person.id, kind="note", text=request)
            )
            try:
                brief = self.brief(app, person)
                done = await revise.revise(
                    llm, brief, doc, wish, earlier, source, lambda: self.person(person.id).profile
                )
            except BaseException:
                self.store.delete_source(person.id, source.id)
                raise
            if not done.learned:
                self.store.delete_source(person.id, source.id)
            else:  # what someone mentions while editing belongs in their record
                with self.editing_person(person.id) as person:
                    person.profile = done.profile
            person = self.person(person.id)  # it may have changed while the model was thinking
            wish.reply = done.reply.strip()
            before, new = revise.wording(doc), done.doc
            if changed := revise.differences(before, revise.wording(new)):
                brief = self.brief(app, person)
                if via:  # nobody is looking over an agent's shoulder, so the proofreader is
                    new = await write.finish(llm, brief, new)
                else:
                    new = write.settle(new, brief)
                if isinstance(new, CV) and new.pages:
                    photo = self.store.photo(person.id)
                    new = await asyncio.to_thread(
                        render.trim, new, app, person.profile, photo, new.pages
                    )
                self._keep(app_id, name, new)
                changed = revise.differences(before, revise.wording(new))
            above = "\n".join(render.recipient(app.job))
            if done.recipient and (lines := _address(done.recipient)) != above:
                with self.editing(app_id) as app:
                    app.job.recipient = lines
                changed.append({"id": "recipient", "before": above, "after": lines})
            with self.editing(app_id) as app:
                app.wishes = [*app.wishes, wish][-12:]
            self._note("wish", **wish.model_dump(), refused=done.refused, changes=changed)
            task.tell(reply=wish.reply, changed=len(changed), missed=bool(done.refused))

        return self._run(app_id, work)

    def edit_line(self, app_id: str, name: DocName, line_id: str, text: str) -> Application:
        """The person's own words. Kept exactly as written."""
        app = self.application(app_id)
        if name == "letter" and line_id == "recipient":
            with self.editing(app_id) as app:
                app.job.recipient = _address(text)
            self._note("by_hand", app, doc=name, changes=[])
            return app
        doc = self.doc(app, name).model_copy(deep=True)
        before = revise.wording(doc)
        if not self._put(doc, line_id, text):
            raise NotFound(line_id)
        self._note(
            "by_hand", app, doc=name, changes=revise.differences(before, revise.wording(doc))
        )
        self._keep(app_id, name, doc)
        return self.application(app_id)

    @staticmethod
    def _put(doc: CV | Letter, line_id: str, text: str) -> bool:
        text = re.sub(r"\s+", " ", text).strip()
        for line in write.lines_of(doc):
            if line.id == line_id:
                if line.text != text:
                    line.text, line.by = text, "user"
                if not text:
                    write.drop_empty(doc)
                return True
        if isinstance(doc, CV):
            for group in doc.skills:
                if group.id == line_id:
                    head, _, tail = text.rpartition(":")
                    group.label = head.strip() or group.label
                    group.items = [x.strip() for x in tail.split(",") if x.strip()]
                    group.by = "user"
                    doc.skills = [g for g in doc.skills if g.items]
                    return True
            kept = [c for c in doc.certificates if c.id != line_id]
            if len(kept) < len(doc.certificates) and not text:
                doc.certificates = kept
                return True
        return False

    def move_line(self, app_id: str, name: DocName, line_id: str, by: int) -> Application:
        doc = self.doc(self.application(app_id), name).model_copy(deep=True)
        pools: list[list[Any]] = (
            [doc.paragraphs]
            if isinstance(doc, Letter)
            else [*(s.lines for s in doc.stations), doc.skills]
        )
        for pool in pools:
            index = next((i for i, x in enumerate(pool) if x.id == line_id), None)
            if index is not None:
                target = max(0, min(len(pool) - 1, index + by))
                pool.insert(target, pool.pop(index))
                self._keep(app_id, name, doc)
                return self.application(app_id)
        raise NotFound(line_id)

    def add_line(self, app_id: str, station_id: str, fact_id: str) -> Application:
        """Put a fact from the record into the CV that the writer left out."""
        app = self.application(app_id)
        doc = self.doc(app, "cv").model_copy(deep=True)
        found = self.person(app.person).profile.facts().get(fact_id)
        station = next((s for s in doc.stations if s.station == station_id), None)  # type: ignore[union-attr]
        if not found or station is None:
            raise NotFound(fact_id)
        ids = write.fresh_ids(doc)
        station.lines.append(Line(id=ids(), text=found[0].text.rstrip("."), facts=[fact_id]))
        self._keep(app_id, "cv", doc)
        return self.application(app_id)

    def undo(self, app_id: str, name: DocName) -> Application:
        data = self.store.recall(app_id, name)
        if data is None:
            raise Refused("nothing_to_undo")
        with self.editing(app_id) as app:
            self._note("undo", app, doc=name)
            setattr(app, name, (CV if name == "cv" else Letter).model_validate_json(data))
        return self.application(app_id)

    def set_style(self, app_id: str, values: dict[str, Any]) -> Application:
        with self.editing(app_id) as app:
            style = Style.model_validate(app.style.model_dump() | values)
            style.accent = normal_hex(style.accent) or app.style.accent
            app.style = style
        return self.application(app_id)

    def set_status(self, app_id: str, status: str) -> Application:
        with self.editing(app_id) as app:
            was, app.status = (
                app.status,
                Application.model_validate(app.model_dump() | {"status": status}).status,
            )
            fresh = was == "draft" and app.status != "draft"
            if fresh:
                app.sent = now()
        if fresh:  # what was sent stays as it was sent, whatever changes later
            for name in ("letter", "cv"):
                if getattr(app, name):
                    file = self.file_name(app, name, "pdf")
                    self.store.add_file(app.person, "sent", file, self.pdf(app_id, name), app_id)
        return self.application(app_id)

    # --- paper ---

    def paper(
        self, app_id: str, name: DocName, line_id: str = "", text: str | None = None
    ) -> render.Paper:
        app = self.application(app_id)
        person = self.person(app.person)
        draft = self.drafts.get(app_id)
        doc = draft if draft and isinstance(draft, CV) == (name == "cv") else self.doc(app, name)
        if name == "letter" and line_id == "recipient" and text is not None:
            app.job.recipient = _address(text)
        elif line_id and text is not None:
            doc = doc.model_copy(deep=True)
            self._put(doc, line_id, text)
        return render.lay_out(doc, app, person.profile, self.store.photo(person.id), self._day(app))

    @staticmethod
    def _day(app: Application) -> date:
        return date.fromisoformat(app.sent[:10]) if app.sent else date.today()

    def pdf(self, app_id: str, name: DocName) -> bytes:
        return label(render.to_pdf(self.paper(app_id, name)))

    def unbacked(self, app: Application) -> list[str]:
        """What the documents say and the profile no longer does. What was sent stays as it was."""
        if app.sent:
            return []
        brief = self.brief(app, self.person(app.person))
        docs = [doc for doc in (app.cv, app.letter) if doc]
        return [text for doc in docs for text in write.unbacked(doc, brief)]

    def report(self, app_id: str) -> Report:
        app = self.application(app_id)
        cv = self.doc(app, "cv")
        profile = self.person(app.person).profile
        return inspect(self.pdf(app_id, "cv"), cv, profile, app.job, app.match)

    def file_name(self, app: Application, what: str, ending: str) -> str:
        words = {
            "cv": render.LABELS[app.lang]["cv"],
            "letter": render.LABELS[app.lang]["letter"],
            "bundle": {"de": "Bewerbung", "en": "Application"}[app.lang],
        }
        parts = [self.person(app.person).profile.contact.name, words[what], app.job.company]
        clean = [re.sub(r"[^\w-]+", "-", p).strip("-") for p in parts if p]
        return f"{'_'.join(clean)}.{ending}"

    def download(self, app_id: str, what: str, ending: str) -> tuple[str, bytes]:
        app = self.application(app_id)
        name = self.file_name(app, what, ending)
        if what == "bundle":
            labels = render.LABELS[app.lang]
            parts = [(labels[d], self.pdf(app_id, d)) for d in ("letter", "cv") if getattr(app, d)]
            for file_id in app.attachments:
                if (found := self.store.file(file_id)) and found[0] == app.person:
                    parts.append((found[1].removesuffix(".pdf"), found[2]))
            return name, bind(parts)
        doc: DocName = "cv" if what == "cv" else "letter"
        if ending == "docx":
            return name, to_docx(self.paper(app_id, doc))
        if ending == "txt":
            letter = self.doc(app, "letter")
            assert isinstance(letter, Letter)
            blocks = [letter.salutation.text, *(p.text for p in letter.paragraphs)]
            blocks.append(f"{letter.closing}\n{self.person(app.person).profile.contact.name}")
            return name, "\n\n".join(blocks).encode()
        return name, self.pdf(app_id, doc)

    def basis(self, person: Person) -> Callable[[list[str]], list[dict[str, Any]]]:
        """What a claim rests on, down to the words in the person's own file."""
        facts, sources = person.profile.facts(), {s.id: s for s in self.store.sources(person.id)}
        known = {i: (fact.text, fact.evidence) for i, (fact, _) in facts.items()}
        known |= {s.id: (s.name, s.evidence) for s in person.profile.skills}

        def quotes(evidence: list[Evidence]) -> list[dict[str, str]]:
            found = [(sources.get(e.source), e.quote) for e in evidence]
            return [
                {"source": s.name if s else "", "kind": s.kind if s else "",
                 "via": s.via if s else "", "quote": quote}
                for s, quote in found
            ]  # fmt: skip

        return lambda ids: [
            {"id": i, "text": known[i][0], "quotes": quotes(known[i][1])} for i in ids if i in known
        ]

    # --- handing a file to someone without a session ---

    def hand_out(self, app_id: str, what: str, ending: str) -> str:
        """A link that works for a quarter of an hour, for an agent that may not sign in."""
        moment = time.monotonic()
        self._handouts = {k: v for k, v in self._handouts.items() if v[3] > moment}
        ticket = secrets.token_urlsafe(24)
        self._handouts[ticket] = (app_id, what, ending, moment + HANDOUT)
        return ticket

    def collect(self, ticket: str) -> tuple[str, str, bytes]:
        found = self._handouts.get(ticket)
        if not found or found[3] < time.monotonic():
            raise NotFound(ticket)
        app_id, what, ending, _ = found
        return ending, *self.download(app_id, what, ending)

    # --- the rest ---

    def swatches(self, app: Application) -> list[str]:
        """The company's own colours first, then a few that suit any company."""
        own = [c for c in app.style.palette if colour.contrast(c, "#ffffff") > 1.15]
        return list(dict.fromkeys([*own, *PALETTE]))[:5]

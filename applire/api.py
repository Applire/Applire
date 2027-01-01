# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The HTTP face of Applire. Thin on purpose: every route is one call into the service."""

from __future__ import annotations

import io
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image as Picture
from pydantic import BaseModel, ValidationError
from starlette.middleware.gzip import GZipMiddleware

from . import __version__, agent, demo, record, render, report, suggest, update
from .access import Access, Guard, fingerprint, new_agent_key
from .agent import program
from .config import Config
from .ingest import MAX_FILE, UnreadableFile, as_portrait
from .llm import PROVIDERS, LLMError, list_models, suggest_model
from .models import (
    Application,
    Certificate,
    Contact,
    Fact,
    LanguageSkill,
    Person,
    Skill,
    now,
)
from .service import Applire, DocName, NotFound, Refused
from .store import Store
from .tasks import Task
from .web import Unreachable, web_address
from .write import lines_of

STATIC = Path(__file__).parent / "static"
MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain; charset=utf-8",
}


# --- What comes in -------------------------------------------------------------------------------


class Password(BaseModel):
    password: str


class Settings(BaseModel):
    ui: Literal["de", "en"] | None = None
    updates: Literal["on", "early", "off"] | None = None
    asked: Literal[True] | None = None  # for a star, which happens once


class ModelChoice(BaseModel):
    provider: str
    key: str = ""
    model: str = ""
    base_url: str = ""


class NewPerson(BaseModel):
    name: str = ""


class Change(BaseModel):
    id: str
    values: dict[str, Any]


class NewFact(BaseModel):
    station: str = ""
    text: str


class NewEntry(BaseModel):
    kind: Literal["skill", "language", "certificate"]
    values: dict[str, str]


class Join(BaseModel):
    gone: str
    kept: str


class Decision(BaseModel):
    """By id, never "all": something may have arrived that the person has not seen."""

    accept: list[str] = []
    decline: list[str] = []


class Resolution(BaseModel):
    conflict: str
    value: str = ""


class AnswerIn(BaseModel):
    question: str
    text: str = ""
    way: Literal["say", "no", "skip"] = "say"


class AdText(BaseModel):
    text: str = ""


class LineIn(BaseModel):
    line: str
    text: str


class MoveIn(BaseModel):
    line: str
    by: int


class AddIn(BaseModel):
    station: str
    fact: str


class ReviseIn(BaseModel):
    request: str
    line: str = ""


class ApplicationChange(BaseModel):
    status: str | None = None
    note: str | None = None
    language: Literal["de", "en"] | None = None
    attachments: list[str] | None = None
    company_address: str | None = None
    url: str | None = None
    style: dict[str, Any] | None = None


# --- What goes out ---------------------------------------------------------------------------------


def person_view(person: Person) -> dict[str, Any]:
    profile = person.profile
    return {
        **person.model_dump(exclude={"profile", "suggestions", "declined"}),
        "suggestions": [s.model_dump() for s in suggest.waiting(person)],
        "profile": {
            **profile.model_dump(exclude={"next_id"}),
            "stations": [s.model_dump() for s in record.in_order(profile.stations)],
        },
    }


def card_view(app: Application) -> dict[str, Any]:
    return {
        **app.model_dump(include={"id", "status", "created", "updated", "sent", "task", "url"}),
        "title": app.job.title,
        "company": app.job.company,
        "accent": app.style.accent,
        "ready": app.cv is not None,
        # Before the first comparison there is nothing to do but wait for it, or start it again.
        "stuck": not (app.task or app.match.verdicts or app.cv),
        "problem": app.problem,
        "questions": sum(q.state == "open" for q in app.match.questions),
        "noted": sum(bool(q.noted) for q in app.match.questions),
    }


def known_dates(values: dict[str, Any]) -> None:
    """A date nobody can read must not replace the one that was there."""
    for name in ("start", "end", "date"):
        value = str(values.get(name) or "").strip()
        if value and not record.clean_date(value):
            raise Refused("bad_date")


def create_app(
    config: Config | None = None,
    store: Store | None = None,
    leave: Callable[[], None] | None = None,
) -> FastAPI:
    """`leave` ends the program. Only the desktop app has it: elsewhere, whoever started Applire
    has a terminal or a server to stop it with."""
    config = config or Config.from_env()
    store = store or Store(config.data_dir / "applire.db")
    applire = Applire(store, config)
    access = Access(store, config)

    agents = agent.serve(applire)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with agents.router.lifespan_context(agents):
            yield
            await applire.tasks.settle()

    app = FastAPI(
        title="Applire", version=__version__, lifespan=lifespan, docs_url="/api/docs",
        openapi_url="/api/openapi.json", redoc_url=None,
    )  # fmt: skip
    app.state.applire = applire
    app.add_middleware(GZipMiddleware, minimum_size=2000)
    app.add_middleware(Guard, access=access)  # type: ignore[arg-type]

    # --- errors the person can understand ---

    @app.exception_handler(NotFound)
    async def _(_r: Request, _e: Exception) -> Response:
        return JSONResponse({"error": "not_found"}, 404)

    @app.exception_handler(Refused)
    @app.exception_handler(Unreachable)
    async def _(_r: Request, error: Refused | Unreachable) -> Response:
        return JSONResponse({"error": error.code}, 409)

    @app.exception_handler(LLMError)
    async def _(_r: Request, error: LLMError) -> Response:
        return JSONResponse({"error": error.code, "detail": error.detail}, 502)

    @app.exception_handler(UnreadableFile)
    async def _(_r: Request, error: UnreadableFile) -> Response:
        return JSONResponse({"error": error.code, "detail": error.name}, 422)

    @app.exception_handler(ValidationError)
    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValueError)
    async def _(_r: Request, _e: Exception) -> Response:
        return JSONResponse({"error": "bad_input"}, 422)

    # --- instance ---

    @app.get("/api/state")
    def state(request: Request) -> dict[str, Any]:
        inside = access.knows(request)
        view: dict[str, Any] = {
            "version": __version__,
            "ui": store.setting("ui") or "",
            "password": access.needs_password,
            "inside": inside,
        }
        if inside:
            chosen = applire.llm_settings()
            view |= {
                "configured": applire.configured,
                "fixed": bool(config.provider),
                "app": leave is not None,
                "home": "" if config.password else str(config.data_dir.absolute()),
                "llm": {k: chosen.get(k, "") for k in ("provider", "model", "base_url")},
                "providers": [
                    {"id": p.id, "name": p.name, "needs_key": p.needs_key, "region": p.region,
                     "beta": not p.proven}
                    for p in PROVIDERS.values()
                ],
                "people": [
                    {"id": p.id, "name": p.name, "has_photo": p.has_photo, "task": p.task,
                     "empty": p.profile.is_empty, "example": p.id == store.setting("example")}
                    for p in store.people()
                ],
                "usage": store.usage(),
                "updates": store.setting("updates") or "",
                "asked": bool(store.setting("asked")),
                "system": report.system(),
            }  # fmt: skip
        return view

    @app.post("/api/login")
    async def login(body: Password, request: Request) -> Response:
        return await access.sign_in(body.password, request)

    @app.post("/api/logout")
    def logout(request: Request) -> Response:
        return access.sign_out(request)

    @app.put("/api/settings")
    def settings(body: Settings) -> dict[str, bool]:
        if body.ui:
            store.set_setting("ui", body.ui)
        if body.updates:
            update.choose(store, body.updates)
        if body.asked:
            store.set_setting("asked", True)
        return {"ok": True}

    @app.get("/api/update")
    async def newer_version(now: bool = False) -> dict[str, Any]:
        found = await update.newer(store, as_app=leave is not None, now=now)
        return {"newer": found.model_dump() if found else None}

    @app.post("/api/quit")
    def leave_now() -> dict[str, bool]:
        if leave is None:
            raise NotFound("quit")
        leave()
        return {"ok": True}

    def with_key(body: ModelChoice) -> ModelChoice:
        """An empty key means: the one we already have for this provider."""
        if config.provider:
            raise Refused("fixed_by_operator")
        if body.provider not in PROVIDERS:
            raise Refused("bad_input")
        old = applire.llm_settings()
        same = (old.get("provider"), old.get("base_url", "")) == (body.provider, body.base_url)
        if not body.key and same:
            body.key = old.get("key", "")
        return body

    @app.post("/api/models")
    async def models(body: ModelChoice) -> dict[str, Any]:
        body = with_key(body)
        found = await list_models(body.provider, body.key, body.base_url)
        return {"models": found, "suggested": suggest_model(body.provider, found)}

    @app.put("/api/llm")
    async def choose_model(body: ModelChoice) -> dict[str, bool]:
        choice = with_key(body).model_dump()
        await applire.try_model(choice)
        store.set_setting("llm", choice)
        return {"ok": True}

    @app.post("/api/demo")
    def add_demo() -> dict[str, str]:
        person_id, app_id = demo.load(store, store.setting("ui") or "de")
        store.set_setting("example", person_id)
        return {"person": person_id, "application": app_id}

    # --- tasks ---

    @app.get("/api/tasks/{task_id}")
    async def follow(task_id: str) -> Response:
        task = applire.tasks.get(task_id)
        if task is None:
            return JSONResponse({"error": "not_found"}, 404)

        async def events() -> AsyncIterator[str]:
            async for view in task.follow():
                yield f"data: {json.dumps(view, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )

    def started(task: Task | None) -> dict[str, str]:
        return {"task": task.id if task else ""}

    # --- people ---

    @app.post("/api/people")
    def add_person(body: NewPerson) -> dict[str, Any]:
        return person_view(store.add_person(body.name.strip()))

    @app.get("/api/people/{person_id}")
    def get_person(person_id: str) -> dict[str, Any]:
        person = applire.person(person_id)
        sources = store.sources(person_id)
        return person_view(person) | {
            "sources": {
                s.id: {"kind": s.kind, "name": s.name, "via": s.via, "created": s.created}
                for s in sources
            },
            "attachments": store.files(person_id, "attachment"),
            "agents": store.agents(person_id),
        }

    @app.post("/api/people/{person_id}/agents")
    def add_agent(person_id: str, body: NewPerson) -> dict[str, Any]:
        applire.person(person_id)
        if not body.name.strip():
            raise Refused("bad_input")
        key = new_agent_key()
        agent = store.add_agent(person_id, body.name.strip()[:40], fingerprint(key))
        # With a password this may be a server, and its paths mean nothing where the agent runs.
        return {"agent": agent, "key": key, "program": "" if config.password else program()}

    @app.delete("/api/people/{person_id}/agents/{agent_id}")
    def delete_agent(person_id: str, agent_id: str) -> dict[str, bool]:
        if not store.delete_agent(person_id, agent_id):
            raise NotFound(agent_id)
        return {"ok": True}

    @app.delete("/api/people/{person_id}")
    def delete_person(person_id: str) -> dict[str, bool]:
        applire.person(person_id)
        store.delete_person(person_id)
        return {"ok": True}

    @app.get("/api/people/{person_id}/report")
    def fault_report(person_id: str) -> Response:
        """Made here and looked into by the person. Whether it goes to anyone is up to them."""
        content = report.report(config, store, applire.person(person_id).id)
        return attachment(report.file_name(), content, "application/zip")

    @app.get("/api/people/{person_id}/export")
    def export(person_id: str) -> Response:
        person = applire.person(person_id)
        data = {
            "applire": __version__,
            "exported": now(),
            "person": person.model_dump(),
            "sources": [s.model_dump() for s in store.sources(person_id)],
            "applications": [a.model_dump() for a in store.applications(person_id)],
        }
        content = json.dumps(data, ensure_ascii=False, indent=2).encode()
        return attachment(f"applire-{person.name or 'export'}.json", content, "application/json")

    @app.post("/api/people/{person_id}/files")
    async def upload(person_id: str, files: list[UploadFile] = File()) -> dict[str, str]:
        content = [(f.filename or "?", await f.read(MAX_FILE + 1)) for f in files[:20]]
        return started(applire.import_files(person_id, content))

    @app.get("/api/people/{person_id}/photo")
    def photo(person_id: str) -> Response:
        data = store.photo(person_id)
        if not data:
            raise NotFound("photo")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

    @app.put("/api/people/{person_id}/photo")
    async def set_photo(person_id: str, file: UploadFile = File()) -> dict[str, bool]:
        applire.person(person_id)
        content = await file.read(MAX_FILE + 1)
        try:
            with Picture.open(io.BytesIO(content)) as picture:
                portrait = as_portrait(picture)
        except (OSError, Picture.DecompressionBombError) as error:
            raise UnreadableFile(file.filename or "?") from error
        store.set_photo(person_id, portrait)
        return {"ok": True}

    @app.delete("/api/people/{person_id}/photo")
    def delete_photo(person_id: str) -> dict[str, bool]:
        store.set_photo(person_id, None)
        return {"ok": True}

    @app.patch("/api/people/{person_id}/contact")
    def change_contact(person_id: str, body: Contact) -> dict[str, Any]:
        with applire.editing_person(person_id) as person:
            person.profile.contact = body
            person.name = body.name or person.name
        return person_view(applire.person(person_id))

    @app.patch("/api/people/{person_id}/record")
    def change_record(person_id: str, body: Change) -> dict[str, Any]:
        known_dates(body.values)
        with applire.editing_person(person_id) as person:
            if not record.change(person.profile, body.id, body.values):
                raise NotFound(body.id)
        return person_view(applire.person(person_id))

    @app.delete("/api/people/{person_id}/record/{thing_id}")
    def remove_record(person_id: str, thing_id: str) -> dict[str, Any]:
        applire.remove(person_id, thing_id)
        return person_view(applire.person(person_id))

    @app.post("/api/people/{person_id}/restore")
    def restore_record(person_id: str) -> dict[str, Any]:
        applire.restore(person_id)
        return person_view(applire.person(person_id))

    @app.post("/api/people/{person_id}/facts")
    def add_fact(person_id: str, body: NewFact) -> dict[str, Any]:
        if not body.text.strip():
            raise Refused("bad_input")
        with applire.editing_person(person_id) as person:
            station = person.profile.station(body.station)
            facts = station.facts if station else person.profile.general
            facts.append(Fact(id=person.profile.new_id("f"), text=body.text.strip()))
        return person_view(applire.person(person_id))

    @app.post("/api/people/{person_id}/entries")
    def add_entry(person_id: str, body: NewEntry) -> dict[str, Any]:
        if not body.values.get("name", "").strip():
            raise Refused("bad_input")
        known_dates(body.values)
        with applire.editing_person(person_id) as person:
            profile = person.profile
            if body.kind == "skill":
                new = Skill(id=profile.new_id("k"), name="")
                profile.skills.append(new)
            elif body.kind == "language":
                new = LanguageSkill(id=profile.new_id("s"), name="")
                profile.languages.append(new)
            else:
                new = Certificate(id=profile.new_id("c"), name="")
                profile.certificates.append(new)
            record.change(profile, new.id, {k: v.strip() for k, v in body.values.items()})
        return person_view(applire.person(person_id))

    @app.post("/api/people/{person_id}/merge")
    def merge(person_id: str, body: Join) -> dict[str, Any]:
        applire.merge(person_id, body.gone, body.kept)
        return person_view(applire.person(person_id))

    @app.post("/api/people/{person_id}/suggestions")
    def decide(person_id: str, body: Decision) -> dict[str, Any]:
        complete = applire.decide(person_id, body.accept, body.decline)
        return get_person(person_id) | {"complete": complete}  # their words are a new source

    @app.post("/api/people/{person_id}/conflicts")
    def settle(person_id: str, body: Resolution) -> dict[str, Any]:
        with applire.editing_person(person_id) as person:
            if not record.resolve(person.profile, body.conflict, body.value, applire.ui):
                raise NotFound(body.conflict)
        return person_view(applire.person(person_id))

    @app.post("/api/people/{person_id}/attachments")
    async def attach(person_id: str, file: UploadFile = File()) -> dict[str, str]:
        applire.person(person_id)
        content = await file.read(MAX_FILE + 1)
        name = file.filename or "Anlage.pdf"
        if len(content) > MAX_FILE:
            raise UnreadableFile(name, "too_big")
        if not content.startswith(b"%PDF"):
            raise UnreadableFile(name, "only_pdf")
        return {"id": store.add_file(person_id, "attachment", name, content)}

    @app.delete("/api/files/{file_id}")
    def delete_file(file_id: str) -> dict[str, bool]:
        store.delete_file(file_id)
        return {"ok": True}

    @app.get("/api/files/{file_id}")
    def get_file(file_id: str) -> Response:
        found = store.file(file_id)
        if not found:
            raise NotFound(file_id)
        return attachment(found[1], found[2], MIME["pdf"])

    # --- applications ---

    def app_view(app_id: str) -> dict[str, Any]:
        found = applire.application(app_id)
        return {
            **found.model_dump(exclude={"cv", "letter"}),
            "lang": found.lang,
            "has": {"cv": found.cv is not None, "letter": found.letter is not None},
            "unbacked": applire.unbacked(found),
            "undo": {d: store.undo_depth(app_id, d) for d in ("cv", "letter")},
            "swatches": applire.swatches(found),
            "sent_files": store.files(found.person, "sent", app_id),
        }

    @app.get("/api/people/{person_id}/applications")
    def applications(person_id: str) -> list[dict[str, Any]]:
        return [card_view(a) for a in store.applications(person_id)]

    @app.post("/api/people/{person_id}/applications")
    async def add_application(
        person_id: str, text: str = Form(""), file: UploadFile | None = File(None)
    ) -> dict[str, Any]:
        given = (file.filename or "?", await file.read(MAX_FILE + 1)) if file else None
        return app_view(applire.add_application(person_id, text, file=given).id)

    @app.get("/api/applications/{app_id}")
    def get_application(app_id: str) -> dict[str, Any]:
        return app_view(app_id)

    @app.patch("/api/applications/{app_id}")
    def change_application(app_id: str, body: ApplicationChange) -> dict[str, Any]:
        url = None if body.url is None else web_address(body.url)
        if body.style is not None:
            applire.set_style(app_id, body.style)
        if body.status is not None:
            applire.set_status(app_id, body.status)
        with applire.editing(app_id) as found:
            if body.note is not None:
                found.note = body.note
            if body.language is not None:
                found.language = body.language
            if body.attachments is not None:
                found.attachments = body.attachments
            if body.company_address is not None:
                found.job.company_address = body.company_address
            if url is not None:
                found.url = url
        return app_view(app_id)

    @app.delete("/api/applications/{app_id}")
    def delete_application(app_id: str) -> dict[str, bool]:
        applire.application(app_id)
        store.delete_application(app_id)
        return {"ok": True}

    @app.post("/api/applications/{app_id}/prepare")
    async def prepare(app_id: str, body: AdText) -> dict[str, str]:
        return started(applire.prepare_again(app_id, body.text))

    @app.post("/api/applications/{app_id}/answer")
    async def answer(app_id: str, body: AnswerIn) -> dict[str, Any]:
        task = applire.answer(app_id, body.question, body.text, body.way)
        return started(task) | {"application": app_view(app_id)}

    @app.post("/api/applications/{app_id}/write")
    async def write(app_id: str, only: DocName | None = None) -> dict[str, str]:
        return started(applire.write(app_id, only))

    # --- documents ---

    @app.get("/api/applications/{app_id}/report")
    def ats_report(app_id: str) -> dict[str, Any]:
        return applire.report(app_id).model_dump()

    def paper_view(app_id: str, doc: DocName, paper: render.Paper) -> dict[str, Any]:
        found = applire.application(app_id)
        person = applire.person(found.person)
        basis = applire.basis(person)
        lines: dict[str, Any] = {}
        content = found.cv if doc == "cv" else found.letter
        for line in lines_of(content) if content else []:
            lines[line.id] = {"text": line.text, "by": line.by, "facts": basis(line.facts)}
        if doc == "letter":
            text = "\n".join(render.recipient(found.job))
            by = "user" if found.job.recipient else "ai"
            lines["recipient"] = {"text": text, "by": by, "facts": [], "block": True}
        for group in found.cv.skills if found.cv and doc == "cv" else []:
            text = f"{group.label}: {', '.join(group.items)}"
            lines[group.id] = {"text": text, "by": group.by, "facts": basis(group.facts)}
        for item in found.cv.certificates if found.cv and doc == "cv" else []:
            lines[item.id] = {"text": item.name, "by": "ai", "facts": [], "fixed": True}
        unused = []
        if found.cv and doc == "cv":
            used = {i for line in lines_of(found.cv) for i in line.facts}
            shown = {s.station for s in found.cv.stations}
            unused = [
                {"station": s.id, "title": s.title, "organisation": s.organisation,
                 "facts": [{"id": f.id, "text": f.text} for f in s.facts if f.id not in used]}
                for s in record.in_order(person.profile.stations)
                if s.id in shown
            ]  # fmt: skip
        return {
            "key": paper.key,
            "pages": len(paper.pages),
            "boxes": [b.__dict__ for b in paper.boxes],
            "lines": lines,
            "unused": unused,
        }

    @app.get("/api/applications/{app_id}/{doc}/paper")
    def paper(app_id: str, doc: DocName) -> dict[str, Any]:
        return paper_view(app_id, doc, applire.paper(app_id, doc))

    @app.post("/api/applications/{app_id}/{doc}/preview")
    def preview(app_id: str, doc: DocName, body: LineIn) -> dict[str, Any]:
        found = applire.paper(app_id, doc, body.line, body.text)
        return {
            "key": found.key,
            "pages": len(found.pages),
            "boxes": [b.__dict__ for b in found.boxes],
        }

    @app.get("/api/paper/{key}/{number}.svg")
    def page(key: str, number: int) -> Response:
        found = render.cached(key)
        if not found or not 1 <= number <= len(found.pages):
            raise NotFound(key)
        headers = {"Cache-Control": "private, max-age=86400, immutable"}
        return Response(found.pages[number - 1], media_type="image/svg+xml", headers=headers)

    @app.patch("/api/applications/{app_id}/{doc}/line")
    def edit_line(app_id: str, doc: DocName, body: LineIn) -> dict[str, Any]:
        applire.edit_line(app_id, doc, body.line, body.text)
        return app_view(app_id)

    @app.post("/api/applications/{app_id}/{doc}/move")
    def move_line(app_id: str, doc: DocName, body: MoveIn) -> dict[str, Any]:
        applire.move_line(app_id, doc, body.line, body.by)
        return app_view(app_id)

    @app.post("/api/applications/{app_id}/cv/add")
    def add_line(app_id: str, body: AddIn) -> dict[str, Any]:
        applire.add_line(app_id, body.station, body.fact)
        return app_view(app_id)

    @app.post("/api/applications/{app_id}/{doc}/undo")
    def undo(app_id: str, doc: DocName) -> dict[str, Any]:
        applire.undo(app_id, doc)
        return app_view(app_id)

    @app.post("/api/applications/{app_id}/{doc}/revise")
    async def revise(app_id: str, doc: DocName, body: ReviseIn) -> dict[str, str]:
        if not body.request.strip():
            raise Refused("bad_input")
        return started(applire.revise(app_id, doc, body.request.strip(), body.line))

    @app.get("/api/applications/{app_id}/download/{what}.{ending}")
    def download(
        app_id: str, what: Literal["cv", "letter", "bundle"], ending: Literal["pdf", "docx", "txt"]
    ) -> Response:
        name, content = applire.download(app_id, what, ending)
        return attachment(name, content, MIME[ending])

    @app.get("/api/handout/{ticket}")
    def handout(ticket: str) -> Response:
        ending, name, content = applire.collect(ticket)
        return attachment(name, content, MIME[ending])

    # --- for agents ---

    app.router.routes.extend(agents.routes)

    # --- the page itself ---

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown(rest: str) -> Response:
        return JSONResponse({"error": "not_found"}, 404)

    if STATIC.exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

        @app.get("/{path:path}")
        def index(path: str) -> Response:
            file = (STATIC / path).resolve()
            if path and file.is_file() and file.is_relative_to(STATIC.resolve()):
                return FileResponse(file)
            return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def attachment(name: str, content: bytes, mime: str) -> Response:
    plain = name.encode("ascii", "ignore").decode().replace('"', "")
    value = f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"
    return Response(content, media_type=mime, headers={"Content-Disposition": value})

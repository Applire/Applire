# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An agent carries words. These tests try to make it the source of them."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI
from mcp import Client as McpClient
from mcp.client.streamable_http import streamable_http_client

from applire import agent as door
from applire.api import create_app
from applire.config import Config

from .conftest import AD_TEXT, CV_TEXT, Script

WORDS = "Ja, ich habe die Teamleiterin im Urlaub vertreten."
GAP_SAP, GAP_LEAD, MOTIVATION = "q1", "q2", "q3"


class World:
    """Applire with one person in it, seen from the browser and from an agent."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.applire = app.state.applire
        self.web = self.http()
        self.person = ""
        self.key = ""

    def http(self, **headers: str) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(self.app), base_url="http://localhost", headers=headers
        )

    async def ok(self, method: str, path: str, **more: Any) -> Any:
        response = await self.web.request(method, "/api" + path, **more)
        assert response.status_code == 200, response.text
        await self.applire.tasks.settle()
        return response.json()

    async def new_person(self) -> tuple[str, str]:
        person = (await self.ok("POST", "/people", json={"name": ""}))["id"]
        files = [("files", ("cv.txt", CV_TEXT.encode()))]
        await self.ok("POST", f"/people/{person}/files", files=files)
        key = (await self.ok("POST", f"/people/{person}/agents", json={"name": "kAIle"}))["key"]
        return person, key

    @asynccontextmanager
    async def agent(self, key: str = "") -> AsyncIterator[Agent]:
        async with (
            self.http(Authorization=f"Bearer {key or self.key}") as http,
            McpClient(streamable_http_client("http://localhost/mcp", http_client=http)) as client,
        ):
            yield Agent(client)


class Agent:
    def __init__(self, client: McpClient) -> None:
        self.client = client

    async def __call__(self, tool: str, **arguments: Any) -> dict[str, Any]:
        result = await self.client.call_tool(f"applire_{tool}", arguments)
        text = result.content[0].text  # type: ignore[union-attr]
        assert not result.is_error, text
        return json.loads(text)

    async def refused(self, tool: str, **arguments: Any) -> str:
        result = await self.client.call_tool(f"applire_{tool}", arguments)
        assert result.is_error
        return result.content[0].text  # type: ignore[union-attr]


@pytest.fixture
def world(config: Config, llm: Script) -> Callable[[], Any]:
    @asynccontextmanager
    async def build() -> AsyncIterator[World]:
        app = create_app(config)
        async with app.router.lifespan_context(app):
            world = World(app)
            world.person, world.key = await world.new_person()
            yield world
            await world.web.aclose()

    return build


async def test_from_an_ad_to_a_finished_application(world: Any, llm: Script) -> None:
    async with world() as here, here.agent() as agent:
        assert "Never answer a question about the person yourself" in agent.client.instructions
        career = await agent("overview")
        assert career["career"][0]["organisation"] == "Rheinstrom AG"
        assert "0151" not in json.dumps(career), "an agent does not need the phone number"

        job = await agent("add_job", ad=AD_TEXT)
        app = job["application"]
        assert job["stage"] == "questions"
        assert "SAP IS-U" in job["questions"][0]["ask"]
        assert {r["standing"] for r in job["ad"]["requirements"]} >= {"open"}

        noted = await agent(
            "note_answer", application=app, question=job["questions"][1]["question"], words=WORDS
        )
        assert noted["questions"][1]["noted"] == WORDS
        assert "confirm" in noted["next"]

        papers = await agent("write_documents", application=app)
        assert "Rund 40 Reklamationen am Tag bearbeitet" in json.dumps(papers, ensure_ascii=False)
        assert "not confirmed" in papers["note"]

        proof = await agent("read_documents", application=app, evidence=True)
        line = proof["cv"]["stations"][0]["lines"][0]
        assert line["rests_on"] == ["Reklamationen bearbeitet, rund 40 am Tag"]

        file = await agent("download", application=app)
        async with here.http() as stranger:
            assert (await stranger.get(file["link"])).content.startswith(b"%PDF")
        assert (await agent("set_status", application=app, status="sent"))["sent"]


async def test_what_an_agent_says_counts_only_once_the_person_agrees(
    world: Any, llm: Script
) -> None:
    async with world() as here, here.agent() as agent:
        job = await agent("add_job", ad=AD_TEXT)
        app, question = job["application"], job["questions"][1]["question"]
        await agent("note_answer", application=app, question=question, words=WORDS)

        assert not [c for c in llm.calls if c.task == "answer"]
        texts = [f.text for f, _ in here.applire.person(here.person).profile.facts().values()]
        assert "Teamleitung im Urlaub vertreten" not in texts
        await agent("write_documents", application=app)
        assert all("im Urlaub vertreten" not in c.user for c in llm.calls if c.task != "answer")

        # The person reads it in Applire and confirms.
        await here.ok(
            "POST", f"/applications/{app}/answer", json={"question": question, "text": WORDS}
        )
        profile = (await here.ok("GET", f"/people/{here.person}"))["profile"]
        assert "Teamleitung im Urlaub vertreten" in json.dumps(profile, ensure_ascii=False)
        source = here.applire.store.sources(here.person)[-1]
        assert (source.kind, source.via) == ("answer", "kAIle")
        assert "answered" in await agent.refused(
            "note_answer", application=app, question=question, words="Nein"
        )


async def test_what_the_person_corrects_is_theirs_alone(world: Any) -> None:
    async with world() as here, here.agent() as agent:
        job = await agent("add_job", ad=AD_TEXT)
        app, question = job["application"], job["questions"][1]["question"]
        await agent(
            "note_answer", application=app, question=question, words="Ich habe 60 Leute geführt."
        )
        await here.ok(
            "POST", f"/applications/{app}/answer", json={"question": question, "text": WORDS}
        )
        source = here.applire.store.sources(here.person)[-1]
        assert (source.text, source.via) == (WORDS, "")


async def test_a_wish_cannot_smuggle_in_facts(world: Any, llm: Script) -> None:
    async with world() as here, here.agent() as agent:
        app = (await agent("add_job", ad=AD_TEXT))["application"]
        await agent("write_documents", application=app)
        mine = here.applire.application(app).cv.stations[0].lines[1].id
        await here.ok(
            "PATCH",
            f"/applications/{app}/cv/line",
            json={"line": mine, "text": "Von Hand geschrieben"},
        )
        first = here.applire.application(app).cv.stations[0].lines[0].id
        llm.replies["revise"] = {
            "edits": [
                {"id": first, "text": "60 Leute geführt", "facts": ["told"]},
                {"id": mine, "text": "Überschrieben", "facts": ["f3"]},
            ],
            "additions": [
                {"after": first, "text": "SAP IS-U eingeführt", "facts": ["told"]},
                {"after": first, "text": "Bereichsleiterin", "facts": []},
            ],
            "learned": [{"kind": "fact", "text": "60 Leute geführt", "level": "", "about": ""}],
            "skills_place": "as_it_is",
            "most_pages": 0,
            "reply": "Erledigt.",
        }
        wish = "Schreib, dass sie 60 Leute geführt und SAP IS-U eingeführt hat"
        after = json.dumps(
            await agent("change_document", application=app, document="cv", wish=wish),
            ensure_ascii=False,
        )
        for invented in ("60 Leute", "SAP IS-U ein", "Bereichsleiterin", "Überschrieben"):
            assert invented not in after
        assert "Von Hand geschrieben" in after
        assert not [s for s in here.applire.store.sources(here.person) if s.kind == "note"]

        llm.replies["revise"] = {
            "edits": [{"id": first, "text": "Reklamationen bearbeitet, rund 60 am Tag", "facts": ["f2"]}],
            "additions": [], "learned": [], "skills_place": "as_it_is", "most_pages": 0, "reply": "",
        }  # fmt: skip
        after = await agent(
            "change_document", application=app, document="cv", wish="Mach 60 daraus"
        )
        assert "60" not in json.dumps(after["cv"])


async def test_an_agent_sees_only_its_own_person(world: Any) -> None:
    async with world() as here:
        _, other = await here.new_person()
        async with here.agent() as mine, here.agent(other) as theirs:
            app = (await mine("add_job", ad=AD_TEXT))["application"]
            assert "applications" not in await theirs("overview")
            for tool in ("read_application", "read_documents", "write_documents", "download"):
                assert "nothing here" in await theirs.refused(tool, application=app)
            assert "nothing here" in await mine.refused("read_application", application="nope")


async def test_only_with_a_key_and_only_as_long_as_it_is_valid(world: Any) -> None:
    async with world() as here:
        hello = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        for headers in (
            {},
            {"Authorization": "Bearer nope"},
            {"Authorization": f"Basic {here.key}"},
        ):
            assert (await here.web.post("/mcp", json=hello, headers=headers)).status_code == 401
        good = {"Authorization": f"Bearer {here.key}"}
        page = {**good, "Origin": "https://evil.example"}
        assert (await here.web.post("/mcp", json=hello, headers=page)).status_code == 403
        rebound = {**good, "Host": "evil.example"}
        assert (await here.web.post("/mcp", json=hello, headers=rebound)).status_code == 403

        known = (await here.ok("GET", f"/people/{here.person}"))["agents"]
        assert here.key not in json.dumps(known)
        await here.ok("DELETE", f"/people/{here.person}/agents/{known[0]['id']}")
        assert (await here.web.post("/mcp", json=hello, headers=good)).status_code == 401


async def test_a_loop_does_not_empty_the_account(world: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(door, "A_DAY", 2)
    async with world() as here, here.agent() as agent:
        app = (await agent("add_job", ad=AD_TEXT))["application"]
        await agent("write_documents", application=app)
        assert "last one" in await agent.refused("write_documents", application=app)


async def test_a_page_that_cannot_be_read_leaves_nothing_behind(world: Any) -> None:
    async with world() as here, here.agent() as agent:
        assert "text of the ad" in await agent.refused("add_job", ad="http://127.0.0.1/ad")
        assert "applications" not in await agent("overview")


async def test_links_to_files_expire(world: Any, monkeypatch: Any) -> None:
    async with world() as here, here.agent() as agent:
        app = (await agent("add_job", ad=AD_TEXT))["application"]
        await agent("write_documents", application=app)
        monkeypatch.setattr("applire.service.HANDOUT", -1)
        link = (await agent("download", application=app, what="cv"))["link"]
        assert (await here.web.get(link)).status_code == 404


async def test_reading_waits_until_the_whole_application_is_there(
    world: Any, llm: Script, monkeypatch: Any
) -> None:
    release = asyncio.Event()
    stream = llm._stream

    async def slow(call: Any, *rest: Any) -> Any:
        if call.task == "letter":
            await release.wait()
        return await stream(call, *rest)

    async with world() as here, here.agent() as agent:
        app = (await agent("add_job", ad=AD_TEXT))["application"]
        monkeypatch.setattr(llm, "_stream", slow)
        monkeypatch.setattr(door, "PATIENCE", 0.3)
        assert (await agent("write_documents", application=app))["stage"] == "working"
        assert "still working" in await agent.refused("read_documents", application=app)
        monkeypatch.setattr(door, "PATIENCE", 20)
        asyncio.get_running_loop().call_later(0.3, release.set)
        assert (await agent("read_application", application=app))["stage"] == "written"
        assert (await agent("read_documents", application=app))["letter"]

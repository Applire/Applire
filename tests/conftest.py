# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One person, one ad and a model that says what a test tells it to say."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from applire import service
from applire.api import create_app
from applire.config import Config
from applire.llm import LLM, Call, LLMError, Usage

CV_TEXT = """Lena Brandt
lena.brandt@example.org, 0151 5550100
Hauptstr. 5, 50667 Köln

Kundenberaterin, Rheinstrom AG, Köln, 03/2019 bis heute
Reklamationen bearbeitet, rund 40 am Tag
Drei Auszubildende angeleitet
Einführung von Zendesk mit begleitet

Verkäuferin, Modehaus Linde, Bonn, 2015 bis 2019
Kasse und Beratung
"""

AD_TEXT = """Teamleitung Kundenservice (m/w/d)

Lichtblau Energie eG, Münster

Deine Aufgaben
- Du führst ein Team von 11 Leuten
- Du bearbeitest schwierige Beschwerden

Dein Profil
- Erste Führungserfahrung
- Kenntnisse in SAP IS-U

Ansprechpartner ist Lars Overbeck, Kennziffer LB-7.
"""


def fact(ref: str, text: str, quote: str) -> dict[str, Any]:
    return {"ref": ref, "text": text, "evidence": [{"source": "$file", "quote": quote}]}


ABSORB = {
    "contact": {
        "name": "Lena Brandt", "email": "lena.brandt@example.org", "phone": "0151 5550100",
        "street": "Hauptstr. 5", "city": "50667 Köln",
    },
    "new_stations": [
        {
            "ref": "a", "kind": "work", "title": "Kundenberaterin", "organisation": "Rheinstrom AG",
            "location": "Köln", "start": "2019-03", "end": "now",
            "facts": [
                fact("a1", "Rund 40 Reklamationen am Tag bearbeitet", "Reklamationen bearbeitet, rund 40 am Tag"),
                fact("a2", "Drei Auszubildende angeleitet", "Drei Auszubildende angeleitet"),
                fact("a3", "Einführung von Zendesk begleitet", "Einführung von Zendesk mit begleitet"),
                fact("a4", "Umsatz um 30 % gesteigert", "Umsatz um 30 % gesteigert"),
            ],
        },
        {
            "ref": "b", "kind": "work", "title": "Verkäuferin", "organisation": "Modehaus Linde",
            "location": "Bonn", "start": "2015", "end": "2019",
            "facts": [fact("b1", "Kasse und Beratung", "Kasse und Beratung")],
        },
    ],
    "skills": [{"name": "Zendesk", "group": "Werkzeuge", "evidence": [{"source": "$file", "quote": "Zendesk"}]}],
    "languages": [{"name": "Deutsch", "level": "Muttersprache"}],
}  # fmt: skip

JOB = {
    "ad": [{"first": 1, "last": 999}],
    "title": "Teamleitung Kundenservice", "company": "Lichtblau Energie eG", "client": "", "company_address": "",
    "website": "", "location": "Münster", "language": "de", "formal": False, "reference": "LB-7",
    "contact": {"name": "Lars Overbeck", "salutation": "Herr", "email": ""},
    "essence": "Leads the service team.",
    "requirements": [
        {"label": "Führung", "text": "Erste Führungserfahrung", "quote": "Erste Führungserfahrung", "must": True, "keywords": ["Führungserfahrung"]},
        {"label": "Beschwerden", "text": "Schwierige Beschwerden", "quote": "Du bearbeitest schwierige Beschwerden", "must": True, "keywords": ["Beschwerden"]},
        {"label": "SAP IS-U", "text": "SAP IS-U", "quote": "Kenntnisse in SAP IS-U", "must": False, "keywords": ["SAP IS-U"]},
    ],
    "hooks": ["Genossenschaft"], "asks_salary": False, "asks_start": False,
}  # fmt: skip

MATCH = {
    "summary": "Viel Praxis mit Beschwerden.",
    "verdicts": [
        {"requirement": "r1", "status": "partly", "facts": ["f3"], "note": "Azubis angeleitet"},
        {"requirement": "r2", "status": "yes", "facts": ["f2"], "note": ""},
        {"requirement": "r3", "status": "open", "facts": [], "note": ""},
    ],
    "questions": [
        {"kind": "gap", "text": "Hast du schon mit SAP IS-U gearbeitet?", "requirements": ["r3"], "starters": []},
        {"kind": "gap", "text": "Hast du schon ein Team vertreten?", "requirements": ["r1"], "starters": ["Im Urlaub"]},
    ],
}  # fmt: skip


class Script(LLM):
    """Answers by task. An entry is a reply, a function of the call, or an error to raise."""

    model = "scripted"

    def __init__(self) -> None:
        super().__init__()
        self.replies: dict[str, Any] = {
            "absorb": ABSORB, "compare": {}, "job": JOB, "match": MATCH, "answer": self.listen, "cv": self.cv,
            "letter": self.letter, "proof": {"corrections": []},
            "try": {"sentence": "Viel Glück bei deiner Bewerbung!"},
            "revise": {"edits": [], "additions": [], "learned": [], "skills_place": "as_it_is", "most_pages": 0, "reply": "Nichts zu tun."},
        }  # fmt: skip
        self.calls: list[Call] = []

    async def _stream(
        self, call: Call, schema: dict[str, Any], on_text: Callable[[str], None], hint: str
    ) -> tuple[str, Usage]:
        self.calls.append(call)
        reply = self.replies[call.task]
        if callable(reply):
            reply = reply(call)
        if isinstance(reply, LLMError):
            raise reply
        text = json.dumps(reply, ensure_ascii=False)
        if call.task == "absorb":
            source = call.user.split('<source id="')[1].split('"')[0]
            text = text.replace("$file", source)
        for end in range(200, len(text), 200):
            on_text(text[:end])
        return text, Usage(100, 50)

    @staticmethod
    def listen(call: Call) -> dict[str, Any]:
        source = call.user.split('<source id="')[1].split('"')[0]
        quote = "Teamleiterin im Urlaub vertreten"
        added = {
            "station": "p1",
            "ref": "n",
            "text": "Teamleitung im Urlaub vertreten",
            "evidence": [{"source": source, "quote": quote}],
        }
        return {
            "added_facts": [added], "heard": "Du hast die Teamleitung vertreten.", "follow_up": "",
            "verdicts": [{"requirement": "r1", "status": "yes", "facts": ["n"], "note": "Vertretung"}],
        }  # fmt: skip

    @staticmethod
    def cv(_: Call) -> dict[str, Any]:
        return {
            "angle": "",
            "headline": {"text": "Kundenberaterin mit Erfahrung in der Anleitung", "facts": ["p1"]},
            "summary": {"text": "Seit 2019 im Kundenservice der Rheinstrom AG.", "facts": ["p1"]},
            "stations": [
                {
                    "station": "p1", "title": "",
                    "lines": [
                        {"text": "Rund 40 Reklamationen am Tag bearbeitet", "facts": ["f2"], "weight": 3},
                        {"text": "Drei Auszubildende angeleitet", "facts": ["f3"], "weight": 2},
                    ],
                },
                {"station": "p5", "title": "", "lines": [{"text": "Kasse und Beratung", "facts": ["f6"], "weight": 1}]},
            ],
            "skills": [{"label": "Werkzeuge", "items": [{"name": "Zendesk", "facts": ["f4"]}, {"name": "SAP IS-U", "facts": ["f2"]}, {"name": "Salesforce", "facts": []}]}], "languages": [], "certificates": [],
        }  # fmt: skip

    @staticmethod
    def letter(_: Call) -> dict[str, Any]:
        return {
            "subject": "Bewerbung als Teamleitung Kundenservice, LB-7",
            "salutation": "Hallo Lars Overbeck,",
            "paragraphs": [
                {"text": "rund 40 Reklamationen am Tag bearbeite ich bei der Rheinstrom AG.", "facts": ["f2"]},
                {"text": "Bei Lichtblau möchte ich ein Team führen.", "facts": ["motivation"]},
            ],
        }  # fmt: skip


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> Script:
    script = Script()

    def connect(*args: Any) -> Script:
        script._on_usage = args[-1]
        return script

    monkeypatch.setattr(service, "connect", connect)
    return script


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(tmp_path, provider="custom", model="scripted")


class Client(TestClient):
    """A browser on the same machine, with shorthands for what every flow needs."""

    def finish(self, task: str) -> dict[str, Any]:
        last = ""
        with self.stream("GET", f"/api/tasks/{task}") as response:
            for line in response.iter_lines():
                last = line.removeprefix("data: ") or last
        return json.loads(last)

    def ok(self, method: str, path: str, **more: Any) -> Any:
        response = self.request(method, "/api" + path, **more)
        assert response.status_code == 200, response.text
        return response.json()

    def with_profile(self) -> str:
        person = self.ok("POST", "/people", json={"name": ""})["id"]
        files = [("files", ("cv.txt", CV_TEXT.encode()))]
        view = self.finish(self.ok("POST", f"/people/{person}/files", files=files)["task"])
        assert view["state"] == "done", view
        return person

    def with_application(self) -> tuple[str, str]:
        person = self.with_profile()
        app = self.ok("POST", f"/people/{person}/applications", data={"text": AD_TEXT})
        view = self.finish(app["task"])
        assert view["state"] == "done", view
        return person, app["id"]

    def with_documents(self) -> tuple[str, str]:
        person, app = self.with_application()
        view = self.finish(self.ok("POST", f"/applications/{app}/write")["task"])
        assert view["state"] == "done", view
        return person, app


@pytest.fixture
def client(config: Config, llm: Script) -> Iterator[Client]:
    with Client(create_app(config)) as client:
        yield client

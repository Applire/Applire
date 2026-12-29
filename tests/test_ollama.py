# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ollama cuts off what does not fit and tells nobody. So every call has to say what it needs."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel

from applire.llm import Call, Image, LLMError, Usage
from applire.llm.providers import OllamaLLM


class Out(BaseModel):
    city: str


class Ollama:
    def __init__(self, room: int = 262_144, thinks: bool = True, reason: str = "stop") -> None:
        self.room, self.thinks, self.reason = room, thinks, reason
        self.asked: list[dict[str, Any]] = []
        self.usage: list[Usage] = []

    def reply(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if request.url.path == "/api/show":
            if body["model"] == "missing":
                return httpx2.Response(404, json={"error": "model not found"})
            return httpx2.Response(200, json={"model_info": {"qwen3.context_length": self.room}})
        assert request.url.path == "/api/chat"
        self.asked.append(body)
        if "think" in body and not self.thinks:
            return httpx2.Response(400, json={"error": "does not support thinking"})
        parts = [
            {"message": {"thinking": "Hm."}},
            {"message": {"content": '{"city": '}},
            {"message": {"content": '"Porto"}'}},
            {"done": True, "done_reason": self.reason, "prompt_eval_count": 9, "eval_count": 4},
        ]
        return httpx2.Response(200, text="\n".join(map(json.dumps, parts)))

    def llm(self, model: str) -> OllamaLLM:
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(self.reply))
        return OllamaLLM(
            model, "http://localhost:11434/v1", lambda _t, _m, u: self.usage.append(u), client
        )


def call(length: int, **more: Any) -> Call:
    return Call(task="x", system="s", user="a" * length, schema=Out, max_tokens=8000, **more)


async def test_every_call_asks_for_the_room_it_needs() -> None:
    server = Ollama()
    llm = server.llm("room")
    assert (await llm.ask(call(300), Out)).city == "Porto"
    await llm.ask(call(60_000, images=[Image(b"x")]), Out)
    small, large = (x["options"]["num_ctx"] for x in server.asked)
    assert small == 8192
    assert large >= 60_000 // 3 + 8000 and large % 8192 == 0
    assert server.asked[0]["format"]["required"] == ["city"]
    assert server.asked[1]["messages"][1]["images"]
    assert (server.usage[0].tokens_in, server.usage[0].tokens_out) == (9, 4)


async def test_a_text_too_long_for_the_model_is_said_and_not_cut() -> None:
    server = Ollama(room=8192)
    with pytest.raises(LLMError) as error:
        await server.llm("short").ask(call(60_000), Out)
    assert error.value.code == "length" and not server.asked


async def test_a_model_that_cannot_think_is_asked_plainly() -> None:
    server = Ollama(thinks=False)
    llm = server.llm("plain")
    await llm.ask(call(10), Out)
    await llm.ask(call(10), Out)
    assert ["think" in x for x in server.asked] == [True, False, False]


async def test_what_goes_wrong_has_a_name() -> None:
    with pytest.raises(LLMError) as error:
        await Ollama().llm("missing").ask(call(10), Out)
    assert error.value.code == "model"
    with pytest.raises(LLMError) as error:
        await Ollama(reason="length").llm("endless").ask(call(10), Out)
    assert error.value.code == "length"

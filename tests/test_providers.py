# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What providers do differently although they speak the same protocol."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import openai
from pydantic import BaseModel

from applire.llm import Call
from applire.llm.providers import OpenAICompatibleLLM


class Out(BaseModel):
    city: str


def call(effort: Any) -> Call:
    return Call(task="x", system="s", user="u", schema=Out, effort=effort, max_tokens=100)


async def test_mistral_thinks_aloud_and_knows_no_medium() -> None:
    asked: list[dict[str, Any]] = []

    def reply(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        asked.append(body)
        if body.get("reasoning_effort") == "medium":
            return httpx2.Response(400, json={"message": "medium is not supported"})
        thought = {"type": "thinking", "thinking": [{"type": "text", "text": '{"city": "Rom"}'}]}
        pieces: list[Any] = [[thought], [{"type": "text", "text": '{"city": '}], '"Porto"}']
        lines = [{"choices": [{"index": 0, "delta": {"content": p}}]} for p in pieces]
        lines.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        text = "".join(f"data: {json.dumps(x)}\n\n" for x in lines) + "data: [DONE]\n\n"
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=text)

    llm = OpenAICompatibleLLM("mistral", "k", "mistral-thinks", "https://example.org/v1")
    llm._client = openai.AsyncOpenAI(
        api_key="k",
        base_url="https://example.org/v1",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reply)),
    )
    assert (await llm.ask(call("medium"), Out)).city == "Porto"
    assert (await llm.ask(call("low"), Out)).city == "Porto"
    assert (await llm.ask(call("medium"), Out)).city == "Porto"
    assert [x.get("reasoning_effort") for x in asked] == ["medium", "low", "low", "low"]

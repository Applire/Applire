# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two protocols cover every provider: Anthropic's own, and the one OpenAI made common."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import anthropic
import openai

from .base import LLM, Call, LLMError, Usage, schema_as_text

TIMEOUT = 300.0


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    base_url: str
    needs_key: bool = True
    region: str = ""
    preferred: tuple[str, ...] = ()  # patterns, best first, matched against the live model list


PROVIDERS = {
    p.id: p
    for p in (
        Provider(
            "openrouter",
            "OpenRouter",
            "https://openrouter.ai/api/v1",
            region="US",
            preferred=(
                r"^anthropic/claude-sonnet-[\d.]+$",
                r"^anthropic/claude-opus-[\d.]+$",
                r"^openai/gpt-[\d.]+-sol$",
            ),
        ),
        Provider(
            "anthropic",
            "Anthropic",
            "https://api.anthropic.com",
            region="US",
            preferred=(r"^claude-opus-[\d-]+$", r"^claude-sonnet-[\d-]+$"),
        ),
        Provider(
            "openai",
            "OpenAI",
            "https://api.openai.com/v1",
            region="US",
            preferred=(r"^gpt-[\d.]+-sol$", r"^gpt-[\d.]+-terra$", r"^gpt-[\d.]+$"),
        ),
        Provider(
            "mistral",
            "Mistral",
            "https://api.mistral.ai/v1",
            region="EU",
            preferred=(r"^mistral-large-latest$", r"^mistral-large", r"^mistral-medium-latest$"),
        ),
        Provider(
            "requesty",
            "Requesty",
            "https://router.eu.requesty.ai/v1",
            region="EU",
            preferred=(r"claude-sonnet-[\d.-]+$", r"claude-opus-[\d.-]+$"),
        ),
        Provider("ollama", "Ollama", "http://localhost:11434/v1", needs_key=False, region="local"),
        Provider("custom", "OpenAI-kompatibel", "", needs_key=False),
    )
}


def _version(model_id: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", model_id))


def suggest_model(provider_id: str, models: list[str]) -> str:
    """The newest model of the best family on offer. No model name is ever hard-coded."""
    for pattern in PROVIDERS[provider_id].preferred:
        if found := [m for m in models if re.search(pattern, m)]:
            return max(found, key=_version)
    return models[0] if models else ""


async def list_models(provider_id: str, api_key: str, base_url: str = "") -> list[str]:
    provider = PROVIDERS[provider_id]
    url = base_url or provider.base_url
    try:
        if provider_id == "anthropic":
            async with anthropic.AsyncAnthropic(
                api_key=api_key, base_url=url, timeout=20
            ) as client:
                return [m.id async for m in client.models.list()]
        async with openai.AsyncOpenAI(
            api_key=api_key or "none", base_url=url, timeout=20
        ) as client:
            if provider_id == "openrouter":
                # The model list is public there; the key endpoint is what tells a good key.
                await client.get("/key", cast_to=object)
            models = [m.id async for m in client.models.list()]
            return sorted(m for m in models if not re.search(r":(batch|free|tee)$", m))
    except (anthropic.APIError, openai.APIError) as error:
        raise _translate(error) from error


def connect(
    provider_id: str,
    api_key: str,
    model: str,
    base_url: str = "",
    on_usage: Callable[[str, str, Usage], None] | None = None,
) -> LLM:
    if provider_id not in PROVIDERS:
        raise LLMError("provider", provider_id)
    url = base_url or PROVIDERS[provider_id].base_url
    if provider_id == "anthropic":
        return AnthropicLLM(api_key, model, url, on_usage)
    return OpenAICompatibleLLM(provider_id, api_key, model, url, on_usage)


def _translate(error: Exception) -> LLMError:
    detail = str(getattr(error, "message", error))[:400]
    if isinstance(error, (anthropic.APITimeoutError, openai.APITimeoutError)):
        return LLMError("timeout", detail)
    if isinstance(error, (anthropic.APIConnectionError, openai.APIConnectionError)):
        return LLMError("network", detail)
    status = getattr(error, "status_code", 0)
    if status in (401, 403):
        return LLMError("key", detail)
    if status == 402 or re.search(r"credit|billing|insufficient.quota", detail, re.IGNORECASE):
        return LLMError("credit", detail)
    if status == 404:
        return LLMError("model", detail)
    if status == 429:
        return LLMError("busy", detail)
    if status >= 500:
        return LLMError("provider_down", detail)
    return LLMError("rejected", detail)


class _Ladder:
    """What a model accepts differs. Start with everything, step down when it says no, remember."""

    def __init__(self) -> None:
        self._rung: dict[str, int] = {}

    def start(self, model: str) -> int:
        return self._rung.get(model, 0)

    def settle(self, model: str, rung: int) -> None:
        self._rung[model] = rung


_LADDER = _Ladder()


class AnthropicLLM(LLM):
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        on_usage: Callable[[str, str, Usage], None] | None = None,
    ) -> None:
        super().__init__(on_usage)
        self.model = model
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key, base_url=base_url, timeout=TIMEOUT, max_retries=3
        )

    async def _stream(
        self, call: Call, schema: dict[str, Any], on_text: Callable[[str], None], hint: str
    ) -> tuple[str, Usage]:
        content: list[Any] = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": i.mime, "data": i.base64},
            }
            for i in call.images
        ]
        content.append({"type": "text", "text": call.user + _retry_note(hint)})
        form = {"type": "json_schema", "schema": schema}
        rungs: list[dict[str, Any]] = [
            {"output_config": {"effort": call.effort, "format": form}},
            {"output_config": {"format": form}},
            {},
        ]
        for rung in range(_LADDER.start(self.model), len(rungs)):
            system = call.system if rung < 2 else f"{call.system}\n\n{schema_as_text(schema)}"
            text = ""
            try:
                async with self._client.messages.stream(
                    model=self.model,
                    max_tokens=call.max_tokens,
                    system=system,
                    messages=[{"role": "user", "content": content}],
                    **rungs[rung],
                ) as stream:
                    async for piece in stream.text_stream:
                        text += piece
                        on_text(text)
                    message = await stream.get_final_message()
            except anthropic.BadRequestError as error:
                if rung + 1 < len(rungs) and _translate(error).code == "rejected":
                    continue
                raise _translate(error) from error
            except anthropic.APIError as error:
                raise _translate(error) from error
            _LADDER.settle(self.model, rung)
            if message.stop_reason == "refusal":
                raise LLMError("refused")
            if message.stop_reason == "max_tokens":
                raise LLMError("length")
            return text, Usage(message.usage.input_tokens, message.usage.output_tokens)
        raise LLMError("rejected")


class OpenAICompatibleLLM(LLM):
    def __init__(
        self,
        provider: str,
        api_key: str,
        model: str,
        base_url: str,
        on_usage: Callable[[str, str, Usage], None] | None = None,
    ) -> None:
        super().__init__(on_usage)
        self.model = model
        self._provider = provider
        self._client = openai.AsyncOpenAI(
            api_key=api_key or "none", base_url=base_url, timeout=TIMEOUT, max_retries=3
        )

    def _rungs(self, call: Call, schema: dict[str, Any]) -> list[dict[str, Any]]:
        enforced = {
            "type": "json_schema",
            "json_schema": {"name": call.task, "strict": True, "schema": schema},
        }
        effort: dict[str, Any] = {}
        if self._provider == "openrouter":
            effort = {"extra_body": {"reasoning": {"effort": call.effort}}}
        elif self._provider in ("openai", "requesty"):
            effort = {"reasoning_effort": call.effort}
        rungs = [{"response_format": enforced, **effort}] if effort else []
        return [
            *rungs,
            {"response_format": enforced},
            {"response_format": {"type": "json_object"}},
            {},
        ]

    async def _stream(
        self, call: Call, schema: dict[str, Any], on_text: Callable[[str], None], hint: str
    ) -> tuple[str, Usage]:
        rungs = self._rungs(call, schema)
        key = f"{self._provider}/{self.model}"
        for rung in range(_LADDER.start(key), len(rungs)):
            form = rungs[rung].get("response_format", {})
            told = form.get("type") != "json_schema"
            system = f"{call.system}\n\n{schema_as_text(schema)}" if told else call.system
            limit = "max_completion_tokens" if self._provider == "openai" else "max_tokens"
            try:
                return await self._once(
                    call, system, hint, on_text, {**rungs[rung], limit: call.max_tokens}
                )
            except (openai.BadRequestError, openai.UnprocessableEntityError) as error:
                if rung + 1 < len(rungs) and _translate(error).code == "rejected":
                    _LADDER.settle(key, rung + 1)
                    continue
                raise _translate(error) from error
            except openai.APIError as error:
                raise _translate(error) from error
        raise LLMError("rejected")

    async def _once(
        self,
        call: Call,
        system: str,
        hint: str,
        on_text: Callable[[str], None],
        options: dict[str, Any],
    ) -> tuple[str, Usage]:
        user: Any = call.user + _retry_note(hint)
        if call.images:
            user = [
                *(
                    {"type": "image_url", "image_url": {"url": f"data:{i.mime};base64,{i.base64}"}}
                    for i in call.images
                ),
                {"type": "text", "text": user},
            ]
        text, reason, usage = "", None, Usage()
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            stream=True,
            stream_options={"include_usage": True},
            **options,
        )
        async for chunk in stream:
            if chunk.usage:
                usage = Usage(
                    chunk.usage.prompt_tokens,
                    chunk.usage.completion_tokens,
                    (chunk.usage.model_extra or {}).get("cost"),
                )
            for choice in chunk.choices:
                reason = choice.finish_reason or reason
                if choice.delta and choice.delta.content:
                    text += choice.delta.content
                    on_text(text)
        if reason == "length":
            raise LLMError("length")
        if reason == "content_filter":
            raise LLMError("refused")
        return text, usage


def _retry_note(problem: str) -> str:
    if not problem:
        return ""
    return f"\n\nYour previous reply did not fit the required shape ({problem}). Send it again, corrected and complete."

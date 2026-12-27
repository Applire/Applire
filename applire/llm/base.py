# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The contract every provider fulfils, and the parts they share."""

from __future__ import annotations

import base64
import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from pydantic import BaseModel, ValidationError
from pydantic_core import from_json

Effort = Literal["low", "medium", "high"]
Partial = Callable[[dict[str, Any]], None]


class LLMError(Exception):
    """Something the person can act on. `code` picks the sentence they read."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Image:
    data: bytes
    mime: str = "image/png"

    @property
    def base64(self) -> str:
        return base64.b64encode(self.data).decode()


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float | None = None
    reply: str = ""


@dataclass(frozen=True)
class Call:
    task: str
    system: str
    user: str
    schema: type[BaseModel]
    effort: Effort = "medium"
    images: list[Image] = field(default_factory=list)
    max_tokens: int = 32_000


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema in the subset that providers enforce: everything required, nothing extra."""

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        out = {
            key: {name: walk(sub) for name, sub in value.items()}
            if key in ("properties", "$defs")
            else walk(value)
            for key, value in node.items()
            if key not in ("default", "title")
        }
        if out.get("type") == "object":
            out["additionalProperties"] = False
            out["required"] = list(out.get("properties", {}))
        if "$ref" in out:
            out = {"$ref": out["$ref"]}
        return out

    return walk(model.model_json_schema())


class LLM(ABC):
    """A configured model. Subclasses only know how to stream text for a call."""

    model: str

    def __init__(self, on_usage: Callable[[str, str, Usage], None] | None = None) -> None:
        self._on_usage = on_usage

    @abstractmethod
    async def _stream(
        self, call: Call, schema: dict[str, Any], on_text: Callable[[str], None], hint: str
    ) -> tuple[str, Usage]:
        """Return the whole reply. `hint` carries what was wrong with the previous attempt."""

    async def ask[T: BaseModel](
        self, call: Call, schema: type[T], on_partial: Partial | None = None
    ) -> T:
        """Ask once; if the reply is cut off or does not fit the shape, ask once more."""
        problem = ""
        for attempt in range(2):
            try:
                text, usage = await self._stream(
                    call, strict_schema(schema), _snapshots(on_partial), problem
                )
            except LLMError as error:
                if error.code != "length" or attempt:
                    raise
                call = replace(call, max_tokens=call.max_tokens * 2)  # some think at length first
                continue
            usage.reply = text
            if self._on_usage:
                self._on_usage(call.task, self.model, usage)
            try:
                return schema.model_validate_json(extract_json(text))
            except ValidationError as error:
                problem = "; ".join(
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:8]
                )
        raise LLMError("invalid", problem)


def _snapshots(on_partial: Partial | None) -> Callable[[str], None]:
    """Turn a growing reply into growing objects, so progress can show real content."""
    if on_partial is None:
        return lambda _: None
    seen = 0

    def feed(text: str) -> None:
        nonlocal seen
        if len(text) - seen < 160:
            return
        seen = len(text)
        start = text.find("{")
        if start < 0:
            return
        try:
            value = from_json(text[start:], allow_partial=True)
        except ValueError:
            return
        if isinstance(value, dict):
            on_partial(value)

    return feed


def extract_json(text: str) -> str:
    """Models without schema support like to wrap JSON in prose or a code fence."""
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text


def schema_as_text(schema: dict[str, Any]) -> str:
    return (
        "Reply with one JSON object and nothing else. It must match this JSON schema:\n"
        + json.dumps(schema, ensure_ascii=False)
    )

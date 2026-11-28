# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Founder ruling M-3 — the op union as a schema, with the rejection latched."""

from __future__ import annotations

import json

import pytest

from applire.services.profile.reconcile.ops import _MODEL_EMITTABLE
from applire.services.profile.reconcile.schema_out import (
    reconcile_json_schema_param,
    reconcile_response_schema,
)


def _emittable_op_names() -> set[str]:
    """The op names `engine._parse_ops` accepts, read off `ops.py` itself."""
    return {model.model_fields["op"].default for model in _MODEL_EMITTABLE}


def test_every_model_emittable_op_is_a_branch_of_the_schema():
    """One source of truth: an op added to `ops.py` cannot drift out of here."""
    schema = reconcile_response_schema()
    branch_names = {
        ref["$ref"].rsplit("/", 1)[-1]
        for ref in schema["properties"]["ops"]["items"]["anyOf"]
    }
    defs = schema["$defs"]
    schema_ops = {
        defs[name]["properties"]["op"]["const"]
        for name in branch_names
        if "op" in defs[name]["properties"]
    }
    assert schema_ops == _emittable_op_names()


def test_the_union_tag_survives_as_a_const_on_every_branch():
    """`oneOf` + pydantic's `discriminator` is not a shape gateways read; the
    per-branch `op` const is what makes the union legible to the model."""
    schema = reconcile_response_schema()
    for name, definition in schema["$defs"].items():
        if name == "RequestConfirmation":
            continue
        assert "const" in definition["properties"]["op"], name
    assert "discriminator" not in schema
    assert "oneOf" not in json.dumps(schema)


def test_the_envelope_is_the_keys_the_engine_reads():
    """Five keys, three required (`no_example`, #853, optional). `empty_reason` (ADR-046 amended 2026-09-11,
    ruling M5.1.4) is the one the prompt asks for ONLY on an empty batch, so
    putting it in `required` would contradict the prose on every ordinary turn —
    the same "second specification" discipline `_hide` applies in reverse."""
    schema = reconcile_response_schema()
    # #853 shape 2: ``no_example`` is optional like ``empty_reason`` (usually []).
    # #856 rule 14: ``no_figure`` likewise.
    assert list(schema["properties"]) == [
        "ops", "ambiguities", "denials", "no_example", "no_figure", "empty_reason",
    ]
    assert schema["required"] == ["ops", "ambiguities", "denials"]
    assert schema["properties"]["denials"]["items"] == {"type": "string"}


def test_the_empty_reason_enum_is_read_from_the_one_literal():
    """The schema's accepted set and the engine's accepted set are the same
    object — a fourth value added to `EmptyReason` reaches both, or neither."""
    from typing import get_args

    from applire.services.profile.reconcile.engine import _EMPTY_REASONS
    from applire.services.profile.reconcile.ops import EmptyReason

    enum = reconcile_response_schema()["properties"]["empty_reason"]["enum"]
    assert set(enum) == set(get_args(EmptyReason))
    assert _EMPTY_REASONS == frozenset(get_args(EmptyReason))


def test_empty_reason_is_a_plain_string_enum_without_null():
    """#756: Anthropic's schema compiler refused `type: ["string","null"]` with
    an enum of string values on every Claude host OpenRouter routes to
    (`Enum value 'already_known' does not match declared type`, 75/75 calls,
    2026-10-07). The key is optional and the prompt says "omit it", so `null`
    is never needed: the declared type is one string type, every enum value is
    a string, and the key stays out of `required`."""
    schema = reconcile_response_schema()
    prop = schema["properties"]["empty_reason"]
    assert prop["type"] == "string"
    assert all(isinstance(v, str) for v in prop["enum"])
    assert "empty_reason" not in schema["required"]


def test_an_absent_empty_reason_parses_like_null():
    """The one consumer of the field reads an absent key and `null` the same,
    so dropping `null` from the schema loses nothing."""
    from applire.services.profile.reconcile.engine import _parse_empty_reason

    assert _parse_empty_reason({}.get("empty_reason")) is None
    assert _parse_empty_reason(None) is None
    assert _parse_empty_reason("already_known") == "already_known"


def test_an_untyped_field_gets_the_json_scalars_rather_than_an_empty_schema():
    """`SetField.value: Any` renders as no constraint at all in pydantic, which
    tells the model nothing about what it may put there."""
    value = reconcile_response_schema()["$defs"]["SetField"]["properties"]["value"]
    assert {"type": "string"} in value["anyOf"]
    assert {"type": "null"} in value["anyOf"]


def test_the_schema_is_not_strict_and_says_why_in_one_place():
    """Strict mode would require re-deciding `SetField.value` and
    `RequestConfirmation.context` (ADR-063) — recorded in the module, asserted
    here so a later change to `strict` cannot be silent."""
    param = reconcile_json_schema_param()
    assert param["strict"] is False
    assert param["name"] == "applire_reconcile_batch"


def _schema_keys(node, out=None):
    out = set() if out is None else out
    if isinstance(node, list):
        for item in node:
            _schema_keys(item, out)
    elif isinstance(node, dict):
        for key, value in node.items():
            out.add(key)
            if key not in ("properties", "$defs"):
                _schema_keys(value, out)
    return out


def test_presentation_keys_are_stripped():
    """Every `title`/`default` pydantic emits is prompt budget for nothing.

    Checked as schema KEYS, not as a substring: `title` is also a real field
    name on `upsert_story` and `upsert_publication`."""
    keys = _schema_keys(reconcile_response_schema())
    assert "title" not in keys
    assert "default" not in keys


def test_a_field_the_prompt_calls_required_is_required_in_the_schema():
    """The other direction of the same "second specification" class as the
    test above: `prompts/reconcile.py`'s per-op REQUIRED: line (M-3a) names
    `value` on set_field/set_personal_info, both sides of flag_conflict, and
    `options` on request_confirmation — pydantic's own inference disagrees
    because each carries an `Any = None` / `default_factory=list` default for
    constructor convenience, not because the prompt considers it optional.

    Found adversarially 2026-09-10: without this, a structured-output call
    (`LLM_STRUCTURED_OUTPUT=auto`, the default since P-4) is schema-permitted
    to emit a `set_field` with no `value`, a `flag_conflict` with neither side
    to compare, or a `request_confirmation` with no `options` — the field
    that carries the entire point of the op, contradicting the prompt's own
    REQUIRED: line for the exact shapes M-3a exists to reinforce.

    MUTATION KILL: drop the `_add_prompt_required_fields` call in
    `reconcile_response_schema` and every assertion below fails.
    """
    defs = reconcile_response_schema()["$defs"]
    assert "value" in defs["SetField"]["required"]
    assert "value" in defs["SetPersonalInfo"]["required"]
    assert "existing" in defs["FlagConflict"]["required"]
    assert "incoming" in defs["FlagConflict"]["required"]
    assert "options" in defs["RequestConfirmation"]["required"]
    # #707 — `match_existing` has no defaults, so pydantic itself requires both.
    assert "target" in defs["MatchExisting"]["required"]
    assert "incoming" in defs["MatchExisting"]["required"]


def test_a_field_the_prompt_never_asks_for_is_not_in_the_schema():
    """A schema is a second specification: showing `status` would invite the
    model to assert the candidate CONFIRMED a skill (ADR-061 clause 3).

    (`last_used` used to be hidden here too; RULING P2-1, 2026-09-11 removed the
    field from `UpsertSkill` itself, so there is nothing left to hide.)

    MUTATION KILL: drop `_hide` from `reconcile_response_schema` and this fails.
    """
    defs = reconcile_response_schema()["$defs"]
    assert "status" not in defs["UpsertSkill"]["properties"]
    assert "last_used" not in defs["UpsertSkill"]["properties"]
    assert "status" not in defs["UpsertCertification"]["properties"]
    assert "option_keys" not in defs["RequestConfirmation"]["properties"]
    # …and the fields the prompt DOES describe are all still there.
    assert "years_experience" in defs["UpsertSkill"]["properties"]
    assert "evidence" in defs["UpsertSkill"]["properties"]


def test_the_schema_is_on_by_default_and_off_is_an_exact_opt_out():
    """Founder ruling P-4: the default is `auto`, taken against this package's own
    recommendation with the +2,269-input-token price stated. `off` must restore
    today's `json_object` behaviour byte-for-byte, so an operator who does not
    want to pay for it has an exact way out."""
    from applire.config import Settings, settings
    from applire.services.profile.reconcile.engine import _structured_output_schema

    assert Settings.model_fields["llm_structured_output"].default == "auto"

    original = settings.llm_structured_output
    try:
        settings.llm_structured_output = "auto"
        assert _structured_output_schema()["name"] == "applire_reconcile_batch"
        settings.llm_structured_output = "off"
        assert _structured_output_schema() is None
        # An unrecognised value must not silently mean "on" — anything that is
        # not exactly "auto" leaves the vault write path as it was.
        settings.llm_structured_output = "yes"
        assert _structured_output_schema() is None
    finally:
        settings.llm_structured_output = original


@pytest.mark.asyncio
async def test_a_schema_rejection_is_latched_and_the_call_still_returns():
    """An endpoint without structured output costs ONE 400 per process, and the
    turn it happened on still completes on plain JSON mode.

    MUTATION KILL: remove the `_note_schema_rejection` branch in `_create` and
    the first call raises instead of returning.
    """
    import openai as openai_sdk

    from applire.providers.llm.openrouter import OpenRouterProvider

    provider = OpenRouterProvider.__new__(OpenRouterProvider)
    provider._model = "some/model"
    provider._reasoning_effort = ""
    provider._reasoning_rejected = False
    provider._json_schema_rejected = False

    seen: list[str] = []

    class _Client:
        class chat:  # noqa: N801
            class completions:
                @staticmethod
                async def create(**kwargs):
                    fmt = (kwargs.get("response_format") or {}).get("type")
                    seen.append(fmt)
                    if fmt == "json_schema":
                        exc = openai_sdk.BadRequestError.__new__(openai_sdk.BadRequestError)
                        Exception.__init__(
                            exc, "Error code: 400 - response_format json_schema is not supported"
                        )
                        raise exc
                    return "ok"

    provider._client = _Client()

    schema_fmt = {"type": "json_schema", "json_schema": reconcile_json_schema_param()}
    assert await provider._create(
        max_tokens=1024, extra_body=None, response_format=schema_fmt
    ) == "ok"
    assert provider._json_schema_rejected is True
    assert seen == ["json_schema", "json_object"]


def test_an_unrelated_400_does_not_disable_structured_output():
    """A context-length 400 that merely co-occurs must not latch the schema off."""
    from applire.providers.llm.openrouter import OpenRouterProvider

    provider = OpenRouterProvider.__new__(OpenRouterProvider)
    provider._model = "some/model"
    provider._json_schema_rejected = False
    assert provider._note_schema_rejection(Exception("400 - context length exceeded")) is False
    assert provider._json_schema_rejected is False


# ── adversarial pass 2026-09-10 — the latch's own wording match ─────────────


@pytest.mark.parametrize("provider_cls_path", [
    "applire.providers.llm.openrouter.OpenRouterProvider",
    "applire.providers.llm.requesty.RequestyProvider",
])
def test_a_field_name_listed_in_an_unrelated_400_does_not_latch(provider_cls_path):
    """A context-length error that lists `response_format` among the request's
    OTHER field names (a gateway echoing what it received) is not a schema
    rejection — the field is merely present, not refused.

    MUTATION KILL: revert `is_schema_rejection_message` to a bare substring
    test (drop the `_SCHEMA_REJECTION_VERDICT` proximity requirement) and this
    fails — the constructed context-length message below latches the schema
    off for the rest of the process on a misdiagnosis.
    """
    module_path, cls_name = provider_cls_path.rsplit(".", 1)
    import importlib

    cls = getattr(importlib.import_module(module_path), cls_name)
    provider = cls.__new__(cls)
    provider._model = "some/model"
    provider._json_schema_rejected = False
    msg = (
        "Error code: 400 - This model's maximum context length is 8192 tokens. "
        "Your request (model, messages, temperature, response_format, "
        "max_tokens) resulted in 9000 tokens. Please reduce the length of the "
        "messages."
    )
    assert provider._note_schema_rejection(Exception(msg)) is False
    assert provider._json_schema_rejected is False


@pytest.mark.parametrize("provider_cls_path", [
    "applire.providers.llm.openrouter.OpenRouterProvider",
    "applire.providers.llm.requesty.RequestyProvider",
])
def test_the_documented_rejection_shape_still_latches_on_both_providers(provider_cls_path):
    """The proximity requirement must not blunt the ONE shape already measured
    (the F-B/M-3 wording `test_a_schema_rejection_is_latched_...` pins for
    OpenRouter) — pinned here for BOTH providers, since the check now lives in
    one shared function both call."""
    module_path, cls_name = provider_cls_path.rsplit(".", 1)
    import importlib

    cls = getattr(importlib.import_module(module_path), cls_name)
    provider = cls.__new__(cls)
    provider._model = "some/model"
    provider._json_schema_rejected = False
    msg = "Error code: 400 - response_format json_schema is not supported"
    assert provider._note_schema_rejection(Exception(msg)) is True
    assert provider._json_schema_rejected is True


def _descriptions(node, path=""):
    """Every ``description`` string in the rendered schema, with its path."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "description" and isinstance(value, str):
                yield path, value
            else:
                yield from _descriptions(value, f"{path}/{key}")
    elif isinstance(node, list):
        for item in node:
            yield from _descriptions(item, path)


def test_the_schema_carries_one_model_facing_line_per_described_op_and_no_developer_prose():
    """#765 (#688 prompt sitting, row 1): pydantic sends each op's DOCSTRING to the
    model as its description — 4.1k chars of developer prose (file paths, ADR
    clause numbers, issue numbers, import-bridge internals). The schema now
    carries one model-facing line per op instead; the docstrings stay for
    developers. Op semantics are untouched (the branches are compared below)."""
    import re

    from applire.services.profile.reconcile import schema_out

    schema = reconcile_response_schema()
    found = dict(_descriptions(schema))
    assert set(found) == {f"/$defs/{name}" for name in schema_out.MODEL_FACING_DESCRIPTIONS}
    for path, text in found.items():
        assert "\n" not in text and len(text) <= 240, path
        assert not re.search(r"ADR|#\d|``|\.py|engine|applier|witness|pydantic", text), (path, text)
        assert text == schema_out.MODEL_FACING_DESCRIPTIONS[path.rsplit("/", 1)[1]]
    # a docstring of an op WITHOUT a model-facing line never reaches the model
    for name, definition in schema["$defs"].items():
        if name not in schema_out.MODEL_FACING_DESCRIPTIONS:
            assert "description" not in definition, name
    assert sum(len(t) for t in found.values()) < 1000


def test_model_facing_descriptions_change_nothing_but_the_descriptions():
    """The rendered schema minus every ``description`` is the op contract; it must be
    what pydantic + the M-3 post-processing produce from ``ops.py`` regardless of
    the descriptions (op semantics identical, #765 scope)."""
    from applire.services.profile.reconcile import schema_out

    def strip(node):
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k != "description"}
        if isinstance(node, list):
            return [strip(i) for i in node]
        return node

    schema_out.reconcile_response_schema.cache_clear()
    saved = dict(schema_out.MODEL_FACING_DESCRIPTIONS)
    try:
        schema_out.MODEL_FACING_DESCRIPTIONS.clear()
        bare = strip(schema_out.reconcile_response_schema())
    finally:
        schema_out.MODEL_FACING_DESCRIPTIONS.update(saved)
        schema_out.reconcile_response_schema.cache_clear()
    assert strip(reconcile_response_schema()) == bare

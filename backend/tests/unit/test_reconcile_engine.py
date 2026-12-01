# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""Unit tests for the ADR-046 single-call reconciler (US181)."""
from __future__ import annotations

import json
from typing import Any

import pytest

from applire.exceptions import (
    LLMError,
    LLMResponseParseError,
    LLMTruncatedError,
    ReconcileFailedError,
)
from applire.prompts.reconcile import (
    RECONCILE_SYSTEM_PROMPT,
    build_reconcile_prompt,
)
from applire.providers.llm.mock import MockLLMProvider
from applire.schemas.profile import MasterProfileData, WorkEntry
from applire.services.profile.reconcile.engine import reconcile
from applire.services.profile.reconcile.ops import (
    ReconcileResult,
    RequestConfirmation,
    UpsertSkill,
    UpsertWork,
)


class _StubProvider:
    """Minimal provider stub returning a canned dict.

    MUST accept **kwargs to absorb the full provider-ABC signature
    (disable_thinking, temperature, max_tokens, system, …).
    """

    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.last_prompt: str | None = None
        self.last_kwargs: dict[str, Any] = {}

    async def aparse_json(self, prompt: str, **kwargs: Any) -> Any:
        self.last_prompt = prompt
        self.last_kwargs = kwargs
        return self.payload


@pytest.mark.asyncio
async def test_reconcile_parses_single_upsert_work() -> None:
    provider = _StubProvider(
        {
            "ops": [
                {"op": "upsert_work", "ref": "w1", "company": "X", "role": "Y"}
            ],
            "ambiguities": [],
        }
    )
    result = await reconcile(
        MasterProfileData(), "I joined X as Y.", "interview", provider
    )

    assert isinstance(result, ReconcileResult)
    assert len(result.ops) == 1
    op = result.ops[0]
    assert isinstance(op, UpsertWork)
    assert op.ref == "w1"
    assert op.company == "X"
    assert op.role == "Y"
    assert result.ambiguities == []


@pytest.mark.asyncio
async def test_reconcile_one_call_with_thinking_enabled() -> None:
    """Exactly one aparse_json call; reasoning is NOT disabled (content task)."""
    provider = _StubProvider({"ops": [], "ambiguities": []})
    await reconcile(MasterProfileData(), "new info", "cv", provider)

    # disable_thinking must not be forced True (contrast chrome chains).
    assert provider.last_kwargs.get("disable_thinking") in (None, False)
    assert provider.last_kwargs.get("system") == RECONCILE_SYSTEM_PROMPT


def test_system_prompt_asks_for_bullet_level_contradictions() -> None:
    """#218 — the prompt half. `flag_conflict` was described only as the
    scalar-field alternative to `set_field`, so a contradiction between two
    BULLETS had no rule asking for it and the model silently kept one wording.
    Rule 13 names the bullet-list fields as legal `field` values and forbids
    settling the contradiction by dropping a version.

    A prompt-effect change is evidenced by a real-provider run (ADR-062
    clause 7): this asserts the rule is present, never that the model obeys it.
    """
    lowered = RECONCILE_SYSTEM_PROMPT.lower()
    assert "profile reconciler" in lowered  # mock fingerprint (mock.py keys on it)
    flat = " ".join(lowered.split())
    assert "two bullets conflict when they are about the same piece of work" in flat
    assert '"responsibilities" | "achievements"' in RECONCILE_SYSTEM_PROMPT
    # …and the prohibition the defect turned on: the model settled the
    # contradiction itself by keeping one wording and dropping the other.
    assert "never settle a real contradiction yourself" in flat


@pytest.mark.asyncio
async def test_reconcile_drops_malformed_op_keeps_valid() -> None:
    provider = _StubProvider(
        {
            "ops": [
                {"op": "upsert_work", "ref": "w1", "company": "ACME", "role": "Dev"},
                {"op": "upsert_work"},  # missing required ref/company/role
                {"op": "not_a_real_op", "foo": "bar"},  # unknown discriminator
            ],
            "ambiguities": [],
        }
    )
    result = await reconcile(MasterProfileData(), "info", "manual", provider)

    assert len(result.ops) == 1
    assert isinstance(result.ops[0], UpsertWork)
    assert result.ops[0].company == "ACME"
    # #370 — the two dropped raw ops are now COUNTABLE, not just DEBUG-logged
    # (consumed by the testimony write-loss witness downstream). One carries
    # a real (if incomplete) "op" field; the other's discriminator itself is
    # unknown to the union, so both still surface by their own declared type.
    assert result.rejected_ops == ["upsert_work", "not_a_real_op"]


@pytest.mark.asyncio
async def test_reconcile_object_without_ops_yields_empty_result() -> None:
    """A JSON OBJECT with no usable ops is a valid (empty) answer — not a failure."""
    provider = _StubProvider({"unexpected": "shape"})
    result = await reconcile(MasterProfileData(), "info", "manual", provider)
    assert isinstance(result, ReconcileResult)
    assert result.ops == []
    assert result.ambiguities == []


@pytest.mark.asyncio
async def test_reconcile_non_object_payload_retries_once_then_raises() -> None:
    """R2-13 — a reply that is not a JSON object (array, string, null, number)
    is a FAILED call: retried once, then ``ReconcileFailedError``; never the
    empty result every caller reads as "this answer held nothing new"."""
    for payload in ([], "totally garbage", None, 42):
        provider = _CountingProvider([payload, payload])
        with pytest.raises(ReconcileFailedError):
            await reconcile(MasterProfileData(), "info", "manual", provider)
        assert provider.calls == 2, payload


class _CountingProvider:
    """Returns (or raises) one queued item per call; counts calls, keeps prompts."""

    def __init__(self, items: list[Any]) -> None:
        self.items = list(items)
        self.calls = 0
        self.prompts: list[str] = []

    async def aparse_json(self, prompt: str, **kwargs: Any) -> Any:
        self.calls += 1
        self.prompts.append(prompt)
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class _RaisingProvider:
    """Provider stub whose aparse_json always raises ``exc``.

    Absorbs the full provider-ABC signature via **kwargs (disable_thinking,
    temperature, max_tokens, system, …) so it is a faithful drop-in.
    """

    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def aparse_json(self, prompt: str, **kwargs: Any) -> Any:
        raise self.exc


@pytest.mark.asyncio
async def test_reconcile_propagates_truncation_not_empty() -> None:
    """Truncation = data loss; it MUST surface, never become a silent empty merge.

    Regression for the one-CV-wins bug: a blanket ``except Exception`` swallowed
    ``LLMTruncatedError`` into an empty ``ReconcileResult`` (no ops → the second
    CV's content dropped). The engine must now re-raise truncation.
    """
    provider = _RaisingProvider(LLMTruncatedError("hit the token budget"))
    with pytest.raises(LLMTruncatedError):
        await reconcile(MasterProfileData(), "lots of new info", "cv_upload", provider)


@pytest.mark.asyncio
async def test_reconcile_generic_error_retries_once_then_raises_reconcile_failed() -> None:
    """R2-13 (Hazelnut build 4) — a non-truncation provider/transport/parse
    error is retried ONCE, then raised as ``ReconcileFailedError`` chained to
    the cause. It used to degrade to an empty result, which the interview read
    as "changed nothing" and followed up on (P-1: the answer was lost)."""
    for exc in (
        RuntimeError("transport boom"),
        LLMError("vendor noise"),
        ValueError("x"),
        json.JSONDecodeError("Extra data", "{} trailing", 3),
        LLMResponseParseError("second JSON object after the first"),
    ):
        provider = _CountingProvider([exc, exc])
        with pytest.raises(ReconcileFailedError) as info:
            await reconcile(MasterProfileData(), "info", "cv_upload", provider)
        assert info.value.__cause__ is exc
        assert provider.calls == 2


@pytest.mark.asyncio
async def test_reconcile_retry_succeeds_on_second_attempt() -> None:
    """One failed attempt, then a good reply: the second reply's ops are used."""
    good = {
        "ops": [{"op": "upsert_skill", "name": "Kafka", "category": "technical"}],
        "ambiguities": [],
    }
    provider = _CountingProvider([RuntimeError("blip"), good])
    result = await reconcile(MasterProfileData(), "I use Kafka daily.", "interview", provider)
    assert provider.calls == 2
    assert [getattr(op, "name", None) for op in result.ops] == ["Kafka"]
    # Same prompt both times — the retry is a plain re-ask, not a new turn.
    assert provider.prompts[0] == provider.prompts[1]


@pytest.mark.asyncio
async def test_reconcile_trailing_text_reply_through_strict_parse_is_never_empty() -> None:
    """R2-13 seam, engine half: the founder-model reply shape (a JSON object
    with text after it) through a provider whose parse is still the strict
    ``json.loads`` (pre-O). Whatever the parse does, the engine must never
    return the empty "nothing new" result: either the ops land (O's tolerant
    helper) or ``ReconcileFailedError`` is raised."""
    raw = (
        '{"ops": [{"op": "upsert_skill", "name": "DORA", "category": "technical"}],'
        ' "ambiguities": []}\nI added DORA as a skill.'
    )

    class _StrictParseProvider:
        def __init__(self) -> None:
            self.calls = 0

        async def aparse_json(self, prompt: str, **kwargs: Any) -> Any:
            self.calls += 1
            return json.loads(raw)  # JSONDecodeError: Extra data

    provider = _StrictParseProvider()
    with pytest.raises(ReconcileFailedError) as info:
        await reconcile(MasterProfileData(), "DORA lead since 2026-08", "interview", provider)
    assert isinstance(info.value.__cause__, json.JSONDecodeError)
    assert provider.calls == 2


@pytest.mark.asyncio
async def test_reconcile_truncation_is_not_retried_by_the_engine() -> None:
    """Truncation propagates on the FIRST attempt (the provider already retried
    it on a larger budget; the import door has its own segmented fallback)."""
    provider = _CountingProvider([LLMTruncatedError("cut"), {"ops": []}])
    with pytest.raises(LLMTruncatedError):
        await reconcile(MasterProfileData(), "info", "cv_upload", provider)
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_reconcile_folds_ambiguities() -> None:
    provider = _StubProvider(
        {
            "ops": [],
            "ambiguities": [
                {
                    "op": "request_confirmation",
                    "question": "Is the Berlin project part of your ACME role?",
                    "options": ["Yes", "No"],
                }
            ],
        }
    )
    result = await reconcile(MasterProfileData(), "info", "interview", provider)

    assert len(result.ambiguities) == 1
    assert isinstance(result.ambiguities[0], RequestConfirmation)
    assert "Berlin" in result.ambiguities[0].question


@pytest.mark.asyncio
async def test_reconcile_never_raises_on_provider_noise() -> None:
    """A bad op inside ambiguities must not crash the batch."""
    provider = _StubProvider(
        {
            "ops": [{"op": "upsert_work", "ref": "w1", "company": "X", "role": "Y"}],
            "ambiguities": [{"op": "request_confirmation"}],  # missing question
        }
    )
    result = await reconcile(MasterProfileData(), "info", "cv", provider)
    assert len(result.ops) == 1
    # The malformed ambiguity is dropped, not raised.
    assert result.ambiguities == []


def test_build_prompt_contains_entity_ids_and_new_info() -> None:
    profile = MasterProfileData(
        work_experience=[WorkEntry(company="ACME GmbH", role="Engineer")]
    )
    existing_id = profile.work_experience[0].id
    new_info = "I led the Phoenix migration project at ACME."

    prompt = build_reconcile_prompt(profile, new_info, "interview")

    assert existing_id in prompt  # model can target the existing entity
    assert "Phoenix migration" in prompt
    assert "interview" in prompt


def test_build_prompt_serialises_dict_new_info() -> None:
    profile = MasterProfileData()
    new_info = {"skill": "Kubernetes", "level": "advanced"}

    prompt = build_reconcile_prompt(profile, new_info, "linkedin_import")

    assert "Kubernetes" in prompt
    assert "linkedin_import" in prompt


@pytest.mark.asyncio
async def test_mock_recognises_reconcile_chain() -> None:
    """Mock-recognition regression: the reconcile chain must NOT hit the
    {"mock": ...} fallback under MockLLMProvider."""
    data = await MockLLMProvider().aparse_json(
        "any prompt", system=RECONCILE_SYSTEM_PROMPT
    )
    assert "ops" in data
    assert "ambiguities" in data
    assert "mock" not in data


@pytest.mark.asyncio
async def test_reconcile_with_mock_provider_parses_cleanly() -> None:
    """End-to-end through the mock: a recognised envelope parses cleanly."""
    result = await reconcile(
        MasterProfileData(), "info", "interview", MockLLMProvider()
    )
    assert isinstance(result, ReconcileResult)
    assert result.ambiguities == []
    # The ops payload is covered by test_mock_reconciler_emits_representative_ops.


@pytest.mark.asyncio
async def test_mock_reconciler_emits_representative_ops() -> None:
    result = await reconcile(
        MasterProfileData(), "I use Python daily.", "interview", MockLLMProvider()
    )
    assert result.ops, "mock reconciler must emit representative ops for interview tests"
    assert any(isinstance(o, UpsertSkill) for o in result.ops)


@pytest.mark.asyncio
async def test_mock_reconciler_flags_ambiguity_for_synonym_role() -> None:
    """US185 — the synonym-fold UAT answer surfaces a RequestConfirmation through the engine."""
    result = await reconcile(
        MasterProfileData(),
        {"gap": "roles", "question": "current role?", "answer": "I'm the Owner at applire."},
        "interview",
        MockLLMProvider(),
    )
    assert result.ambiguities, "mock must surface a confirmation for the synonym-fold fixture"
    assert "Founder & Lead Developer" in result.ambiguities[0].question
    assert result.ambiguities[0].options


# ── #602 — a schema-rejected op is a WARNING, not a DEBUG whisper ────────────
#
# `_parse_ops` silently dropped a malformed op at DEBUG level — invisible in
# any production log configuration — with no indication of WHICH op type was
# rejected. A batch that quietly loses e.g. every `upsert_education` because
# the model drifted off-schema should show up in an operator's WARNING-level
# log, naming the op type, not require DEBUG tracing to even notice.


def test_parse_ops_rejection_is_logged_at_warning_with_the_op_type(caplog) -> None:
    from applire.services.profile.reconcile.engine import _parse_ops

    with caplog.at_level("WARNING", logger="applire.services.profile.reconcile.engine"):
        ops = _parse_ops([{"op": "upsert_education"}])  # missing required fields

    assert ops == []
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "upsert_education" in warnings[0].message


def test_parse_ops_rejection_with_no_op_key_logs_unknown_at_warning(caplog) -> None:
    from applire.services.profile.reconcile.engine import _parse_ops

    with caplog.at_level("WARNING", logger="applire.services.profile.reconcile.engine"):
        ops = _parse_ops([{"not_an_op_field": True}])

    assert ops == []
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "<unknown>" in warnings[0].message


@pytest.mark.asyncio
async def test_reconcile_timeout_is_not_retried_and_raises_reconcile_failed() -> None:
    """RULING B4-4 — a timeout already spent the whole LLM_TIMEOUT: no retry,
    ``ReconcileFailedError`` at once (chained), never an empty result."""
    from applire.exceptions import LLMTimeoutError

    exc = LLMTimeoutError("timed out after 180s")
    provider = _CountingProvider([exc, {"ops": []}])
    with pytest.raises(ReconcileFailedError) as info:
        await reconcile(MasterProfileData(), "info", "interview", provider)
    assert info.value.__cause__ is exc
    assert provider.calls == 1

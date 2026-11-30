# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GB-1 (ADR-096 cl. 8 amended 2026-11-27): a call whose reported token figure is
implausible is set aside — it counts 0 toward the day's instance cap and the admin
overview shows the call's details.

A seam test: the real recording wrapper -> the real queue and writer -> a real
SQLite session -> the real ``/api/admin/dashboard`` route and its pydantic response
model. Provider: an in-test double; zero network, zero provider calls.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from applire.config import settings
from applire.providers.llm import usage
from applire.providers.llm.base import LLMProvider
from applire.services import allowance
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from tests.unit.test_c1_instance_settings import (  # noqa: F401 — fixtures reused
    ORIGIN,
    Acting,
    _clean_overlay,
    env,
)
from tests.support.owners_1b import add_user


class _Reporting(LLMProvider):
    """Reports the given token figures the way an OpenAI-shaped SDK does."""

    _payer = "instance"
    _model = "test-model"

    def __init__(self, prompt: int, completion: int) -> None:
        super().__init__(timeout=5)
        self._figures = (prompt, completion)

    async def acomplete(self, prompt: str, **kwargs) -> str:
        usage.note_usage(SimpleNamespace(usage=SimpleNamespace(
            prompt_tokens=self._figures[0], completion_tokens=self._figures[1])))
        return "ok"

    async def aparse_json(self, prompt: str, **kwargs):
        return {}


@pytest.fixture
def counting(env, monkeypatch):  # noqa: F811
    db, client, acting, admin = env
    monkeypatch.setattr(settings, "allowance_policy", "allowance")
    monkeypatch.setattr(settings, "allowance_tokens_per_day", 1_000_000)
    usage.reset_sink_state()
    monkeypatch.setattr(usage, "_autostart", False)  # the test drives the writer (drain)
    usage.restore_sink()
    monkeypatch.setattr("applire.db.session.AsyncSessionLocal", async_sessionmaker(db.bind, expire_on_commit=False))
    yield db, client, admin
    usage.reset_sink_state()


async def _call(user, prompt: int, completion: int, stage: str = "cv.write") -> None:
    provider = usage.UsageRecordingProvider(_Reporting(prompt, completion))
    with usage.llm_usage_context(stage=stage, document_kind="cv", user_id=user.id):
        await provider.acomplete("hello")
    assert await usage.drain(5) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("prompt,completion", [(2**30, 10), (2**31, 5), (-5, 10), (10, 2**40)])
async def test_an_absurd_figure_counts_zero_toward_the_cap(counting, prompt, completion):
    db, _, _ = counting
    user = await add_user(db, email="someone@example.org")
    await _call(user, prompt, completion)
    assert await allowance.day_total(db) == 0
    assert usage.pending_instance_tokens() == 0
    assert not await allowance.day_cap_reached(db)
    from applire.models.llm_usage import LlmUsage

    total = (await db.execute(select(func.coalesce(func.sum(LlmUsage.total_tokens), 0)))).scalar_one()
    calls = (await db.execute(select(func.count(LlmUsage.id)))).scalar_one()
    assert (total, calls) == (0, 1)  # the call stays in the log, at zero


@pytest.mark.asyncio
async def test_the_warning_with_who_when_stage_and_figure_reaches_the_served_payload(counting):
    db, client, _ = counting
    user = await add_user(db, email="someone@example.org")
    await _call(user, 2**30, 10, stage="cover_letter.write")
    body = (await client.get("/api/admin/dashboard")).json()
    [item] = body["usage_set_aside"]
    assert item["user_id"] == str(user.id) and item["user_email"] == "someone@example.org"
    assert item["stage"] == "cover_letter.write" and item["document_kind"] == "cv"
    assert item["field"] == "prompt_tokens" and item["figure"] == 2**30
    assert item["provider"] == "reporting" and item["model"] == "test-model"
    assert item["at"]
    assert {"code": "usage_row_set_aside", "severity": "warning"} in body["notices"]
    notices = (await client.get("/api/admin/notices")).json()
    assert {"code": "usage_row_set_aside", "severity": "warning"} in notices["items"]
    assert body["usage_30d"]["total_tokens"] == 0


@pytest.mark.asyncio
async def test_a_normal_row_still_counts_and_raises_no_warning(counting):
    db, client, _ = counting
    user = await add_user(db, email="someone@example.org")
    await _call(user, 1200, 300)
    assert await allowance.day_total(db) == 1500
    body = (await client.get("/api/admin/dashboard")).json()
    assert body["usage_set_aside"] == []
    assert all(n["code"] != "usage_row_set_aside" for n in body["notices"])
    assert body["usage_30d"]["total_tokens"] == 1500


@pytest.mark.asyncio
async def test_an_absurd_row_does_not_stop_the_days_work_for_a_normal_one(counting):
    db, _, _ = counting
    user = await add_user(db, email="someone@example.org")
    await _call(user, 2**30, 0)
    await _call(user, 500, 500)
    assert await allowance.day_total(db) == 1000
    assert not await allowance.day_cap_reached(db)


@pytest.mark.asyncio
async def test_the_figure_just_inside_the_bound_counts(counting):
    db, client, _ = counting
    user = await add_user(db, email="someone@example.org")
    await _call(user, usage.PLAUSIBLE_CALL_TOKENS - 10, 10)
    assert await allowance.day_total(db) == usage.PLAUSIBLE_CALL_TOKENS
    assert (await client.get("/api/admin/dashboard")).json()["usage_set_aside"] == []


@pytest.mark.asyncio
async def test_the_stored_list_is_bounded_newest_first(counting):
    from applire.services.admin import set_aside

    db, client, _ = counting
    user = await add_user(db, email="someone@example.org")
    for i in range(set_aside.KEPT + 3):
        await _call(user, 2**30 + i, 0, stage=f"s{i}")
    items = (await client.get("/api/admin/dashboard")).json()["usage_set_aside"]
    assert len(items) == set_aside.KEPT
    assert items[0]["stage"] == f"s{set_aside.KEPT + 2}"


# --- Ruling H-3: "Gelesen" / "Mark as read" is per admin ----------------------


@pytest.fixture
def two_admins(counting, env):  # noqa: F811
    db, client, admin_a = counting
    acting = env[2]
    return db, client, acting, admin_a


async def _shown(client) -> tuple[list[str], bool, bool]:
    body = (await client.get("/api/admin/dashboard")).json()
    notices = (await client.get("/api/admin/notices")).json()["items"]
    warning = {"code": "usage_row_set_aside", "severity": "warning"}
    return [i["stage"] for i in body["usage_set_aside"]], warning in body["notices"], warning in notices


async def _read(client, through: str):
    return await client.post(
        "/api/admin/dashboard/usage-set-aside/read", json={"through": through}, headers=ORIGIN
    )


@pytest.mark.asyncio
async def test_mark_as_read_hides_the_warning_for_that_admin_only(two_admins):
    db, client, acting, admin_a = two_admins
    admin_b = await add_user(db, email="second-admin@example.org", role="admin")
    user = await add_user(db, email="someone@example.org")
    await _call(user, 2**30, 0, stage="first")
    [newest] = (await client.get("/api/admin/dashboard")).json()["usage_set_aside"]

    res = await _read(client, newest["at"])
    assert res.status_code == 200 and res.json()["read_through"]
    assert await _shown(client) == ([], False, False)

    acting.user_id = admin_b.id
    assert await _shown(client) == (["first"], True, True)


@pytest.mark.asyncio
async def test_a_later_warning_shows_again_to_the_admin_who_read_the_earlier_one(two_admins):
    db, client, _acting, _admin_a = two_admins
    user = await add_user(db, email="someone@example.org")
    await _call(user, 2**30, 0, stage="first")
    [newest] = (await client.get("/api/admin/dashboard")).json()["usage_set_aside"]
    assert (await _read(client, newest["at"])).status_code == 200
    assert await _shown(client) == ([], False, False)

    await _call(user, 2**31, 0, stage="second")
    assert await _shown(client) == (["second"], True, True)


@pytest.mark.asyncio
async def test_a_read_mark_in_the_future_hides_no_later_warning(two_admins):
    db, client, _acting, _admin_a = two_admins
    user = await add_user(db, email="someone@example.org")
    await _call(user, 2**30, 0, stage="first")
    assert (await _read(client, "2999-01-01T00:00:00+00:00")).status_code == 200
    assert await _shown(client) == ([], False, False)
    await _call(user, 2**30, 0, stage="second")
    assert await _shown(client) == (["second"], True, True)


@pytest.mark.asyncio
async def test_mark_as_read_is_refused_to_a_non_admin(two_admins):
    db, client, acting, admin_a = two_admins
    user = await add_user(db, email="someone@example.org")
    await _call(user, 2**30, 0, stage="first")
    acting.user_id = user.id
    assert (await _read(client, "2999-01-01T00:00:00+00:00")).status_code == 403
    acting.user_id = admin_a.id
    assert await _shown(client) == (["first"], True, True)


@pytest.mark.parametrize("figure", [float("inf"), float("-inf"), float("nan"), "12x", None])
def test_a_figure_that_is_no_whole_number_sets_the_row_aside_without_raising(figure):
    row = usage._set_aside({"prompt_tokens": figure, "completion_tokens": 10, "stage": "cv.write"})
    if figure is None:  # an absent figure is a zero, not an implausible one
        assert "_set_aside" not in row
        return
    assert row["_set_aside"]["field"] == "prompt_tokens"
    assert (row["prompt_tokens"], row["completion_tokens"], row["total_tokens"]) == (0, 0, 0)


class _EarlierClock(datetime):
    """``datetime`` whose ``now`` lies ten minutes back: a call that ran before
    the read mark and reaches the writer only after it (queued meanwhile)."""

    @classmethod
    def now(cls, tz=None):  # noqa: ANN001, ANN206
        return datetime.now(tz) - timedelta(minutes=10)


@pytest.mark.asyncio
async def test_a_call_written_after_the_read_shows_even_when_it_ran_before_the_mark(
    two_admins, monkeypatch
):
    db, client, _acting, _admin_a = two_admins
    user = await add_user(db, email="someone@example.org")
    await _call(user, 2**30, 0, stage="first")
    [newest] = (await client.get("/api/admin/dashboard")).json()["usage_set_aside"]
    assert (await _read(client, newest["at"])).status_code == 200
    assert await _shown(client) == ([], False, False)

    with monkeypatch.context() as patched:
        patched.setattr(usage, "datetime", _EarlierClock)
        await _call(user, 2**31, 0, stage="queued")
    assert await _shown(client) == (["queued"], True, True)

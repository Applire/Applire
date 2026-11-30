# Copyright (C) 2026 Tobias Rosenbaum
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
"""RULING SG-16 (answers V-4): on a document import (CV upload, CV paste,
LinkedIn, XING) a DIFFERING value for an already filled field of a language
(level), certificate (issuer, dates), degree (field, dates, grade) or
publication (venue, date, DOI, URL) becomes a keep-mine / take-the-new-one
question in the profile review — the dispute act V-5 and the summary use.
The stored value stays until the person answers. An interview answer keeps
the fill-only rule.

One seam test per applier, through the upload door's real writer
(``_apply_merge``: the reconcile core on a double, ``apply_ops``, the
certificate union, the import's metadata step and the committer); both answers
through the REST route and through the agent door (``mcp.call_tool``)."""

from __future__ import annotations

import copy
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.support.profile_factory import HARNESS_USER_ID, make_master_profile, retire_live_profiles

L = "61111111-1111-4111-8111-111111111111"
C = "62222222-2222-4222-8222-222222222222"
E = "63333333-3333-4333-8333-333333333333"
PUB = "64444444-4444-4444-8444-444444444444"


def _profile() -> dict:
    return {
        "personal_info": {"name": "Daniel Beispiel", "email": "daniel@example.de"},
        "work_experience": [{"company": "Cargonaut GmbH", "role": "Backend Engineer", "start_date": "2020-01"}],
        "languages": [{"id": L, "language": "German", "level": "Learning"}],
        "certifications": [{"id": C, "name": "AWS Certified Solutions Architect", "issuing_organization": "Amazon Web Services",
                            "date_obtained": "2021-05"}],
        "education": [{"id": E, "institution": "TU Beispielstadt", "degree": "M.Sc.", "field": "Informatik",
                       "start_date": "2012-10", "end_date": "2015-03", "grade": "1,7"}],
        "publications": [{"id": PUB, "title": "Latency budgets in practice", "venue": "Beispiel-Konferenz 2019",
                          "published_date": "2019-09", "doi": "10.1000/beispiel.1", "url": "https://example.org/a"}],
    }


#: section, op the reconciler emits, the field in dispute, stored value, incoming value
CASES = {
    "languages": ({"op": "upsert_language", "language": "German", "level": "B1"}, L, "level", "Learning", "B1"),
    "certifications": ({"op": "upsert_certification", "name": "AWS Certified Solutions Architect",
                        "issuing_organization": "Amazon Web Services", "date_obtained": "2022-05"},
                       C, "date_obtained", "2021-05", "2022-05"),
    "education": ({"op": "upsert_education", "institution": "TU Beispielstadt", "degree": "M.Sc.",
                   "field": "Informatik", "start_date": "2012-10", "end_date": "2015-03", "grade": "1,3"},
                  E, "grade", "1,7", "1,3"),
    "publications": ({"op": "upsert_publication", "title": "Latency budgets in practice",
                      "venue": "Beispiel Journal"}, PUB, "venue", "Beispiel-Konferenz 2019", "Beispiel Journal"),
}


@pytest_asyncio.fixture
async def db():
    import importlib
    import pkgutil

    import applire.models  # noqa: F401

    for _m in pkgutil.iter_modules(applire.models.__path__):
        importlib.import_module(f"applire.models.{_m.name}")
    from applire.db.session import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


class _Provider:
    """The reconcile call answers ``ops``; every other call a harmless default."""

    def __init__(self, ops):
        self.reply = {"ops": ops, "ambiguities": [], "denials": []}

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            return copy.deepcopy(self.reply)
        return {"approved": True}

    async def acomplete(self, prompt, **kw):
        return "unused"


async def _seed(db, profile_json=None):
    await retire_live_profiles(db)
    db.add(make_master_profile(profile_json=profile_json or _profile()))
    await db.commit()


async def _vault(db) -> dict:
    from applire.models.profile import MasterProfile

    db.expire_all()
    rows = (await db.execute(select(MasterProfile))).scalars().all()
    return [r for r in rows if (r.profile_json or {}).get("work_experience")][-1].profile_json


def _incoming(section: str, op: dict) -> dict:
    """The document the import extracted: the same entry, as the op names it."""
    entry = {k: v for k, v in op.items() if k != "op"}
    return {"personal_info": {"name": "Daniel Beispiel"},
            "work_experience": [{"company": "Cargonaut GmbH", "role": "Backend Engineer", "start_date": "2020-01"}],
            section: [entry]}


async def _import(db, ops, incoming, source="cv_upload"):
    from applire.providers.embedding.noop import NoopEmbeddingProvider
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _apply_merge

    return await _apply_merge(
        db, MasterProfileData.model_validate(incoming), source=source,
        emb_provider=NoopEmbeddingProvider(), provider=_Provider(ops), user_id=HARNESS_USER_ID,
    )


def _open_disputes(pj) -> list[dict]:
    return [c for c in (pj.get("metadata") or {}).get("pending_conflicts") or [] if not c.get("resolved")]


def _entry(pj, section, entity_id) -> dict:
    return next(e for e in pj[section] if e["id"] == entity_id)


# ── one seam test per applier ──────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("section", sorted(CASES))
async def test_a_differing_filled_value_on_an_import_is_asked_and_kept_until_answered(db, section):
    op, eid, field, stored, new = CASES[section]
    await _seed(db)
    await _import(db, [op], _incoming(section, op))
    pj = await _vault(db)
    disputes = _open_disputes(pj)
    assert [(d["section"], d["field"], d["entity_id"], d["existing_value"], d["incoming_value"], d["source"])
            for d in disputes] == [(section, field, eid, stored, new, "cv_upload")]
    assert _entry(pj, section, eid)[field] == stored


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["cv_upload", "cv_paste", "linkedin_import", "xing_import"])
async def test_every_document_import_asks(source):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import UpsertLanguage

    out = apply_ops(MasterProfileData.model_validate(_profile()),
                    [UpsertLanguage(op="upsert_language", language="German", level="B1")], source)
    assert [(c.field, c.existing_value, c.incoming_value, c.source) for c in out.conflicts] == [
        ("level", "Learning", "B1", source)]
    assert out.profile.languages[0].level == "Learning"


@pytest.mark.parametrize("source", ["interview", "agent_interview", "testimony", "manual_edit"])
def test_an_answer_keeps_the_fill_only_rule(source):
    """Captured gate-set reconcile record 1713 (an interview answer): the model
    restated German at B1 over a stored "Learning"; the applier keeps the stored
    level, as today, until the merge prompt is rewritten (wave 3)."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import UpsertLanguage

    out = apply_ops(MasterProfileData.model_validate(_profile()),
                    [UpsertLanguage(op="upsert_language", language="German", level="B1")], source)
    assert out.conflicts == []
    assert out.profile.languages[0].level == "Learning"


@pytest.mark.parametrize("section, op", [
    # a date that only adds precision to the stored one is not a different date
    ("certifications", {"op": "upsert_certification", "name": "AWS Certified Solutions Architect",
                        "date_obtained": "2021"}),
    ("education", {"op": "upsert_education", "institution": "TU Beispielstadt", "degree": "M.Sc.",
                   "start_date": "2012-10-01", "end_date": "2015"}),
    # the same level in the other language
    ("languages", {"op": "upsert_language", "language": "German", "level": "Learning"}),
    # the same grade with the other decimal mark
    ("education", {"op": "upsert_education", "institution": "TU Beispielstadt", "degree": "M.Sc.", "grade": "1.7"}),
    # case and spacing only
    ("publications", {"op": "upsert_publication", "title": "Latency budgets in practice",
                      "doi": "10.1000/BEISPIEL.1 ", "url": "https://example.org/a"}),
    # nothing said about the field
    ("publications", {"op": "upsert_publication", "title": "Latency budgets in practice"}),
])
def test_the_same_fact_in_another_form_is_not_asked(section, op):
    from pydantic import TypeAdapter

    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import ReconcileOp

    parsed = TypeAdapter(ReconcileOp).validate_python(op)
    out = apply_ops(MasterProfileData.model_validate(_profile()), [parsed], "cv_upload")
    assert out.conflicts == []


def test_a_native_level_in_german_and_english_is_the_same_level():
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import UpsertLanguage

    pj = _profile()
    pj["languages"] = [{"id": L, "language": "German", "level": "Muttersprache"}]
    out = apply_ops(MasterProfileData.model_validate(pj),
                    [UpsertLanguage(op="upsert_language", language="German", level="Native")], "linkedin_import")
    assert out.conflicts == []


@pytest.mark.parametrize("stored, incoming", [
    # the shapes of captured gate-set imports (records 93, 465 and 907)
    ("B2 (gut)", "Gut"),
    ("Verhandlungssicher, C1", "verhandlungssicher"),
    ("Gut", "B2 (gut)"),
])
def test_a_level_that_only_says_less_or_more_of_the_same_words_is_not_asked(stored, incoming):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import UpsertLanguage

    pj = _profile()
    pj["languages"] = [{"id": L, "language": "German", "level": stored}]
    out = apply_ops(MasterProfileData.model_validate(pj),
                    [UpsertLanguage(op="upsert_language", language="German", level=incoming)], "cv_upload")
    assert out.conflicts == []
    assert out.profile.languages[0].level == stored


@pytest.mark.parametrize("stored, incoming", [
    ("B2", "Gut"),  # another scale: the person decides (gate-set record 1319)
    ("Learning", "Limited working; B1"),  # gate-set record 775
])
def test_a_level_in_other_words_is_asked(stored, incoming):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import UpsertLanguage

    pj = _profile()
    pj["languages"] = [{"id": L, "language": "German", "level": stored}]
    out = apply_ops(MasterProfileData.model_validate(pj),
                    [UpsertLanguage(op="upsert_language", language="German", level=incoming)], "cv_upload")
    assert [(c.existing_value, c.incoming_value) for c in out.conflicts] == [(stored, incoming)]


def test_an_empty_field_is_still_filled_without_a_question():
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import UpsertCertification

    pj = _profile()
    pj["certifications"][0]["issuing_organization"] = None
    out = apply_ops(MasterProfileData.model_validate(pj), [UpsertCertification(
        op="upsert_certification", name="AWS Certified Solutions Architect", issuing_organization="AWS")], "cv_upload")
    assert out.conflicts == []
    assert out.profile.certifications[0].issuing_organization == "AWS"


@pytest.mark.asyncio
async def test_a_certificate_the_model_did_not_emit_is_asked_once_by_the_union(db):
    """The deterministic certificate union (#190) reads the document's certificate
    even when the model routed it elsewhere: the differing date is asked there too,
    and once when both the op and the union see it."""
    op, eid, field, stored, new = CASES["certifications"]
    await _seed(db)
    await _import(db, [], _incoming("certifications", op))
    pj = await _vault(db)
    assert [(d["field"], d["incoming_value"]) for d in _open_disputes(pj)] == [(field, new)]
    assert _entry(pj, "certifications", eid)[field] == stored
    # the next import of the same document, now with the op: still ONE question
    await _import(db, [op], _incoming("certifications", op))
    assert len(_open_disputes(await _vault(db))) == 1


# ── both answers: the REST route (the web review's card) ───────────────────


async def _client(db):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers.profile import router

    app = FastAPI()
    app.include_router(router)

    async def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=HARNESS_USER_ID))
    app.dependency_overrides[get_auth_provider] = lambda: auth
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers={"Origin": "http://test"})


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, expect", [("existing", "stored"), ("incoming", "new")])
@pytest.mark.parametrize("section", sorted(CASES))
async def test_both_answers_through_the_route(db, section, answer, expect):
    op, eid, field, stored, new = CASES[section]
    await _seed(db)
    await _import(db, [op], _incoming(section, op))
    did = _open_disputes(await _vault(db))[0]["conflict_id"]
    async with await _client(db) as client:
        r = await client.post(f"/api/profile/conflicts/{did}/resolve", json={"resolution": answer})
    assert r.status_code == 200, r.text
    pj = await _vault(db)
    assert _entry(pj, section, eid)[field] == (stored if expect == "stored" else new)
    assert _open_disputes(pj) == []


@pytest.mark.asyncio
async def test_the_question_crosses_the_import_response_and_the_health_hub(db):
    """The web review reads the dispute through the profile route; the import's
    own answer counts it (``merge_conflicts``)."""
    op = CASES["languages"][0]
    await _seed(db)
    outcome = await _import(db, [op], _incoming("languages", op))
    assert [(c.field, c.incoming_value) for c in outcome.conflicts] == [("level", "B1")]
    async with await _client(db) as client:
        r = await client.get("/api/profile")
    assert r.status_code == 200, r.text
    parked = r.json()["profile"]["metadata"]["pending_conflicts"]
    assert [(c["section"], c["field"], c["entity_id"], c["existing_value"], c["incoming_value"]) for c in parked] == [
        ("languages", "level", L, "Learning", "B1")]


# ── the agent door: the profile review through mcp.call_tool ───────────────


async def _call(db, tool, args):
    from applire.mcp.server import mcp

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider", return_value=_Provider([])),
        patch("applire.mcp.server._current_user_id", AsyncMock(return_value=HARNESS_USER_ID)),
    ):
        out = await mcp.call_tool(tool, args)
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


@pytest.mark.asyncio
@pytest.mark.parametrize("reply, level", [("B1", "B1"), ("Learning", "Learning")])
async def test_the_agent_door_asks_in_the_profile_review_and_either_value_answers(db, reply, level):
    op = CASES["languages"][0]
    await _seed(db)
    await _import(db, [op], _incoming("languages", op))
    started = await _call(db, "run_interview", {})
    question = started["first_question"]
    assert "Learning" in question and "B1" in question and "Level" in question
    await _call(db, "send_message", {"session_id": started["session_id"], "message": reply})
    pj = await _vault(db)
    assert _entry(pj, "languages", L)["level"] == level
    assert _open_disputes(pj) == []


def test_the_new_fields_have_words_for_the_backend_written_question():
    from applire.services.profile.field_labels import field_label

    for field in ("date_obtained", "expiry_date", "venue", "published_date", "doi"):
        for lang in ("de", "en"):
            label = field_label("publications", field, lang)
            assert "_" not in label and label[0].isupper(), (field, lang, label)


@pytest.mark.asyncio
async def test_the_certificate_applier_asks_without_the_union(db):
    """The op alone (the document's certificate list did not carry it) asks."""
    op, eid, field, stored, new = CASES["certifications"]
    await _seed(db)
    incoming = _incoming("certifications", op)
    incoming.pop("certifications")
    await _import(db, [op], incoming)
    pj = await _vault(db)
    assert [(d["field"], d["incoming_value"]) for d in _open_disputes(pj)] == [(field, new)]
    assert _entry(pj, "certifications", eid)[field] == stored


# ── MD-SG8: the review question names the entry (#604/#626) ───────────────

Q_LEVEL_EN = ("Your profile has two values for Level (German): currently 'Learning', "
              "but a CV you uploaded said 'B1'. Which is correct?")


@pytest.mark.parametrize("section, field, entity, lang, label", [
    ("languages", "level", "German", "en", "Level (German)"),
    ("languages", "level", "German", "de", "Niveau (German)"),
    ("work_experience", "end_date", "Senior Engineer @ Acme", "en", "End date (Senior Engineer @ Acme)"),
    ("certifications", "date_obtained", "AWS Certified Solutions Architect @ Amazon Web Services", "de",
     "Erworben (AWS Certified Solutions Architect @ Amazon Web Services)"),
    # no entry resolves: the section stands in, as before
    ("languages", "level", None, "en", "Level (Languages)"),
    ("languages", "level", "  ", "de", "Niveau (Sprachen)"),
])
def test_the_question_names_the_entry_and_falls_back_to_the_section(section, field, entity, lang, label):
    from applire.services.interview_graph import conflict_question

    q = conflict_question(section, field, "a", "b", lang, source="cv_upload", entity_label=entity)
    assert f" {label}: " in q["question"]


@pytest.mark.asyncio
async def test_the_web_route_asks_with_the_entry(db):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers import session as session_router

    op = CASES["languages"][0]
    await _seed(db)
    await _import(db, [op], _incoming("languages", op))
    app = FastAPI()
    app.include_router(session_router.router)

    async def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[session_router._get_provider] = lambda: _Provider([])
    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=HARNESS_USER_ID))
    app.dependency_overrides[get_auth_provider] = lambda: auth
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                           headers={"Origin": "http://test"}) as client:
        r = await client.post("/api/session/profile-review", json={})
    assert r.status_code == 201, r.text
    assert r.json()["first_question"] == Q_LEVEL_EN


@pytest.mark.asyncio
async def test_the_agent_door_asks_with_the_entry(db):
    op = CASES["languages"][0]
    await _seed(db)
    await _import(db, [op], _incoming("languages", op))
    started = await _call(db, "run_interview", {})
    assert started["first_question"] == Q_LEVEL_EN

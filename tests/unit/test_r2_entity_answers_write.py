# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-063 (amended 2026-12-25) — the answer to "is this the same entry?" writes what
it says or leaves the question open; it never closes the question with nothing stored."""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401
from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_profile_doors import (  # noqa: F401
    Provider, _card_client, _import, _mcp, _profile, _seed, _vault, db,
)

TU = "TU Musterstadt"
#: section -> (stored entries, the incoming op, a field only the incoming one holds)
CASES = {
    "education": (
        [{"id": "e1", "institution": TU, "degree": "Bachelor", "field": "Logistik"},
         {"id": "e2", "institution": TU, "degree": "Master", "field": "Logistik"}],
        {"op": "upsert_education", "institution": TU, "degree": "Zertifikatsstudium Statistik", "grade": "1,3",
         "bullets": ["Projektarbeit zur Tourenplanung"]},
        ("grade", "1,3"),
    ),
    "certifications": (
        [{"id": "e1", "name": "Scrum Master", "issuing_organization": "Scrum.org"}],
        {"op": "upsert_certification", "name": "Scrum Master", "issuing_organization": "Beispiel Akademie",
         "credential_url": "https://example.org/c/1"},
        ("credential_url", "https://example.org/c/1"),
    ),
    "publications": (
        [{"id": "e1", "title": "Tourenplanung"}],
        {"op": "upsert_publication", "title": "Tourenplanung im Mittelstand", "venue": "Logistik heute"},
        ("venue", "Logistik heute"),
    ),
}
#: the three families whose answer was already written in the review, for the doors
#: and the "which entry" option they share with the others
for _section, _name, _op in (
    ("work_experience", "company", "upsert_work"), ("projects", "name", "upsert_project"),
    ("volunteer_activities", "organization", "upsert_volunteer"),
):
    CASES[_section] = (
        [{"id": "e1", _name: "Nordhafen", "role": "Leitung"}],
        {"op": _op, "ref": "n1", _name: "Nordhafen", "role": "Leitung", "end_date": "2012-05"},
        ("end_date", "2012-05"),
    )
#: a second stored entry the same question lists too
SECOND = {
    "certifications": {"id": "e2", "name": "Scrum Master", "issuing_organization": "Scrum Alliance"},
    "publications": {"id": "e2", "title": "Mittelstand"},
    "work_experience": {"id": "e2", "company": "Nordhafen", "role": "Leitung"},
    "projects": {"id": "e2", "name": "Nordhafen", "role": "Leitung"},
    "volunteer_activities": {"id": "e2", "organization": "Nordhafen", "role": "Leitung"},
}
DOORS = ("session", "agent", "resolve", "in_turn")


def _open(pj):
    return [c for c in (pj.get("metadata") or {}).get("pending_confirmations") or [] if not c["resolved"]]


async def _raise_ask(db, section, stored=None):
    entries, op, _ = CASES[section]
    provider = Provider([op])
    await _seed(db, _profile(**{section: stored or entries}))
    await _import(db, provider, None)
    (ask,) = [c for c in _open(await _vault(db)) if c["context"]["section"] == section]
    return ask, provider


async def _answer(db, door, ask, option, provider):
    """``option`` through a real door; the text the person sees on the button."""
    if door == "agent":
        opened = await _mcp("run_interview", {}, db, provider)
        return await _mcp("send_message", {"session_id": opened["session_id"], "message": option}, db, provider)
    if door == "session":
        from applire.services.session import create_profile_review_session, send_message

        opened = await create_profile_review_session(db, provider, user_id=HARNESS_USER_ID)
        return await send_message(opened.session_id, option, db, provider, user_id=HARNESS_USER_ID)
    if door == "in_turn":
        return await _answer_in_turn(db, ask, option, provider)
    async with await _card_client(db) as ac:
        return await ac.post("/api/profile/confirmations/resolve",
                             json={"confirmation_id": ask["confirmation_id"], "chosen_option": option})


async def _answer_in_turn(db, ask, option, provider):
    """The gap interview whose own answer raised the question."""
    from unittest.mock import AsyncMock, patch

    from sqlalchemy import select

    from applire.models.profile import MasterProfile
    from applire.models.session import InterviewSession
    from applire.schemas.session import SessionMessageResponse
    from applire.services import session as sm

    pj = await _vault(db)
    profile = next(r for r in (await db.execute(select(MasterProfile))).scalars() if r.profile_json == pj)
    state = sm._build_state(
        mode="guided", job_id=None, gap_analysis_id=None, profile_id=profile.id, critical_gaps=["g1"],
        gap_categories={"g1": "skill"}, gap_clusters_by_id={}, current_question="?", hard_ceiling=9)
    state.update(resolving_confirmation=True, pending_interview_confirmation={
        k: ask[k] for k in ("confirmation_id", "question", "options", "context", "question_i18n",
                            "options_i18n", "option_keys")})
    record = InterviewSession(
        user_id=HARNESS_USER_ID, profile_id=profile.id, mode="guided", status="active", state=state,
        hard_ceiling=9, expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    db.add(record)
    await db.commit()
    done = SessionMessageResponse(complete=True, gaps_remaining=0)
    with patch.object(sm, "_ask_or_complete_at", AsyncMock(return_value=done)):
        return await sm.send_message(record.id, option, db, provider, user_id=HARNESS_USER_ID)


def _option(ask, key):
    """The rendered German text of the first option whose key starts with ``key``."""
    i = next(i for i, k in enumerate(ask["option_keys"]) if k.split(":")[0] == key)
    return ask["options_i18n"][i]["de"]


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS)
@pytest.mark.parametrize("section", CASES)
async def test_different_keeps_both(db, section, door):
    ask, provider = await _raise_ask(db, section)
    before = len(CASES[section][0])
    await _answer(db, door, ask, _option(ask, "distinct"), provider)
    pj = await _vault(db)
    field, value = CASES[section][2]
    assert len(pj[section]) == before + 1 and pj[section][-1][field] == value
    assert _open(pj) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS)
@pytest.mark.parametrize("section", CASES)
async def test_same_merges_into_the_entry_the_option_names(db, section, door):
    ask, provider = await _raise_ask(db, section)
    await _answer(db, door, ask, _option(ask, "merge"), provider)
    pj = await _vault(db)
    field, value = CASES[section][2]
    assert len(pj[section]) == len(CASES[section][0]) and pj[section][0][field] == value
    assert _open(pj) == []


# ── which entry "the same" means ───────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("section", CASES)
async def test_a_question_over_two_entries_names_each_and_merges_into_the_chosen_one(db, section):
    stored = CASES[section][0] if section == "education" else [*CASES[section][0], SECOND[section]]
    ask, provider = await _raise_ask(db, section, stored)
    assert sorted(ask["option_keys"]) == ["distinct", "merge:e1", "merge:e2"]
    assert len({o["de"] for o in ask["options_i18n"]}) == 3, "each entry is a button of its own"
    texts = dict(zip(ask["option_keys"], ask["options_i18n"]))
    await _answer(db, "resolve", ask, texts["merge:e2"]["de"], provider)
    pj = await _vault(db)
    field, value = CASES[section][2]
    assert [e[field] for e in pj[section]] == [None, value] and _open(pj) == []


@pytest.mark.asyncio
async def test_what_differs_becomes_a_question_and_is_not_dropped(db):
    ask, provider = await _raise_ask(db, "certifications")
    await _answer(db, "session", ask, _option(ask, "merge"), provider)
    pj = await _vault(db)
    assert pj["certifications"][0]["issuing_organization"] == "Scrum.org"
    assert [(c["field"], c["incoming_value"]) for c in pj["metadata"]["pending_conflicts"]] == [
        ("issuing_organization", "Beispiel Akademie")]


async def _park_as_before(db, section, **context):
    """The stored question as an earlier version left it: no ids, one "same" answer."""
    (q,) = _open(await _vault(db))
    old = {k: v for k, v in q["context"].items() if k != "existing_ids"}
    await _rewrite_ask(db, context={**old, **context}, option_keys=["merge", "distinct"],
                       options=["Same — merge them", "Different — keep both"], options_i18n=None)


async def _rewrite_ask(db, **fields):
    from applire.services.profile.commit import authorized_profile_write
    from applire.models.profile import MasterProfile
    from sqlalchemy import select

    pj = await _vault(db)
    (q,) = _open(pj)
    q.update(fields)
    row = next(r for r in (await db.execute(select(MasterProfile))).scalars() if r.profile_json["work_experience"])
    with authorized_profile_write():
        row.profile_json = {**pj}
    await db.commit()


@pytest.mark.asyncio
async def test_a_question_from_before_is_offered_again_with_the_entries_named(db):
    ask, provider = await _raise_ask(db, "education")
    await _park_as_before(db, "education")
    opened = await _mcp("run_interview", {}, db, provider)
    assert len(opened["choices"]) == 3 and "Master" in opened["choices"][1]
    await _mcp("send_message", {"session_id": opened["session_id"], "message": opened["choices"][1]}, db, provider)
    pj = await _vault(db)
    assert [e["grade"] for e in pj["education"]] == [None, "1,3"] and _open(pj) == []


# ── not written: the question stays open ───────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", DOORS)
@pytest.mark.parametrize("answer", ["cannot_be_written", "names_no_option"])
async def test_an_answer_that_writes_nothing_leaves_the_question_open_and_says_so(db, door, answer):
    from applire.models.profile import MasterProfile  # noqa: F401

    ask, provider = await _raise_ask(db, "publications")
    option = _option(ask, "distinct")
    if answer == "cannot_be_written":
        await _park_as_before(db, "publications", incoming={"nonsense": True})
        (ask,), option = _open(await _vault(db)), "Different — keep both"
    else:
        option = "weiß ich gerade nicht"
    out = await _answer(db, door, ask, option, provider)
    pj = await _vault(db)
    assert len(pj["publications"]) == 1 and len(_open(pj)) == 1
    if door == "resolve":
        assert (out.status_code, out.json()["detail"]) == (409, "answer_not_saved")
        return
    question = out["question"] if door == "agent" else out.question
    complete = out["complete"] if door == "agent" else out.complete
    assert not complete and question.startswith((
        "Deine Antwort konnte nicht gespeichert werden", "Your answer could not be saved",
    ) if answer == "cannot_be_written" else ("Deine Antwort passt zu keiner", "Your answer doesn't match"))


@pytest.mark.asyncio
async def test_the_second_such_answer_moves_on_and_still_keeps_the_question(db):
    _ask, provider = await _raise_ask(db, "publications")
    opened = await _mcp("run_interview", {}, db, provider)
    for _ in range(2):
        out = await _mcp("send_message", {"session_id": opened["session_id"], "message": "keine Ahnung"}, db, provider)
    pj = await _vault(db)
    assert out["complete"] is True and len(_open(pj)) == 1 and len(pj["publications"]) == 1


@pytest.mark.asyncio
async def test_closing_the_question_alone_is_refused(db):
    from applire.services.profile import AnswerNotWrittenError, resolve_confirmation

    ask, _provider = await _raise_ask(db, "education")
    with pytest.raises(AnswerNotWrittenError):
        await resolve_confirmation(ask["confirmation_id"], "distinct", db, user_id=HARNESS_USER_ID)
    assert len(_open(await _vault(db))) == 1


# ── a question without keys (before #669, or asked by the model) ───────────

#: section -> its option wordings from before #669, and today's in both languages
KEYLESS = {
    "work_experience": (["Same position — merge them", "Different — keep both"],
                        ["Dieselbe Position — zusammenführen", "Unterschiedlich — beide behalten"]),
    "education": (["Same entry — merge them", "Different — keep both"],
                  ["Dieselbe Ausbildung — zusammenführen", "Unterschiedlich — beide behalten"]),
}


async def _keyless(db, section, form):
    """The stored question of an older version; ``form``: which wordings it carries."""
    ask, provider = await _raise_ask(db, section)
    en, de = KEYLESS[section]
    await _park_as_before(db, section, existing_ids=["e1"])
    await _rewrite_ask(db, option_keys=[], options={"de": de}.get(form, en),
                       options_i18n=[{"de": d, "en": e} for d, e in zip(de, en)] if form == "both" else None)
    (ask,) = _open(await _vault(db))
    return ask, provider


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["session", "agent"])
@pytest.mark.parametrize("button", [0, 1])
@pytest.mark.parametrize("form,lang", [("en", 0), ("de", 1), ("both", 0), ("both", 1)])
@pytest.mark.parametrize("section", KEYLESS)
async def test_a_keyless_question_is_answered_by_each_of_its_buttons(db, section, form, lang, button, door):
    ask, provider = await _keyless(db, section, form)
    await _answer(db, door, ask, f" {KEYLESS[section][lang][button].upper()} ", provider)
    pj = await _vault(db)
    field, value = CASES[section][2]
    before = len(CASES[section][0])
    assert _open(pj) == [] and len(pj[section]) == before + button
    assert pj[section][-1 if button else 0][field] == value


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["session", "agent"])
@pytest.mark.parametrize("text", ["not the same", "nicht dasselbe", "neither", "Same", "keep both, please"])
@pytest.mark.parametrize("section", KEYLESS)
async def test_the_persons_own_words_never_decide_a_keyless_question(db, section, text, door):
    ask, provider = await _keyless(db, section, "both")
    before = (await _vault(db))[section]
    out = await _answer(db, door, ask, text, provider)
    pj = await _vault(db)
    assert pj[section] == before and len(_open(pj)) == 1
    assert (out["complete"] if door == "agent" else out.complete) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("option", ["Not the same", "Do not merge", "Yes", "Which title is right?"])
async def test_an_offered_option_that_means_neither_writes_nothing(db, option):
    from applire.services.session import ConfirmationAnswerUnmatched, _apply_engagement_confirmation

    ask, _provider = await _keyless(db, "education", "en")
    with pytest.raises(ConfirmationAnswerUnmatched):
        await _apply_engagement_confirmation(None, None, {**ask, "options": [option]}, option, session_id="s")


def test_a_name_inside_an_old_option_decides_nothing():
    """The certificate's own name stands inside its "add" option."""
    from applire.services.profile.reconcile.confirmations import entity_option_meaning

    assert entity_option_meaning("Add 'Same Day Merge' as a separate certification") == "distinct"
    assert entity_option_meaning("Same certification — merge") == "merge"


@pytest.mark.asyncio
async def test_a_keyless_question_with_unreadable_options_is_offered_again_with_the_standard_ones(db):
    _ask, provider = await _keyless(db, "education", "en")
    await _rewrite_ask(db, options=["Ja", "Nein"])
    opened = await _mcp("run_interview", {}, db, provider)
    assert set(opened["choices"]) & {o for form in KEYLESS["education"] for o in form}
    await _mcp("send_message", {"session_id": opened["session_id"], "message": opened["choices"][1]}, db, provider)
    pj = await _vault(db)
    assert len(pj["education"]) == 3 and _open(pj) == []


@pytest.mark.asyncio
async def test_the_engine_gives_a_question_the_model_asked_its_keys():
    from applire.services.profile.reconcile import engine
    from applire.schemas.profile import MasterProfileData

    entries, op, _ = CASES["work_experience"]
    ask = {"question": "Is it a separate position?", "options": ["merge", "add_separate"],
           "context": {"section": "work_experience", "incoming": op, "existing_ids": ["e1"]}}

    class Asks(Provider):
        async def aparse_json(self, prompt, system=None, **kw):
            return {"ops": [], "ambiguities": [ask], "denials": []}

    out = await engine.reconcile(
        MasterProfileData.model_validate(_profile(work_experience=entries)), {}, "cv_upload", Asks())
    (got,) = out.ambiguities
    assert got.option_keys == ["merge", "distinct"] and got.question == ask["question"]
    assert got.options_i18n[0] == {"en": "Same position — merge them", "de": "Dieselbe Position — zusammenführen"}


# ── every section that can ask ─────────────────────────────────────────────


def test_every_section_that_can_ask_has_an_executor():
    """A new section that raises the question without a writer fails here."""
    from applire.services.profile.reconcile import apply, confirmations, engine
    from applire.services.profile.reconcile.entity_answer import EXECUTORS

    asked = set()
    for path in Path(apply.__file__).parent.parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "entity_dupe_confirmation":
                section = next(k.value for k in node.keywords if k.arg == "section")
                assert isinstance(section, ast.Constant), f"{path.name}:{node.lineno}: name the section literally"
                asked.add(section.value)
    assert asked == set(EXECUTORS) == set(confirmations._SECTION_NOUN) == set(engine._ENGAGEMENT_OP_NAMES)
    assert set(CASES) == asked, "add the section to CASES: both answers, every door"


@pytest.mark.asyncio
async def test_a_question_the_model_asks_about_a_degree_passes_the_guards_before_it_can_write():
    """RULING MD-6: what the answer can execute is checked when the question is parked."""
    from unittest.mock import AsyncMock, patch

    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile import engine
    from applire.services.profile.reconcile.ops import RequestConfirmation

    ask = RequestConfirmation(question="?", options=["a", "b"], context={
        "section": "education", "incoming": {k: v for k, v in CASES["education"][1].items() if k != "op"}})
    with patch.object(engine, "enforce_stance", AsyncMock(return_value=[])) as stance:
        guarded, _ = await engine._guard_engagement_ask(
            ask, profile=MasterProfileData.model_validate(_profile()), new_info="", source="interview",
            provider=Provider(), denials=[])
    assert [o.op for o in stance.call_args.args[0]] == ["upsert_education"]
    assert "incoming" not in guarded.context, "what the guards refuse cannot be written by the answer"


# ── undo ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["distinct", "merge"])
@pytest.mark.parametrize("section", ["education", "certifications", "publications"])
async def test_undo_takes_back_the_import_with_its_answer_and_the_next_import_asks_again(db, section, key):
    ask, provider = await _raise_ask(db, section)
    await _answer(db, "session", ask, _option(ask, key), provider)
    assert (await _mcp("undo_last_merge", {}, db, provider))["restored"] is True
    pj = await _vault(db)
    field, _value = CASES[section][2]
    assert [e["id"] for e in pj[section]] == [e["id"] for e in CASES[section][0]]
    assert not any(e.get(field) for e in pj[section]) and _open(pj) == []
    await _import(db, provider, None)
    assert [c["context"]["section"] for c in _open(await _vault(db))] == [section]


@pytest.mark.asyncio
@pytest.mark.parametrize("key,names", [("distinct", ["Docker", "Docker Compose"]), ("keep", ["Docker"])])
async def test_a_skill_question_answered_on_the_profile_page_writes_too(db, key, names):
    from applire.services.profile.reconcile.ops import UpsertSkill

    provider = Provider([UpsertSkill(name="Docker Compose", category="technical").model_dump()])
    await _seed(db, _profile(skills=[{"id": "s1", "name": "Docker", "category": "technical"}]))
    await _import(db, provider, None)
    (ask,) = _open(await _vault(db))
    out = await _answer(db, "resolve", ask, key, provider)
    pj = await _vault(db)
    assert out.status_code == 200 and [s["name"] for s in pj["skills"]] == names and _open(pj) == []

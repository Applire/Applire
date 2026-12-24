# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""TF-6 (founder ruling, ADR-099 cl. 11 am. 2026-12-23) — a typed dispute reply
that carries more facts than the disputed field.

* ``interpret_reply`` keeps only items written in the reply, never the
  corrected value, each once, at most 5 of at most 400 characters;
* the profile review offers them (server-held) only after a RESOLVED dispute;
* the confirm door reads the facts from that offer only: yes runs the
  interview door with the facts as the person's statement, no writes nothing;
  no offer is a 409, a foreign session a 404;
* the agent door (``answer_other_facts``) calls the same service.

Synthetic data only; every model call is a double.
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_hz5_a1_profile_review_outcomes import (  # noqa: E402
    A_EXISTING,
    _conflict,
    _review,
    _seed,
    _vault,
    db,  # noqa: F401 — the fixture, by name
)
from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse
from tests.support.profile_factory import HARNESS_USER_ID  # noqa: E402

from applire.services.profile import decisions  # noqa: E402

FACT_1 = "Parallel war ich von 2021-03 bis 2022-02 Tutor an der Fernhochschule Nord."
FACT_2 = "Die IHK-Prüfung habe ich am 2022-05-12 bestanden."
REPLY = f"Weder noch, es war 2023-07. {FACT_1} {FACT_2} Der andere Lebenslauf war alt."


class Model:
    """Answers the dispute-reply call with ``reply`` and the reconcile call
    with ``reconcile``; records which system prompt each call used."""

    def __init__(self, reply=None, reconcile=None):
        self.reply = reply or {}
        self.reconcile = reconcile
        self.systems: list[str] = []

    async def aparse_json(self, prompt, *, system=None, **kw):
        from applire.prompts.profile_decisions import REPLY_SYSTEM
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        self.systems.append(system or "")
        if system == REPLY_SYSTEM:
            return dict(self.reply)
        if system == RECONCILE_SYSTEM_PROMPT and self.reconcile is not None:
            return {"ops": [], "ambiguities": [], "denials": [], **self.reconcile}
        return {}

    async def acomplete(self, *a, **k):
        raise AssertionError("acomplete must not be called")


def _corrected(**extra):
    return {"outcome": None, "corrected_value": "2023-07", "follow_up": None, **extra}


# ── interpret_reply: the code check on other_facts ────────────────────────────


async def _read(model_reply, reply=REPLY):
    return await decisions.interpret_reply(
        Model(model_reply), reply=reply, entry_label="Head of Data @ Lumen Logistik",
        field="end_date", existing="2023-06", incoming="2023-09",
        outcomes=["keep_current", "take_new", "keep_both"], lang="de",
    )


@pytest.mark.asyncio
async def test_other_facts_written_in_the_reply_are_kept_beside_the_corrected_value():
    r = await _read(_corrected(other_facts=[FACT_1, "  " + FACT_2.upper() + " "]))
    assert r.corrected_value == "2023-07"
    # whitespace/case normalised match; the item is kept as the model copied it
    assert r.other_facts == (FACT_1, FACT_2.upper())


@pytest.mark.asyncio
async def test_a_reworded_or_translated_fact_is_dropped():
    r = await _read(_corrected(other_facts=[
        "Tutor at Fernhochschule Nord from 2021-03 to 2022-02.",  # translated
        "Parallel war ich Tutor an der Fernhochschule Nord.",      # shortened
        FACT_2,
    ]))
    assert r.other_facts == (FACT_2,)


@pytest.mark.asyncio
async def test_the_corrected_value_itself_is_never_an_other_fact():
    r = await _read(_corrected(other_facts=["2023-07", " es war 2023-07"[1:].replace("es war ", ""), FACT_1]))
    assert r.other_facts == (FACT_1,)


@pytest.mark.asyncio
async def test_duplicates_non_strings_and_overlong_items_are_dropped_and_five_is_the_cap():
    words = [f"Satz {i} über eine Station." for i in range(7)]
    long_item = "x" * 401
    reply = "Behalte den ersten Wert. " + " ".join(words) + " " + long_item
    r = await _read(
        {"outcome": "keep_current", "other_facts": [words[0], words[0].lower(), 7, None, long_item, *words[1:]]},
        reply=reply,
    )
    assert r.outcome == "keep_current"
    assert r.other_facts == tuple(words[:5])


@pytest.mark.asyncio
async def test_no_list_means_no_facts_and_the_follow_up_still_carries_them():
    assert (await _read(_corrected(other_facts="kein Array"))).other_facts == ()
    r = await _read({"follow_up": "Welcher Wert stimmt?", "other_facts": [FACT_1]})
    assert r.follow_up == "Welcher Wert stimmt?" and r.other_facts == (FACT_1,)


def test_the_reply_prompt_asks_for_other_facts_in_the_measured_wording():
    from applire.prompts.profile_decisions import REPLY_SYSTEM

    assert '"other_facts": [<string>, ...]}' in REPLY_SYSTEM
    assert "Copy each one EXACTLY as the reply writes it" in REPLY_SYSTEM
    assert '"corrected_value" is not an other fact. [] when there are none.' in REPLY_SYSTEM


# ── the offer: only after a resolved dispute, held on the session ─────────────


async def _state(db, session_id):  # noqa: F811
    from applire.models.session import InterviewSession

    record = await db.get(InterviewSession, session_id)
    await db.refresh(record)
    return dict(record.state)


@pytest.mark.asyncio
async def test_a_resolved_dispute_offers_the_facts_and_holds_them_on_the_session(db):  # noqa: F811
    from applire.services.session import send_message

    rec = await _seed(db, _conflict("c1", "end_date", "2023-06", "2023-09"))
    created = await _review(db, Model())
    resp = await send_message(
        created.session_id, REPLY, db, Model(_corrected(other_facts=[FACT_1, FACT_2])),
    )
    assert (resp.interpreted.outcome, resp.interpreted.corrected_value) == ("manual", "2023-07")
    assert resp.interpreted.other_facts == [FACT_1, FACT_2]
    assert (await _state(db, created.session_id))["pending_other_facts"] == {
        "conflict_id": "c1", "facts": [FACT_1, FACT_2], "spoken": f"{FACT_1}\n{FACT_2}",
    }
    # nothing of the facts is written before the person says yes
    p = await _vault(db, rec)
    assert p.work_experience[0].end_date == "2023-07"
    assert [e.role for e in p.work_experience] == ["Head of Data"]


@pytest.mark.asyncio
async def test_the_follow_up_path_offers_nothing(db):  # noqa: F811
    from applire.services.session import send_message

    await _seed(db, _conflict("c1", "end_date", "2023-06", "2023-09"))
    created = await _review(db, Model())
    resp = await send_message(
        created.session_id, REPLY, db,
        Model({"follow_up": "Welcher Wert stimmt?", "other_facts": [FACT_1]}),
    )
    assert resp.interpreted.follow_up and resp.interpreted.other_facts == []
    assert "pending_other_facts" not in await _state(db, created.session_id)


@pytest.mark.asyncio
async def test_an_already_answered_dispute_offers_nothing(db):  # noqa: F811
    from applire.services.profile import resolve_conflict
    from applire.services.session import send_message

    await _seed(db, _conflict("c1", "end_date", "2023-06", "2023-09"))
    created = await _review(db, Model())
    await resolve_conflict("c1", "existing", None, db)  # answered elsewhere
    resp = await send_message(
        created.session_id, REPLY, db, Model(_corrected(other_facts=[FACT_1])),
    )
    assert resp.interpreted.already_answered is True
    assert resp.interpreted.other_facts == []
    assert "pending_other_facts" not in await _state(db, created.session_id)


@pytest.mark.asyncio
async def test_a_later_resolved_dispute_replaces_the_older_offer(db):  # noqa: F811
    from applire.services.session import send_message

    await _seed(
        db,
        _conflict("c1", "end_date", "2023-06", "2023-09"),
        _conflict("c2", "achievements", A_EXISTING, "Merged 12 reporting tools."),
    )
    created = await _review(db, Model())
    await send_message(created.session_id, REPLY, db, Model(_corrected(other_facts=[FACT_1])))
    assert (await _state(db, created.session_id))["pending_other_facts"]["conflict_id"] == "c1"
    # the next dispute answered with a button: the older offer is gone
    resp = await send_message(created.session_id, "", db, Model(), outcome="keep_current")
    assert resp.interpreted.other_facts == []
    assert "pending_other_facts" not in await _state(db, created.session_id)


# ── the confirm door (service) ────────────────────────────────────────────────


async def _offered(db):  # noqa: F811
    from applire.services.session import send_message

    rec = await _seed(db, _conflict("c1", "end_date", "2023-06", "2023-09"))
    created = await _review(db, Model())
    await send_message(created.session_id, REPLY, db, Model(_corrected(other_facts=[FACT_1, FACT_2])))
    return rec, created.session_id


def _fake_turn(**kw):
    from applire.schemas.profile import FieldChange
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

    seen: dict = {}

    async def fake(db, **kwargs):
        seen.update(kwargs)
        return InterviewTurnResult(
            profile_dict={},
            changes=[FieldChange(section="work_experience", field="role", action="added",
                                 new_value="Tutor")],
            addressed=True,
            written_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
            **kw,
        )

    return fake, seen


@pytest.mark.asyncio
async def test_accept_runs_the_interview_door_with_the_joined_facts_and_clears_the_offer(db):  # noqa: F811
    from applire.services import session as session_svc

    _rec, sid = await _offered(db)
    fake, seen = _fake_turn()
    with patch.object(session_svc, "reconcile_interview_turn", fake):
        out = await session_svc.answer_other_facts(sid, True, db, Model())
    assert seen["answer"] == f"{FACT_1} {FACT_2}"
    assert seen["spoken"] == f"{FACT_1}\n{FACT_2}"
    # the person's own words only: no CV values from the dispute's question
    assert (seen["gap"], seen["question"]) == ("", "")
    assert seen["session_id"] == str(sid)
    assert (out.accepted, out.changes_applied, out.written) == (True, True, ["Tutor"])
    assert out.profile_updated_at is not None
    assert "pending_other_facts" not in await _state(db, sid)
    # idempotent: the offer is spent
    with pytest.raises(session_svc.NoPendingFacts):
        await session_svc.answer_other_facts(sid, True, db, Model())


@pytest.mark.asyncio
async def test_accept_through_the_real_interview_door_writes_the_statement(db):  # noqa: F811
    from applire.services.session import answer_other_facts

    rec, sid = await _offered(db)
    model = Model(reconcile={"ops": [{"op": "add_bullets", "target": "w1", "achievements": [FACT_2]}]})
    out = await answer_other_facts(sid, True, db, model)
    assert out.accepted is True
    assert FACT_2 in out.written
    p = await _vault(db, rec)
    assert FACT_2 in p.work_experience[0].achievements
    trail = p.metadata.enrichment_history[-1]
    assert trail.source == "interview"


@pytest.mark.asyncio
async def test_accept_writes_a_role_whose_ich_stands_in_the_first_half_of_the_sentence(db):  # noqa: F811
    """Through every layer: the offer keeps the sentence, the title check reads it."""
    from applire.services.session import answer_other_facts, send_message

    fact = "von 2019 bis 2024 Geschäftsführerin bei Siemens"
    rec = await _seed(db, _conflict("c1", "end_date", "2023-06", "2023-09"))
    created = await _review(db, Model())
    reply = f"Weder noch, es war 2023-07. Ich habe 2016 promoviert (Dr. rer. pol.) und war {fact}."
    await send_message(created.session_id, reply, db, Model(_corrected(other_facts=[fact])))
    model = Model(reconcile={"ops": [{
        "op": "upsert_work", "ref": "n1", "target": None, "company": "Siemens",
        "role": "Geschäftsführerin", "start_date": "2019", "end_date": "2024",
    }]})
    out = await answer_other_facts(created.session_id, True, db, model)
    entry = next(w for w in (await _vault(db, rec)).work_experience if w.company == "Siemens")
    assert entry.role == "Geschäftsführerin"
    assert out.open_questions == 0


@pytest.mark.asyncio
async def test_decline_writes_nothing_and_clears_the_offer(db):  # noqa: F811
    from applire.services import session as session_svc

    rec, sid = await _offered(db)
    before = (await _vault(db, rec)).model_dump()
    fake = AsyncMock()
    with patch.object(session_svc, "reconcile_interview_turn", fake):
        out = await session_svc.answer_other_facts(sid, False, db, Model())
    assert out.accepted is False and out.written == []
    fake.assert_not_called()
    assert (await _vault(db, rec)).model_dump() == before
    assert "pending_other_facts" not in await _state(db, sid)


@pytest.mark.asyncio
async def test_a_failed_reconcile_keeps_the_offer_for_a_resend(db):  # noqa: F811
    from applire.exceptions import ReconcileFailedError
    from applire.services import session as session_svc

    _rec, sid = await _offered(db)
    with patch.object(session_svc, "reconcile_interview_turn",
                      AsyncMock(side_effect=ReconcileFailedError("down"))):
        with pytest.raises(ReconcileFailedError):
            await session_svc.answer_other_facts(sid, True, db, Model())
    assert (await _state(db, sid))["pending_other_facts"]["facts"] == [FACT_1, FACT_2]


@pytest.mark.asyncio
async def test_no_offer_is_refused_and_a_foreign_session_is_missing(db):  # noqa: F811
    from applire.services.session import NoPendingFacts, answer_other_facts

    await _seed(db, _conflict("c1", "end_date", "2023-06", "2023-09"))
    created = await _review(db, Model())
    with pytest.raises(NoPendingFacts):
        await answer_other_facts(created.session_id, True, db, Model())
    with pytest.raises(LookupError) as err:
        await answer_other_facts(created.session_id, True, db, Model(), user_id=uuid.uuid4())
    assert not isinstance(err.value, NoPendingFacts)


# ── the REST door ─────────────────────────────────────────────────────────────


def _app(db, provider, user_id=HARNESS_USER_ID):  # noqa: F811
    from fastapi import FastAPI

    from applire.auth import get_auth_provider
    from applire.db.session import get_db
    from applire.routers import session as session_router

    app = FastAPI()
    app.include_router(session_router.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[session_router._get_provider] = lambda: provider
    auth = MagicMock()
    auth.get_current_user = AsyncMock(return_value=MagicMock(id=user_id))
    app.dependency_overrides[get_auth_provider] = lambda: auth
    return app


@pytest.mark.asyncio
async def test_the_http_route_answers_accept_decline_409_and_404(db):  # noqa: F811
    from httpx import ASGITransport, AsyncClient

    from applire.services import session as session_svc

    _rec, sid = await _offered(db)
    fake, seen = _fake_turn()
    url = f"/api/session/{sid}/other-facts"
    async with AsyncClient(transport=ASGITransport(app=_app(db, Model())), base_url="http://test") as ac:
        # a foreign user: exactly like a missing session
        async with AsyncClient(
            transport=ASGITransport(app=_app(db, Model(), user_id=uuid.uuid4())), base_url="http://test",
        ) as other:
            r = await other.post(url, json={"accept": True})
            assert r.status_code == 404, r.text
        # the body carries no text: an extra field cannot smuggle facts in
        with patch.object(session_svc, "reconcile_interview_turn", fake):
            r = await ac.post(url, json={"accept": True, "facts": ["Erfunden."]})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["accepted"] is True and body["written"] == ["Tutor"]
        assert body["profile_updated_at"]
        assert seen["answer"] == f"{FACT_1} {FACT_2}"
        r = await ac.post(url, json={"accept": True})
        assert r.status_code == 409
        assert r.json()["detail"] == {"error_code": "no_pending_facts"}


@pytest.mark.asyncio
async def test_the_http_route_decline_drops_the_offer(db):  # noqa: F811
    from httpx import ASGITransport, AsyncClient

    _rec, sid = await _offered(db)
    async with AsyncClient(transport=ASGITransport(app=_app(db, Model())), base_url="http://test") as ac:
        r = await ac.post(f"/api/session/{sid}/other-facts", json={"accept": False})
        assert r.status_code == 200, r.text
        assert r.json()["accepted"] is False
        r = await ac.post(f"/api/session/{sid}/other-facts", json={"accept": False})
        assert r.status_code == 409


# ── the agent door (ADR-054 parity) ───────────────────────────────────────────


async def _tool(db, name, args, provider):  # noqa: F811
    from applire.mcp.server import mcp

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    with (
        patch("applire.mcp.server.get_db", return_value=cm),
        patch("applire.mcp.server.get_provider", return_value=provider),
    ):
        out = await mcp.call_tool(name, args)
    blocks = out[0] if isinstance(out, tuple) else out
    return blocks[0].text


@pytest.mark.asyncio
async def test_the_agent_sees_the_facts_on_send_message_and_answers_them_through_the_same_service(db):  # noqa: F811
    from mcp.server.fastmcp.exceptions import ToolError

    from applire.services import session as session_svc

    await _seed(db, _conflict("c1", "end_date", "2023-06", "2023-09"))
    created = await _review(db, Model())
    sent = json.loads(await _tool(
        db, "send_message", {"session_id": str(created.session_id), "message": REPLY},
        Model(_corrected(other_facts=[FACT_1, FACT_2])),
    ))
    assert sent["interpreted"]["other_facts"] == [FACT_1, FACT_2]

    fake, seen = _fake_turn()
    with patch.object(session_svc, "reconcile_interview_turn", fake):
        out = json.loads(await _tool(
            db, "answer_other_facts", {"session_id": str(created.session_id), "accept": True}, Model(),
        ))
    assert out["accepted"] is True and out["written"] == ["Tutor"]
    assert seen["answer"] == f"{FACT_1} {FACT_2}"
    with pytest.raises(ToolError, match="no_pending_facts"):
        await _tool(db, "answer_other_facts",
                    {"session_id": str(created.session_id), "accept": False}, Model())


def test_the_receipt_names_texts_bullets_and_new_entries():
    from applire.services.session import _written_items

    assert _written_items("Tutor") == ["Tutor"]
    assert _written_items([FACT_2, " ", FACT_1]) == [FACT_2, FACT_1]
    assert _written_items({"id": "w9", "role": "Tutor", "company": "Fernhochschule Nord",
                           "start_date": "2021-03"}) == ["Tutor, Fernhochschule Nord"]
    assert _written_items([{"degree": "IHK-Prüfung"}]) == ["IHK-Prüfung"]
    assert _written_items(None) == [] and _written_items(3) == []

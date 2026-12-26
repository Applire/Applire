# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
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
"""RULING F-3 (2026-12-26): a clicked no closes exactly what its receipt lists;
what a typed no closes beyond its own name is in the same receipt. Through the
real REST route, with a judge that rules out one requirement too many."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

from test_890_closed_answers import (  # noqa: E402, F401 — db is a fixture
    _Q_API,
    _Q_ONE,
    _facts,
    _start_fp,
    db,
)
from test_tf6_other_facts import _app  # noqa: E402


def _judge():
    """Rules Terraform out by the recorded no on Kubernetes, in every call."""
    p = MagicMock()
    p.aparse_json = AsyncMock(return_value={"classifications": [
        {"requirement": "Terraform", "status": "gap", "denied_by": "Kubernetes", "reason": "judged",
         "surface_forms": ["Terraform"]},
    ]})
    p.acomplete = AsyncMock(return_value="unused")
    return p


async def _typed_no(db_, *, profile_record, gap, question, answer, session_id, **_kw):
    """A reconciled answer whose only content is a no on Kubernetes."""
    from applire.services.profile.commit import CommitProvenance, TurnGrounding, commit_ops
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

    c = await commit_ops(
        db_, [], CommitProvenance(source="interview", intake="interview", session_id=session_id, actor="candidate"),
        record=profile_record, snapshot=None,
        grounding=TurnGrounding(text=answer, question=question, gap=gap, denials=["Kubernetes"]),
    )
    return InterviewTurnResult(
        profile_dict=c.record.profile_json, changes=c.enrichment_record.changes, addressed=False,
        pending_confirmations=[], denial_recorded=True, denied_concepts=["Kubernetes"],
        written_at=c.record.updated_at,
    )


async def _post(db, provider, created, writer, path, body):  # noqa: F811
    with (
        patch("applire.services.session.reconcile_interview_turn", new=_typed_no),
        patch("applire.services.session.question_generator_with_profile", new=writer),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        async with AsyncClient(transport=ASGITransport(app=_app(db, provider)), base_url="http://test") as ac:
            url = f"/api/session/{created.session_id}{path}"
            r = await (ac.post(url, json=body) if body is not None else ac.get(url))
    assert r.status_code == 200, r.text
    return r.json()


def _status(ledger):
    return {r["concept"]: r["status"] for r in ledger}


@pytest.mark.asyncio
async def test_a_click_closes_what_it_names_and_asks_no_model(db):  # noqa: F811
    _job, profile, row, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    judge = _judge()
    out = await _post(db, judge, created, writer, "/message", {"closed_answer": "does_not_apply"})
    assert out["closed_answer_recorded"]["concepts"] == ["Kubernetes"]
    judge.aparse_json.assert_not_awaited()
    pj, ledger, clusters = await _facts(db, profile, row)
    assert _status(ledger) == {"Python": "direct", "Kubernetes": "denied", "Terraform": "gap", "FastAPI": "gap"}
    assert pj["metadata"]["denied_concepts"][0]["named_only"] is True


@pytest.mark.asyncio
async def test_what_a_typed_no_closes_is_listed_and_taken_back_together(db):  # noqa: F811
    _job, profile, row, created, writer = await _start_fp(db, _Q_ONE, _Q_API)
    before = _status((await _facts(db, profile, row))[1])
    out = await _post(db, _judge(), created, writer, "/message", {"message": "No, never used Kubernetes."})
    assert _status((await _facts(db, profile, row))[1])["Terraform"] == "denied"
    assert out["closed_no_open"] == ["Kubernetes"]
    assert out["closed_no_requirements"] == {"Kubernetes": ["Kubernetes", "Terraform"]}
    state = await _post(db, _judge(), created, writer, "", None)
    assert state["closed_no_requirements"] == out["closed_no_requirements"]
    back = await _post(db, _judge(), created, writer, "/take-back-no", {"concept": "Kubernetes"})
    assert back["remaining"] == [] and back["asked_again"] is True
    pj, ledger, clusters = await _facts(db, profile, row)
    assert _status(ledger) == before and pj["metadata"]["denied_concepts"] == []
    infra = next(c for c in clusters if "Kubernetes" in c["gaps"])
    assert infra["gaps"] == ["Kubernetes", "Terraform"]
    assert infra["outcome"]["asked"] == 1, "the person did answer: the question stays charged"
    state = await _post(db, _judge(), created, writer, "", None)
    assert state["closed_no_open"] == []
    # The answer still counts as one.
    done = await _post(db, _judge(), created, writer, "/message", {"message": "done"})
    assert done["complete"] is True and done["questions_asked"] == 1


def _floor(named_only, concept="Terraform", forms=None):
    from applire.services.keyword_ledger import _enforce_denial_stance

    row = {"concept": concept, "surface_forms": forms or [concept], "status": "gap", "claimable": False,
           "evidence": "", "denied_by": "Kubernetes"}
    denial = {"concept": "Kubernetes", "denial_level": "direct", "named_only": named_only}
    return _enforce_denial_stance([row], [denial])[0]


def test_a_later_grading_cannot_bind_more_to_a_clicked_no():
    """The end of the interview grades the whole posting anew and the classifier
    sees the recorded no; the floor writes only what a clicked one names."""
    assert _floor(False)["status"] == "denied"
    row = _floor(True)
    assert row["status"] == "gap" and "denied_by" not in row
    assert _floor(True, "Kubernetes experience", ["Kubernetes experience", "Kubernetes"])["status"] == "denied"


def test_the_same_no_in_words_says_more_than_the_click():
    from applire.schemas.profile import ProfileMetadata
    from applire.services.profile.reconcile.stance import record_denials

    meta = ProfileMetadata()
    record_denials(meta, ["Kubernetes"], statement="Does not apply: Kubernetes", source="interview", named_only=True)
    record_denials(meta, ["Kubernetes"], statement="Does not apply: Kubernetes", source="interview", named_only=True)
    assert meta.denied_concepts[0].named_only is True
    record_denials(meta, ["Kubernetes"], statement="No containers at all.", source="interview")
    assert meta.denied_concepts[0].named_only is False
    record_denials(meta, ["Kubernetes"], statement="Does not apply: Kubernetes", source="interview", named_only=True)
    assert meta.denied_concepts[0].named_only is False

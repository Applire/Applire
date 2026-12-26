# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seam test: the turn's judge (the new-evidence call since 2026-12-26, ruling R2-5) runs
INSIDE ``send_message`` before the per-gap record, so ``cluster_coverage.open_concepts``
follows the answer, also when it uses other words than the posting.

Drives the real ``send_message`` with the ``test_gap_followups_session``
harness (faithful vault-writing reconcile double); only the provider is scripted.
Synthetic data only.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select

_here = Path(__file__).parent
if str(_here) not in sys.path:
    sys.path.insert(0, str(_here))

from test_gap_followups_session import (  # noqa: F401 — `db` is a fixture
    _INFRA,
    _cluster,
    _gap_click,
    _row,
    _seed,
    _writer,
    db,
)

_BULLET = "Betrieb von Kubernetes-Clustern für zwölf Dienste mit Terraform als Infrastrukturcode."


def _answer_record(session_id):
    return {"id": f"rec-{session_id}", "source": "interview", "source_session_id": session_id,
            "timestamp": "2026-11-04T10:00:00Z",
            "changes": [{"section": "work_experience", "field": "responsibilities",
                         "action": "added", "new_value": [_BULLET]}]}


def _bullet_bridge(*, write=True, receipt=None):
    """Writes ONE responsibility bullet (the answer, as the reconciler would)."""
    from applire.models.profile import authorized_profile_write
    from applire.schemas.profile import FieldChange
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

    async def _run(db, *, profile_record, session_id=None, **_kwargs):
        pj = copy.deepcopy(profile_record.profile_json)
        changes = []
        if write:
            pj["work_experience"][0].setdefault("responsibilities", []).append(_BULLET)
            pj.setdefault("metadata", {}).setdefault("enrichment_history", []).append(
                _answer_record(session_id))
            changes.append(FieldChange(section="work_experience", field="responsibilities",
                                       action="added", new_value=_BULLET))
        with authorized_profile_write():
            profile_record.profile_json = pj
        await db.flush()
        return InterviewTurnResult(profile_dict=pj, changes=changes, addressed=bool(changes),
                                   denial_recorded=False, denied_concepts=[], no_write_receipt=receipt)

    return AsyncMock(side_effect=_run)


def _provider(done=()):
    """The new-evidence call says "done" for *done*; every other structured call the turn
    makes gets the harness's neutral answer. ``calls`` records the new-evidence prompts."""
    from tests.support.ledger_859 import new_evidence_reply

    calls: list[str] = []

    async def _parse(prompt, **kwargs):
        reply = new_evidence_reply(prompt, kwargs.get("system"), done=done)
        if reply is not None:
            calls.append(prompt)
        return reply or {"approved": True}

    provider = MagicMock()
    provider.acomplete = AsyncMock(return_value="unused")
    provider.aparse_json = AsyncMock(side_effect=_parse)
    provider.calls = calls
    return provider


async def _answer(db, session_id, text, bridge, writer, provider):
    from applire.services.session import send_message

    with (
        patch("applire.services.session.reconcile_interview_turn", new=bridge),
        patch("applire.services.session.question_generator_with_profile", new=writer),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        return await send_message(session_id, text, db, provider)


@pytest.mark.asyncio
async def test_seam_send_message_open_concepts_follow_the_judged_answer(db):
    from applire.models.gap import GapAnalysis

    job, _profile, row = await _seed(db, clusters=[
        _cluster(_INFRA, "Cloud infrastructure", ["Kubernetes", "Terraform"]),
    ], ledger=[_row("Kubernetes"), _row("Terraform")])
    writer = _writer("Tell me about your infrastructure work?", "Anything else?")
    created = await _gap_click(db, job, _INFRA, writer)
    # the answer is German; the requirement names are English — no literal hit
    provider = _provider(("Kubernetes", "Terraform"))
    resp = await _answer(db, created.session_id, "Ich betreibe zwölf Dienste auf Clustern.",
                         _bullet_bridge(), writer, provider)

    assert len(provider.calls) == 1
    assert resp.cluster_coverage.open_concepts == []
    await db.refresh(row)
    ledger = {r["concept"]: r for r in row.keyword_ledger}
    assert ledger["Kubernetes"]["status"] == "direct"
    assert ledger["Kubernetes"]["backing"]["unit_path"] == "work_experience[0].responsibilities[0]"


@pytest.mark.asyncio
async def test_seam_a_turn_that_wrote_nothing_makes_no_call(db):
    job, _profile, _row_ = await _seed(db, clusters=[
        _cluster(_INFRA, "Cloud infrastructure", ["Kubernetes", "Terraform"]),
    ], ledger=[_row("Kubernetes"), _row("Terraform")])
    writer = _writer("Tell me about your infrastructure work?", "Anything else?")
    created = await _gap_click(db, job, _INFRA, writer)
    provider = _provider(("Kubernetes",))
    resp = await _answer(db, created.session_id, "Weiß ich nicht.",
                         _bullet_bridge(write=False), writer, provider)

    assert provider.calls == []
    assert "Kubernetes" in (resp.cluster_coverage.open_concepts if resp.cluster_coverage else ["Kubernetes"])


@pytest.mark.asyncio
async def test_seam_an_already_known_answer_is_judged_against_the_vault_an_earlier_turn_wrote(db):
    """The 11-04 E2E shape: the bullet is already in the vault (written by an
    earlier turn on another cluster); this turn writes nothing and the
    reconciler says so (`no_write_already_known`)."""
    from applire.models.profile import MasterProfile, authorized_profile_write

    job, profile, row = await _seed(db, clusters=[
        _cluster(_INFRA, "Cloud infrastructure", ["Kubernetes", "Terraform"]),
    ], ledger=[_row("Kubernetes"), _row("Terraform")])
    writer = _writer("Tell me about your infrastructure work?", "Anything else?")
    created = await _gap_click(db, job, _INFRA, writer)
    # an earlier turn of THIS session wrote the bullet (its receipt names the session)
    pj = copy.deepcopy(profile.profile_json)
    pj["work_experience"][0]["responsibilities"] = [_BULLET]
    pj.setdefault("metadata", {}).setdefault("enrichment_history", []).append(
        _answer_record(str(created.session_id)))
    with authorized_profile_write():
        profile.profile_json = pj
    await db.commit()
    provider = _provider(("Kubernetes", "Terraform"))
    resp = await _answer(db, created.session_id, "Das habe ich oben schon beschrieben.",
                         _bullet_bridge(write=False, receipt="no_write_already_known"), writer, provider)

    assert len(provider.calls) == 1
    assert resp.cluster_coverage.open_concepts == []

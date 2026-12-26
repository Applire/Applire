# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Issue 859, the two ledger refreshes (ADR-048 / ADR-062 amended 2026-12-25).

A word found in the profile raises no requirement. Profile text a comparison has not read
is judged once by a small model call; a failed call raises nothing and blocks nothing.
One named test per call site: CV generation, letter generation, interview start."""
from __future__ import annotations

import copy
import re
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from applire.services import ledger_new_evidence as ne
from applire.services.keyword_ledger import (
    reevaluate_gap_ledger_against_vault,
    refresh_ledger_against_vault,
    refresh_persist_and_rescore,
)

from tests.support.profile_factory import set_profile_json
from tests.support.ledger_859 import (  # noqa: F401 - db is a fixture
    _OLD, _Provider, _REAL, _SEEN, _TRAP, _TurnProvider, _WORK, _profile, _row, _seed, _status, _stored, db,
)


async def _refresh(gap, profile, db, provider, job=None, seam="test"):
    return await refresh_persist_and_rescore(gap, profile, db, seam=seam, provider=provider, job=job)


# ── a word raises nothing ────────────────────────────────────────────────────


@pytest.mark.parametrize("bullet,concept", [(_TRAP, "Kubernetes"), (_REAL, "Rust")])
def test_the_read_refresh_never_raises_a_row_on_a_word(bullet, concept):
    out, changed = refresh_ledger_against_vault([_row(concept)], _profile(bullet), seam="test")
    assert _status(out) == {concept: "gap"} and out[0]["claimable"] is False and changed is False


@pytest.mark.asyncio
async def test_a_refresh_without_a_provider_never_raises_a_row(db):
    now = _profile(_REAL)
    _job, _p, gap = await _seed(db, [_row("Rust")], now=now)
    assert _status(await refresh_persist_and_rescore(gap, now, db, seam="cv ledger read")) == {"Rust": "gap"}


def test_a_reopened_row_is_met_by_a_listed_item_of_the_same_name_only():
    rows = [_row("Kubernetes"), _row("Payment settlement"), _row("SAP")]
    out, _ = reevaluate_gap_ledger_against_vault(rows, _profile(_TRAP, skills=("payment settlement", "SAP (data source)")))
    assert _status(out) == {"Kubernetes": "gap", "Payment settlement": "direct", "SAP": "gap"}


# ── the judged raise ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_new_text_is_judged_raised_stored_and_scored_on_the_one_row(db):
    now = _profile(_REAL, _TRAP)
    job, _p, gap = await _seed(db, [_row("Rust"), _row("Kubernetes")], now=now)
    prov = _Provider({"Rust": ("done", "Rust"), "Kubernetes": ("mention", "Kubernetes")})
    out = await _refresh(gap, now, db, prov, job)
    assert _status(out) == {"Rust": "direct", "Kubernetes": "gap"}
    entries, reqs = prov.calls[0]
    assert [e["text"] for e in entries] == [_REAL, _TRAP]            # only what the comparison had not read
    assert entries[0]["position"] == "Software Engineer, Example GmbH (2020-01 to today)"
    assert reqs == ["Rust", "Kubernetes"]
    row = await _stored(db, gap)
    assert _status(row.keyword_ledger) == {"Rust": "direct", "Kubernetes": "gap"}
    assert row.match_score == 0.5 and row.category_a == ["Rust"]
    rust = row.keyword_ledger[0]
    assert rust["evidence"] == _REAL and rust["backing"]["unit_path"] == "work_experience[0].responsibilities[1]"
    assert set(row.evidence_seen) == set(ne.evidence_fingerprints(now))


@pytest.mark.asyncio
async def test_done_less_is_partial_and_the_other_kinds_raise_nothing(db):
    now = _profile(_REAL)
    names = ["A one", "B two", "C three", "D four"]
    job, _p, gap = await _seed(db, [_row(n) for n in names], now=now)
    kinds = dict(zip(names, ("less", "other", "mention", "none")))
    out = await _refresh(gap, now, db, _Provider({n: (k, _REAL) for n, k in kinds.items()}), job)
    assert list(_status(out).values()) == ["partial", "gap", "gap", "gap"]


@pytest.mark.asyncio
async def test_one_text_is_judged_once(db):
    now = _profile(_REAL)
    job, _p, gap = await _seed(db, [_row("Kubernetes")], now=now)
    prov = _Provider()
    await _refresh(gap, now, db, prov, job)
    await _refresh(await _stored(db, gap), now, db, prov, job)
    assert len(prov.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("row,now", [
    (_row("Rust"), _profile()), (_row("Python", "direct", evidence=_OLD), _profile(_REAL)),
])
async def test_an_unchanged_profile_or_no_open_row_costs_no_call(db, row, now):
    prov = _Provider()
    job, _p, gap = await _seed(db, [row], now=now)
    await _refresh(gap, now, db, prov, job)
    assert prov.calls == []


@pytest.mark.asyncio
async def test_contact_data_is_no_new_evidence(db):
    now = _profile()
    now["personal_info"]["location"] = "Hamburg"
    job, _p, gap = await _seed(db, [_row("Rust")], now=now)
    prov = _Provider()
    await _refresh(gap, now, db, prov, job)
    assert prov.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("prov", [
    _Provider(raises=RuntimeError("refused")), _Provider(raises=TimeoutError()), _Provider(reply={"x": 1}),
    _Provider(reply=None, raises=ValueError("no json")), _Provider(reply=[]),
])
async def test_a_failed_call_raises_nothing_blocks_nothing_and_is_tried_again(db, prov):
    now = _profile(_REAL)
    job, _p, gap = await _seed(db, [_row("Rust")], now=now)
    assert _status(await _refresh(gap, now, db, prov, job)) == {"Rust": "gap"}
    again = _Provider({"Rust": ("done", "Rust")})
    assert _status(await _refresh(await _stored(db, gap), now, db, again, job)) == {"Rust": "direct"}


@pytest.mark.asyncio
async def test_the_judge_itself_never_raises():
    """The first of two guards; ``refresh_persist_and_rescore`` holds the second."""
    prov = _Provider(raises=RuntimeError("refused"))
    assert await ne.judge_new_evidence([_row("Rust")], [], _profile(_REAL), prov, seam="t") is None
    assert len(prov.calls) == 1


@pytest.mark.asyncio
async def test_a_requirement_the_reply_left_out_is_asked_again(db):
    now = _profile(_REAL)
    job, _p, gap = await _seed(db, [_row("Rust"), _row("Go")], now=now)
    prov = _Provider(reply={"verdicts": [{"requirement": "Go", "kind": "none"}]})
    await _refresh(gap, now, db, prov, job)
    await _refresh(await _stored(db, gap), now, db, prov, job)
    assert len(prov.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["N9", "", None, 1])
async def test_a_verdict_without_an_entry_of_the_input_raises_nothing(db, entry):
    now = _profile(_REAL)
    job, _p, gap = await _seed(db, [_row("Rust")], now=now)
    prov = _Provider(reply={"verdicts": [{"requirement": "Rust", "kind": "done", "entry": entry}]})
    assert _status(await _refresh(gap, now, db, prov, job)) == {"Rust": "gap"}


@pytest.mark.asyncio
async def test_denied_scope_and_floored_rows_are_never_sent(db):
    from applire.services.keyword_ledger import DENIAL_FLOOR_EVIDENCE

    now = _profile(_REAL, denied=("Rust",))
    ledger = [_row("Rust"), _row("Team of 20", bar={"kind": "headcount", "value": 20}),
              _row("Cloud", evidence=DENIAL_FLOOR_EVIDENCE), _row("Go")]
    job, _p, gap = await _seed(db, ledger, now=now)
    prov = _Provider({r["concept"]: ("done", _REAL) for r in ledger})
    out = await _refresh(gap, now, db, prov, job)
    assert prov.calls[0][1] == ["Go"]
    assert _status(out)["Rust"] == "gap" and _status(out)["Team of 20"] == "gap"


@pytest.mark.asyncio
async def test_an_entry_naming_a_denied_thing_backs_nothing(db):
    now = _profile(_REAL, denied=("Rust",))
    job, _p, gap = await _seed(db, [_row("Settlement")], now=now)
    out = await _refresh(gap, now, db, _Provider({"Settlement": ("done", _REAL)}), job)
    assert _status(out) == {"Settlement": "gap"}


# ── every door counts as new, the same way ───────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["edit", "import", "interview", "agent"])
async def test_text_written_through_each_door_is_new_evidence(db, door):
    """The real write path of each door; the interview and import doors at the committer
    they all share."""
    from applire.models.profile import MasterProfile
    from applire.ownership import owner_context
    from applire.services.profile import patch_profile_section
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import AddBullets

    job, profile, gap = await _seed(db, [_row("Rust")])
    with owner_context(profile.user_id):
        if door == "edit":  # an EDITED line, not an added one
            work = copy.deepcopy(profile.profile_json["work_experience"])
            work[0]["responsibilities"] = [_REAL]
            await patch_profile_section("work_experience", work, db)
        else:
            source = {"import": "cv_upload", "interview": "interview", "agent": "agent_interview"}[door]
            await commit_ops(db, [AddBullets(target=_WORK, responsibilities=[_REAL])],
                             CommitProvenance(source=source, intake="test", session_id="s-1"),
                             record=profile, grounding=None, snapshot=None)
            await db.commit()
        now = (await db.get(MasterProfile, profile.id)).profile_json
        prov = _Provider({"Rust": ("done", "Rust")})
        out = await _refresh(gap, now, db, prov, job)
    assert [e["text"] for e in prov.calls[0][0]] == [_REAL]
    assert _status(out) == {"Rust": "direct"}


# ── a comparison from before migration 0099 ──────────────────────────────────


@pytest.mark.asyncio
async def test_a_row_from_before_the_migration_is_not_raised_not_sent_and_the_gap_view_offers_a_new_check(db):
    from applire.services.gap import _gap_inputs_fingerprint, analysis_inputs_changed

    read, now = _profile(), _profile(_REAL)
    job, profile, gap = await _seed(db, [_row("Rust")], read=read, now=now, seen=None)
    gap.gap_inputs_fingerprint = _gap_inputs_fingerprint(job, MagicMock(profile_json=read))
    prov = _Provider({"Rust": ("done", "Rust")})
    assert _status(await _refresh(gap, now, db, prov, job)) == {"Rust": "gap"}
    assert prov.calls == [] and (await _stored(db, gap)).evidence_seen is None
    # the person's way: the view says the profile changed and offers the new comparison
    assert analysis_inputs_changed(gap, job, profile) is True


@pytest.mark.asyncio
async def test_an_unchanged_row_from_before_the_migration_learns_what_it_read(db):
    from applire.services.gap import _gap_inputs_fingerprint

    job, _p, gap = await _seed(db, [_row("Rust")], seen=None)
    gap.gap_inputs_fingerprint = _gap_inputs_fingerprint(job, MagicMock(profile_json=_profile()))
    prov = _Provider({"Rust": ("done", "Rust")})
    await _refresh(gap, _profile(), db, prov, job)
    assert prov.calls == []
    out = await _refresh(await _stored(db, gap), _profile(_REAL), db, prov, job)   # an addition made later counts
    assert _status(out) == {"Rust": "direct"}


# ── at the same time ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_second_document_adopts_the_judgement_the_first_one_stored(db):
    now = _profile(_REAL)
    job, _p, gap = await _seed(db, [_row("Rust"), _row("Go")], now=now)

    async def other_document():
        first = await _refresh(gap, now, db, _Provider({"Rust": ("done", "Rust")}), job, seam="cv generation")
        assert _status(first) == {"Rust": "direct", "Go": "gap"}

    late = _Provider({"Go": ("done", "Rust")}, during=other_document)
    out = await _refresh(gap, now, db, late, job, seam="letter generation")
    assert _status(out) == {"Rust": "direct", "Go": "gap"}


@pytest.mark.asyncio
async def test_a_ledger_write_during_the_call_is_kept(db):
    now = _profile(_REAL)
    job, _p, gap = await _seed(db, [_row("Rust"), _row("Go")], now=now)

    async def interview_turn():
        gap.keyword_ledger = [_row("Rust"), _row("Go", "denied", evidence="said no")]
        await db.commit()

    out = await _refresh(gap, now, db, _Provider({"Rust": ("done", "Rust"), "Go": ("done", "Rust")},
                                                 during=interview_turn), job)
    assert _status(out) == {"Rust": "direct", "Go": "denied"}


@pytest.mark.asyncio
async def test_a_comparison_stores_what_it_read_not_what_is_saved_while_it_runs(db):
    """An edit saved during the comparison's model call stays new for the row it writes."""
    from applire.models.flow import FlowSession
    from applire.models.gap import GapAnalysis
    from applire.models.user import User
    from applire.ownership import owner_context
    from applire.providers.llm.mock import MockLLMProvider
    from applire.services.gap import analyze_gaps
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import AddBullets
    from sqlalchemy import select

    job, profile, old = await _seed(db, [_row("Rust")])
    if await db.get(User, profile.user_id) is None:
        db.add(User(id=profile.user_id, email="t-859@example.com", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
    db.add(FlowSession(user_id=profile.user_id, job_id=job.id, current_step="gap_analysis", user_type="new",
                       available_actions={"next": "interview", "skip": "cv_generation"}))
    await db.commit()
    inner = MockLLMProvider()

    class _Prov:
        async def aparse_json(self, prompt, **kw):
            if "three-category gap analysis" in (kw.get("system") or "").lower():
                await commit_ops(db, [AddBullets(target=_WORK, responsibilities=[_REAL])],
                                 CommitProvenance(source="manual_edit", intake="test"),
                                 record=profile, grounding=None, snapshot=None)
                return {"classifications": [{"requirement": "Rust", "status": "gap"}], "strengths": [], "keyword_gaps": []}
            return await inner.aparse_json(prompt, **kw)

        def __getattr__(self, name):
            return getattr(inner, name)

    with owner_context(profile.user_id):
        await analyze_gaps(job.id, db, _Prov())
    row = (await db.execute(select(GapAnalysis).where(GapAnalysis.id != old.id))).scalars().one()
    assert set(row.evidence_seen) == set(ne.evidence_fingerprints(_profile()))
    assert [u.text for u in ne.new_units(row.evidence_seen, _profile(_REAL))] == [_REAL]


# ── one seam test per call site ──────────────────────────────────────────────


class _Stop(BaseException):
    """Ends a generation right after its ledger read."""


async def _seam_ledger(db, run, module):
    """Drive the real entry point; stop at the first step after the ledger refresh."""
    with patch(f"applire.services.{module}.AsyncSessionLocal") as sl, patch(
        "applire.services.posting_terms.stamp_for_generation", side_effect=_Stop
    ):
        sl.return_value.__aenter__.return_value = db
        sl.return_value.__aexit__.return_value = False
        with pytest.raises(_Stop):
            await run()


@pytest.mark.asyncio
async def test_seam_cv_generation_judges_new_text(db):
    from applire.models.cv import GeneratedCV
    from applire.services.cv import _render_cv_background

    now = _profile(_REAL, _TRAP)
    job, profile, gap = await _seed(db, [_row("Rust"), _row("Kubernetes")], now=now)
    cv = GeneratedCV(id=uuid.uuid4(), job_analysis_id=job.id, profile_id=profile.id, tailored_data={},
                     template="classic_german", status="pending", target_pages=2,
                     created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), expires_at=datetime(2028, 1, 1, tzinfo=timezone.utc))
    db.add(cv)
    await db.commit()
    prov = _Provider({"Rust": ("done", "Rust")})
    with patch("applire.services.cv.get_provider", return_value=prov):
        await _seam_ledger(db, lambda: _render_cv_background(cv.id, job.id, profile.id, "classic_german"), "cv")
    assert _status((await _stored(db, gap)).keyword_ledger) == {"Rust": "direct", "Kubernetes": "gap"}


@pytest.mark.asyncio
async def test_seam_letter_generation_judges_new_text(db):
    from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter
    from applire.services.cover_letter import _render_cover_letter_background

    now = _profile(_REAL, _TRAP)
    job, profile, gap = await _seed(db, [_row("Rust"), _row("Kubernetes")], now=now)
    cl = GeneratedCoverLetter(id=uuid.uuid4(), job_analysis_id=job.id, profile_id=profile.id, template="classic_german",
                              letter_data={}, pre_gen_inputs={}, status=CoverLetterStatus.pending.value)
    db.add(cl)
    await db.commit()
    prov = _Provider({"Rust": ("done", "Rust")})
    with patch("applire.services.cover_letter.get_provider", return_value=prov):
        await _seam_ledger(db, lambda: _render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id), "cover_letter")
    assert _status((await _stored(db, gap)).keyword_ledger) == {"Rust": "direct", "Kubernetes": "gap"}


@pytest.mark.asyncio
async def test_seam_interview_start_judges_new_text_and_stores_the_score(db):
    from applire.ownership import owner_context
    from applire.services.session import _create_targeted_session

    now = _profile(_REAL, _TRAP)
    job, profile, gap = await _seed(db, [_row("Rust"), _row("Kubernetes")], now=now)
    prov = _Provider({"Rust": ("done", "Rust")})
    with owner_context(profile.user_id), patch("applire.services.session.gap_detector", side_effect=_Stop):
        with pytest.raises(_Stop):
            await _create_targeted_session(job.id, job, profile, db, prov, user_id=profile.user_id)
    row = await _stored(db, gap)
    assert _status(row.keyword_ledger) == {"Rust": "direct", "Kubernetes": "gap"} and row.match_score == 0.5


@pytest.mark.asyncio
async def test_a_stored_score_that_left_its_ledger_behind_is_rewritten(db):
    """The interview's turn seams write rows without the score; the next read repairs it."""
    job, _p, gap = await _seed(db, [_row("Python", "direct", evidence=_OLD)])
    assert gap.match_score == 0.0
    await refresh_persist_and_rescore(gap, _profile(), db, seam="cv ledger read")
    assert (await _stored(db, gap)).match_score == 1.0


# ── the prompt ───────────────────────────────────────────────────────────────


def test_two_different_verdicts_for_one_requirement_count_as_none():
    from applire.prompts.new_evidence import read_verdicts

    rows = [{"requirement": "Go", "kind": "done", "entry": "N1"}, {"requirement": "go ", "kind": "mention", "entry": "N1"}]
    assert read_verdicts({"verdicts": rows}) == {}
    assert read_verdicts({"verdicts": None}) is None


def test_the_migration_and_the_model_name_the_same_column():
    from pathlib import Path

    from applire.models.gap import GapAnalysis

    src = (Path(__file__).parents[2] / "backend/alembic/versions/0099_gap_evidence_seen.py").read_text()
    assert re.search(r'add_column\(\s*"gap_analyses",\s*sa.Column\("evidence_seen"', src)
    assert GapAnalysis.__table__.c.evidence_seen.nullable


# ── an interview answer still counts, also when the interview is left early ──


#: The answer states the experience without the posting's own word.
_ANSWER = "I rewrote the route planner in a memory-safe systems language with a borrow checker."


async def _answer_in_an_interview(db, prov, *, answer=_ANSWER, rows=None, topics=None, denies=(), seen=_SEEN,
                                  bullet=None, clicked=None):
    """Start an interview (one topic per requirement unless *topics*), answer the first
    question, then leave. Returns ``(job, profile, gap, response)``."""
    from applire.models.session import InterviewSession
    from applire.ownership import owner_context
    from applire.schemas.session import SessionCreateRequest
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult
    from applire.services.profile.reconcile.ops import AddBullets
    from applire.services.session import create_session, send_message

    rows = rows or [_row("Rust"), _row("Kubernetes")]
    topics = topics or {r["concept"]: [r["concept"]] for r in rows}
    job, profile, gap = await _seed(db, rows, seen=seen)
    gap.gap_clusters = [
        {"id": c, "label": c, "category": "C", "gaps": m, "jd_skills": m, "jd_context": "",
         "outcome": {"asked": 0, "covered": [], "declined": [], "session_ids": []}, "coverage": "open"}
        for c, m in topics.items()
    ]
    gap.category_c = [r["concept"] for r in rows if r["status"] == "gap"]
    gap.category_b = [r["concept"] for r in rows if r["status"] == "partial"]
    await db.commit()

    async def question(state, *_a, **_k):
        return {"question": f"Tell me about {state['critical_gaps'][state['current_gap_index']]}.", "choices": []}

    async def bridge(db_, *, profile_record, session_id=None, **_k):
        changes = []
        if bullet != "":
            res = await commit_ops(db_, [AddBullets(target=_WORK, responsibilities=[bullet or answer])],
                                   CommitProvenance(source="interview", intake="interview", session_id=str(sid)),
                                   record=profile_record, grounding=None, snapshot=None)
            changes = res.changes
        if denies:  # the recorder a typed and a clicked no share is upstream of this step
            pj = copy.deepcopy(profile_record.profile_json)
            pj["metadata"]["denied_concepts"] = _profile(denied=denies)["metadata"]["denied_concepts"]
            set_profile_json(profile_record, pj)
        return InterviewTurnResult(profile_dict=profile_record.profile_json, changes=changes, addressed=bool(changes),
                                   denial_recorded=bool(denies), denied_concepts=list(denies))

    with owner_context(profile.user_id), patch(
        "applire.services.session.question_generator_with_profile", new=AsyncMock(side_effect=question)
    ), patch("applire.services.session.reconcile_interview_turn", new=bridge), patch(
        "applire.services.session.analyze_gaps", new=AsyncMock(side_effect=AssertionError("no recompute: left early"))
    ):
        created = await create_session(SessionCreateRequest(job_id=job.id, mode="targeted"), db, prov)
        sid = created.session_id
        response = await (send_message(sid, "", db, prov, closed_answer=clicked) if clicked
                          else send_message(sid, answer, db, prov))
        # ... and the person leaves: the second question is never answered.
        assert (await db.get(InterviewSession, sid)).status == "active"
    return job, profile, gap, response


@pytest.mark.asyncio
async def test_an_interview_answer_raises_its_requirement_and_stores_the_score_even_when_the_interview_is_left(db):
    prov = _TurnProvider({"Rust": ("done", "borrow checker")})
    _job, profile, gap, _r = await _answer_in_an_interview(db, prov)
    row = await _stored(db, gap)
    assert _status(row.keyword_ledger) == {"Rust": "direct", "Kubernetes": "gap"}
    assert row.match_score == 0.5 and row.category_a == ["Rust"]
    assert row.keyword_ledger[0]["backing"]["quote"] == _ANSWER
    assert len(prov.calls) == 1 and prov.other == []
    assert set(row.evidence_seen) == set(ne.evidence_fingerprints(profile.profile_json))


@pytest.mark.asyncio
async def test_an_answer_that_only_names_the_requirement_leaves_it_open_and_may_get_one_follow_up(db):
    answer = "Rust is what the other team uses."
    prov = _TurnProvider({"Rust": ("mention", "Rust")})
    _j, _p, gap, response = await _answer_in_an_interview(db, prov, answer=answer)
    assert _status((await _stored(db, gap)).keyword_ledger) == {"Rust": "gap", "Kubernetes": "gap"}
    assert response.follow_up_concepts == ["Rust"]


@pytest.mark.asyncio
@pytest.mark.parametrize("prov", [_TurnProvider(raises=RuntimeError("refused")), _TurnProvider({"Rust": ("none", None)})])
async def test_a_named_requirement_is_not_asked_again_without_a_judgement_that_it_was_only_named(db, prov):
    prov.calls.clear()
    _j, _p, _g, response = await _answer_in_an_interview(db, prov, answer="Rust is what the other team uses.")
    assert not response.follow_up_concepts and response.current_gap_id == "Kubernetes"


@pytest.mark.asyncio
async def test_an_answer_counts_for_a_requirement_of_another_topic(db):
    prov = _TurnProvider({"Kubernetes": ("done", "borrow checker")})
    _j, _p, gap, _r = await _answer_in_an_interview(db, prov)
    assert prov.calls[0][1] == ["Rust", "Kubernetes"]
    assert _status((await _stored(db, gap)).keyword_ledger) == {"Rust": "gap", "Kubernetes": "direct"}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,after", [("done", "direct"), ("less", "partial"), ("mention", "partial"), ("none", "partial")])
async def test_a_partly_met_requirement_can_only_go_up_in_the_turn(db, kind, after):
    rows = [_row("Rust", "partial", evidence=_OLD, backing={"quote": _OLD, "instrument": "quote"}), _row("Kubernetes")]
    prov = _TurnProvider({"Rust": (kind, "borrow checker")})
    _j, _p, gap, _r = await _answer_in_an_interview(db, prov, rows=rows)
    row = (await _stored(db, gap)).keyword_ledger[0]
    assert "Rust" in prov.calls[0][1] and row["status"] == after
    assert row["evidence"] == (_ANSWER if after == "direct" else _OLD)


@pytest.mark.asyncio
async def test_the_documents_and_the_interview_start_do_not_send_partly_met_requirements(db):
    now = _profile(_REAL)
    job, _p, gap = await _seed(db, [_row("Rust", "partial", evidence=_OLD), _row("Go")], now=now)
    prov = _Provider({"Rust": ("done", "Rust")})
    out = await _refresh(gap, now, db, prov, job)
    assert prov.calls[0][1] == ["Go"] and _status(out)["Rust"] == "partial"


@pytest.mark.asyncio
async def test_a_recorded_no_closes_what_it_rules_out_raises_nothing_and_earns_no_follow_up(db):
    """787:167 stays. The classifier's "met" for the other member is ignored."""
    rows = [_row("Container orchestration"), _row("Rust"), _row("Kafka")]
    prov = _TurnProvider(classifications=[
        {"requirement": "Container orchestration", "status": "gap", "reason": "no", "denied_by": "Kubernetes"},
        {"requirement": "Rust", "status": "direct", "reason": "x", "evidence_quote": _ANSWER}])
    _j, _p, gap, response = await _answer_in_an_interview(
        db, prov, rows=rows, denies=("Kubernetes",),
        topics={"Platform": ["Container orchestration", "Rust"], "Kafka": ["Kafka"]})
    assert len(prov.other) == 1 and len(prov.calls) == 1
    assert "Container orchestration" not in prov.calls[0][1]
    assert _status((await _stored(db, gap)).keyword_ledger) == {
        "Container orchestration": "denied", "Rust": "gap", "Kafka": "gap"}
    assert response.current_gap_id == "Kafka"


@pytest.mark.asyncio
async def test_a_no_alone_reverses_a_met_requirement_and_the_score_without_a_new_evidence_call(db):
    rows = [_row("Rust"), _row("Python", "direct", evidence=_OLD, backing={"quote": _OLD, "instrument": "quote"})]
    prov = _TurnProvider()
    _j, _p, gap, _r = await _answer_in_an_interview(
        db, prov, rows=[*rows, _row("Go")], topics={"Languages": ["Rust", "Python"], "Go": ["Go"]}, denies=("Python",), bullet="")
    row = await _stored(db, gap)
    assert _status(row.keyword_ledger)["Python"] == "denied" and row.match_score == 0.0
    assert prov.calls == []


@pytest.mark.asyncio
async def test_a_no_that_names_an_open_requirement_is_written_on_its_row_without_the_classifier(db):
    """The denial step alone: the classifier binds nothing here, a typed and a clicked no
    both arrive as a recorded denial."""
    rows = [_row("Rust"), _row("Go")]
    _j, _p, gap, _r = await _answer_in_an_interview(db, _TurnProvider(), rows=rows, denies=("Rust",), bullet="")
    assert _status((await _stored(db, gap)).keyword_ledger) == {"Rust": "denied", "Go": "gap"}


@pytest.mark.asyncio
async def test_a_clicked_no_closes_only_the_requirement_it_names_and_asks_no_model(db):
    """"Trifft nicht zu" (#890, RULING F-3): only a typed no is read for what else it
    rules out; the classifier here would close one requirement too many."""
    rows = [_row("Rust"), _row("Systems languages"), _row("Go")]
    prov = _TurnProvider(classifications=[
        {"requirement": "Systems languages", "status": "gap", "reason": "no", "denied_by": "Rust"}])
    _j, _p, gap, _r = await _answer_in_an_interview(
        db, prov, rows=rows, topics={"Rust": ["Rust", "Systems languages"], "Go": ["Go"]}, clicked="does_not_apply")
    row = await _stored(db, gap)
    assert _status(row.keyword_ledger) == {"Rust": "denied", "Systems languages": "gap", "Go": "gap"}
    assert prov.other == [] and prov.calls == []


@pytest.mark.asyncio
async def test_on_a_comparison_from_before_the_migration_the_turn_judges_its_own_answer_only(db):
    prov = _TurnProvider({"Rust": ("done", "borrow checker")})
    _j, _p, gap, _r = await _answer_in_an_interview(db, prov, seen=None)
    row = await _stored(db, gap)
    assert [e["text"] for e in prov.calls[0][0]] == [_ANSWER]
    assert _status(row.keyword_ledger)["Rust"] == "direct"


@pytest.mark.asyncio
async def test_an_answer_the_turn_could_not_judge_counts_at_the_next_generation_after_leaving(db):
    """The turn's call failed: the answer is still profile text the comparison has not read,
    so the next document judges it. Leaving early loses nothing."""
    job, profile, gap, _r = await _answer_in_an_interview(db, _TurnProvider(raises=RuntimeError("refused")))
    assert _status((await _stored(db, gap)).keyword_ledger) == {"Rust": "gap", "Kubernetes": "gap"}
    prov = _Provider({"Rust": ("done", "borrow checker")})
    out = await _refresh(gap, profile.profile_json, db, prov, job, seam="cv generation")
    assert [e["text"] for e in prov.calls[0][0]] == [_ANSWER]
    assert _status(out) == {"Rust": "direct", "Kubernetes": "gap"}
    assert (await _stored(db, gap)).match_score == 0.5


@pytest.mark.asyncio
async def test_the_mock_provider_answers_every_requirement_and_raises_none(db):
    from applire.providers.llm.mock import MockLLMProvider

    now = _profile(_REAL)
    names = ["Rust", 'C "plus"', "Prozess\u00fcberwachung"]
    job, _p, gap = await _seed(db, [_row(n) for n in names], now=now)
    out = await _refresh(gap, now, db, MockLLMProvider(), job)
    assert set(_status(out).values()) == {"gap"}
    assert set(gap.evidence_seen) == set(ne.evidence_fingerprints(now))  # every name was answered

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GB-26 (ADR-048 amended 2026-11-30) — the optional missing-terms note at its delivery
points, one seam test per call site of ``with_missing_terms_note``:

* ``cv.py::_render_cv_background`` (the CV final review, v1 and v2 pipelines) — read
  from the persisted ``ats_report`` the person and the agent door are served;
* ``cover_letter.py::_terminal_review_letter`` (the letter final review) — read from
  the outcome the letter's audit receives; the v2 return path and the v1 (limit-cut)
  return path each call it once, so the test runs both pipelines.

A claimable posting term the delivered document does not show is named in ONE
``kind: note`` item; the review stays clean and nothing holds. Synthetic data only."""
from __future__ import annotations

import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

_ABSENT = "Kubernetes"


def _ledger():
    return [
        {"concept": _ABSENT, "surface_forms": [_ABSENT, "K8s"], "claimable": True,
         "status": "direct", "sources": ["required"], "fit_weight": 1.0,
         "evidence": "Betrieb von Kubernetes-Clustern"},
        {"concept": "Python", "surface_forms": ["Python"], "claimable": True,
         "status": "direct", "sources": ["keyword"], "fit_weight": 0.0, "evidence": "Python"},
    ]


def _approve(chain):
    from applire.services.review_issues import ReviewSettle

    async def fake(**kw):
        d = kw["draft"]
        if kw.get("chain_id") == chain and kw.get("on_settle"):
            kw["on_settle"](ReviewSettle(path="approved", approved=True, blocking_issues=(),
                                         minor_issues=(), rounds=1, settled=d, verdict_draft=d))
        return d
    return fake


@pytest.mark.asyncio
@pytest.mark.parametrize("pipeline", ["v1", "v2"])
async def test_seam_cv_final_review_serves_the_note_and_holds_nothing(pipeline):
    import test_cv_terminal_review as tct
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from applire.db.session import Base
    from applire.models.cv import GeneratedCV
    from applire.services import point_rules, review_signals

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    try:
        ids = await tct._seed(session)
        with patch.dict("os.environ", {"CV_PIPELINE": pipeline, "LETTER_PIPELINE": pipeline}):
            await tct._run_pipeline(
                session, ids, review_fake=_approve("cv_terminal_review"),
                extra_patches=[patch("applire.services.posting_terms.stamp_for_generation",
                                     side_effect=lambda *a, **kw: _ledger())],
            )
        record = await session.get(GeneratedCV, ids[2])
        row = next(c for c in record.ats_report["checks"] if c["id"] == "terminal-review")
        notes = [n for n in row.get("notes") or [] if n.get("key") == "cv.missing_terms"]
        assert len(notes) == 1, row
        assert notes[0]["kind"] == "note" and notes[0]["subjects"] == [_ABSENT]
        assert not point_rules.is_point(notes[0])
        # nothing else on the card names the term: it is a note, never a point
        others = [n for n in row.get("notes") or [] if n.get("key") != "cv.missing_terms"]
        assert not [n for n in others if _ABSENT in str(n.get("text"))], others
        # the headline counts only points (ADR-099): the note is not among them
        count = (row.get("details_params") or {}).get("count") or 0
        assert count == sum(1 for n in others if point_rules.is_point(n)), row
        if pipeline == "v1":
            # ADR-103: the statement call decides the "Python" chip the seeded profile
            # does not record (the ledger row alone no longer releases it), so the CV
            # may hold on that chip — never on the note's term.
            pending = review_signals.open_points_pending(record)
            assert pending is None or _ABSENT not in str(pending.get("notes")), pending
    finally:
        await session.close()
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("pipeline", ["v1", "v2"])
async def test_seam_letter_final_review_carries_the_note_to_its_audit(db_m542, pipeline):
    import test_m542_letter_coverage_bound as m542

    from applire.services.cover_letter import _render_cover_letter_background
    from applire.services.terminal_review_outcome import build_terminal_review_check

    job, cl = db_m542

    async def _aparse(prompt, system=None, **kw):
        return {
            "header": {"name": "Max Prober"},
            "recipient": {"name": None, "company": None, "date": None},
            "body": {"paragraphs": ["Sehr geehrte Damen und Herren,",
                                    "Ich baue Backend-Services in Python."]},
            "signature": {"closing": None, "name": "Max Prober"},
        }

    provider = AsyncMock()
    provider.aparse_json = AsyncMock(side_effect=_aparse)
    audit = AsyncMock()

    with (
        patch.dict("os.environ", {"LETTER_PIPELINE": pipeline}),
        patch("applire.services.cover_letter.get_provider", return_value=provider),
        patch("applire.services.posting_terms.stamp_for_generation",
              side_effect=lambda *a, **kw: _ledger()),
        patch("applire.services.cover_letter.review_and_refine",
              new=AsyncMock(side_effect=_approve("letter_terminal_review"))),
        patch("applire.services.cover_letter_pdf.render_pdf",
              AsyncMock(return_value=b"%PDF-fake")),
        patch("applire.services.ats_audit.extract_text_and_pages",
              new=MagicMock(return_value=("text", 1))),
        patch("applire.services.cover_letter._update_ats_report_letter", new=audit),
        patch("applire.services.cover_letter.AsyncSessionLocal") as sl,
    ):
        sl.return_value.__aenter__.return_value = m542._M542_DB["session"]
        await _render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id)

    outcomes = [c.kwargs.get("terminal_review") for c in audit.await_args_list
                if c.kwargs.get("terminal_review") is not None]
    assert outcomes, audit.await_args_list
    notes = [n for n in outcomes[-1].notes if n.key == "letter.missing_terms"]
    assert len(notes) == 1 and notes[0].kind == "note" and notes[0].subjects == (_ABSENT,)
    row = build_terminal_review_check(outcomes[-1], document="cover_letter")
    assert not [n for n in row.notes if n.kind != "note" and _ABSENT in (n.text or "")], row


from test_m542_letter_coverage_bound import db_m542  # noqa: E402,F401


@pytest.mark.asyncio
async def test_seam_cv_v2_required_skills_line_reaches_the_reviewers_as_a_hint_only():
    """GB-26: the v2 fields block (the WRITER's) rides in the reviewers' and the
    corrector's source; its "JD-REQUIRED SKILLS … must be findable" line is followed
    there by the sentence that a listed skill the draft does not show is never an issue.
    The writer's own prompt is unchanged."""
    import test_cv_terminal_review as tct
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from applire.db.session import Base
    from applire.prompts.cv_tailoring import JD_REQUIRED_SKILLS_HEAD, V2_REQUIRED_SKILLS_REVIEW_NOTE

    sources: dict[str, str] = {}

    async def capture(**kw):
        sources.setdefault(kw.get("chain_id"), str(kw.get("source", "")))
        return kw["draft"]

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    try:
        ids = await tct._seed(session)
        with patch.dict("os.environ", {"CV_PIPELINE": "v2"}):
            await tct._run_pipeline(
                session, ids, review_fake=capture,
                extra_patches=[patch("applire.services.cv_v2.required_vault_skills",
                                     return_value=[_ABSENT])],
            )
    finally:
        await session.close()
        await engine.dispose()
    for chain in ("cv_tailoring", "cv_terminal_review"):
        src = sources.get(chain, "")
        assert JD_REQUIRED_SKILLS_HEAD in src, (chain, sorted(sources))
        assert V2_REQUIRED_SKILLS_REVIEW_NOTE in src, chain
        assert src.index(V2_REQUIRED_SKILLS_REVIEW_NOTE) > src.index(JD_REQUIRED_SKILLS_HEAD)

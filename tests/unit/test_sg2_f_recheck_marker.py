# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet F-9 (adversarial final review): the re-check marker of a saved edit.

* F2 — a re-check settles only the pending marker it started under: a save
  committed while it ran leaves its own marker (still pending) and the re-check's
  result is not written, for the CV and the cover letter;
* F5 — a marker dated in the future is stale (not pending, held as not re-checked);
* the 300-second bound sits on one side for ``pending`` and ``unchecked``: 300 s
  exactly is stale;
* ``pending`` reads the basis (a content change without a new marker is not pending);
* the import summary skips a conflict entry that is not an object.
No provider call.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_c_mdg9_holds import GREEN, _cv_patches, _reaudit_cv  # noqa: E402
from test_cv_docx_endpoint import client, db, ready_cv  # noqa: E402,F401
from test_sorbet_l_letter_open_points import red_letter  # noqa: E402,F401

from applire.services import audit_state  # noqa: E402

T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)


def _row():
    return SimpleNamespace(tailored_data={"a": 1}, content_snapshot=None, section_overrides=None,
                           ats_report=None, review_state=None, origin="pipeline", truthfulness_report=None,
                           audit_state=None)


def _marked_at(at: datetime):
    rec = _row()
    audit_state.mark_pending(rec)
    rec.audit_state = {**rec.audit_state, "at": at.isoformat()}
    return rec


# ── the stale bound ──


@pytest.mark.parametrize("age,is_pending", [
    (0.0, True), (299.999, True), (300.0, False), (300.001, False), (-0.001, False), (-86400.0, False),
])
def test_the_stale_bound_and_the_future(age, is_pending):
    rec = _marked_at(T0 - timedelta(seconds=age))
    with patch.object(audit_state, "_now", return_value=T0):
        assert audit_state.pending(rec) is is_pending
        held = audit_state.unchecked(rec)
    if is_pending:
        assert held is None
    else:
        assert held is not None and held["reason"] == "audit_lost"


def test_pending_reads_the_basis():
    rec = _marked_at(T0)
    with patch.object(audit_state, "_now", return_value=T0):
        assert audit_state.pending(rec) is True
        rec.tailored_data = {"a": 2}  # content changed, no new marker
        assert audit_state.pending(rec) is False
        assert audit_state.unchecked(rec)["reason"] == "content_changed"


# ── a second save while the re-check runs ──


@pytest.mark.asyncio
async def test_a_cv_recheck_outdated_by_a_second_save_writes_nothing(db, ready_cv):  # noqa: F811
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from applire.models.cv import GeneratedCV
    from applire.services import cv as cv_mod

    await _reaudit_cv(db, ready_cv, truth=GREEN)
    ready_cv.section_overrides = {"summary": "first edit"}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def second_save(*a, **k):
        async with factory() as other:
            rec = await other.get(GeneratedCV, ready_cv.id)
            rec.section_overrides = {"summary": "second edit"}
            audit_state.mark_pending(rec)
            await other.commit()
        return GREEN

    with ExitStack() as stack:
        for p in _cv_patches(truth=GREEN):
            stack.enter_context(p)
        stack.enter_context(patch.object(cv_mod, "_truth_audit", new=AsyncMock(side_effect=second_save)))
        settled = await cv_mod._update_ats_report(ready_cv, db, critic=False)
    assert settled is False
    async with factory() as fresh:
        rec = await fresh.get(GeneratedCV, ready_cv.id)
        assert rec.section_overrides == {"summary": "second edit"}
        assert audit_state.pending(rec) is True
        # the marker is save 2's own, untouched (this harness shares one connection,
        # so a column the re-check autoflushed earlier is committed by save 2's
        # commit; the marker is written only after the claim)
        assert rec.audit_state["basis"] == audit_state.fingerprint(rec)
        assert rec.audit_state["state"] == "pending"
    # the caller holds the stored state, not its own outdated result
    assert ready_cv.section_overrides == {"summary": "second edit"}


@pytest.mark.asyncio
async def test_a_cv_recheck_under_its_own_marker_settles(db, ready_cv):  # noqa: F811
    await _reaudit_cv(db, ready_cv, truth=GREEN)
    ready_cv.section_overrides = {"summary": "first edit"}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    assert audit_state.started_marker(ready_cv) is not None
    await _reaudit_cv(db, ready_cv, truth=GREEN)
    assert ready_cv.audit_state["state"] == "done"
    assert audit_state.pending(ready_cv) is False
    assert audit_state.unchecked(ready_cv) is None


@pytest.mark.asyncio
async def test_the_letter_recheck_outdated_by_a_second_save_stays_pending(db, red_letter):  # noqa: F811
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from applire.models.cover_letter import GeneratedCoverLetter
    from applire.services import cover_letter as cl_mod

    red_letter.section_overrides = {"body": "first edit"}
    audit_state.mark_pending(red_letter)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def second_save(*a, **k):
        async with factory() as other:
            rec = await other.get(GeneratedCoverLetter, red_letter.id)
            rec.section_overrides = {"body": "second edit"}
            audit_state.mark_pending(rec)
            await other.commit()
        return red_letter.truthfulness_report

    with patch.object(cl_mod, "_letter_truth_audit", new=AsyncMock(side_effect=second_save)), \
         patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(return_value=b"pdf")), \
         patch("applire.services.ats_audit.extract_text_and_pages", new=MagicMock(return_value=("t", 1))):
        settled = await cl_mod._update_ats_report_letter(red_letter, db, critic=False)
    assert settled is False
    async with factory() as fresh:
        rec = await fresh.get(GeneratedCoverLetter, red_letter.id)
        assert rec.section_overrides == {"body": "second edit"}
        assert audit_state.pending(rec) is True, rec.audit_state
        assert rec.audit_state["basis"] == audit_state.fingerprint(rec)


@pytest.mark.asyncio
async def test_a_write_of_the_callers_own_content_is_not_guarded(db, ready_cv):  # noqa: F811
    """The page-length pick writes content and reports in one commit: the re-check
    is the caller's own write, not one that started under a saved edit's marker."""
    ready_cv.section_overrides = {"summary": "first edit"}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    ready_cv.section_overrides = {"summary": "the caller's own change"}
    assert audit_state.started_marker(ready_cv) is None


def test_a_record_with_no_pending_marker_starts_under_none():
    rec = _row()
    assert audit_state.started_marker(rec) is None
    audit_state.record_audit(rec, ran=True)
    assert audit_state.started_marker(rec) is None


# ── the import summary ──


def test_a_conflict_entry_that_is_not_an_object_is_skipped():
    from applire.mcp.server import _conflicts_waiting

    assert _conflicts_waiting(["x", 3, None, {"section": "skills"}]) == [{"kind": "other", "section": "skills"}]
    assert _conflicts_waiting(None) == []


# ── the review action's awaited re-audit (review_actions.reaudit) ──


async def _recheck_with(db, ready_cv, second_save):  # noqa: F811
    from applire.services import cv as cv_mod
    from applire.services import review_actions

    with ExitStack() as stack:
        for p in _cv_patches(truth=GREEN):
            stack.enter_context(p)
        if second_save is not None:
            stack.enter_context(patch.object(cv_mod, "_truth_audit", new=AsyncMock(side_effect=second_save)))
        return await review_actions.recheck("cv", ready_cv.id, db)


@pytest.mark.asyncio
async def test_an_outdated_reaudit_of_a_review_action_does_not_mark_the_document_audited(db, ready_cv):  # noqa: F811
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from applire.models.cv import GeneratedCV
    from applire.services import review_actions

    await _reaudit_cv(db, ready_cv, truth=GREEN)
    ready_cv.section_overrides = {"summary": "first edit"}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def second_save(*a, **k):
        async with factory() as other:
            rec = await other.get(GeneratedCV, ready_cv.id)
            rec.section_overrides = {"summary": "second edit"}
            audit_state.mark_pending(rec)
            await other.commit()
        return GREEN

    out = await _recheck_with(db, ready_cv, second_save)
    assert out.record.section_overrides == {"summary": "second edit"}
    assert audit_state.pending(out.record) is True
    assert review_actions.audited_current("cv", out.record) is False


@pytest.mark.asyncio
async def test_a_reaudit_under_its_own_marker_marks_the_document_audited(db, ready_cv):  # noqa: F811
    from applire.services import review_actions

    await _reaudit_cv(db, ready_cv, truth=GREEN)
    ready_cv.section_overrides = {"summary": "first edit"}
    audit_state.mark_pending(ready_cv)
    await db.commit()
    out = await _recheck_with(db, ready_cv, None)
    assert audit_state.pending(out.record) is False
    assert review_actions.audited_current("cv", out.record) is True

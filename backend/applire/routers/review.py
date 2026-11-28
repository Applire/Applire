# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-090 — the review surface's group-1 actions, for both document kinds.

``/api/cv/{id}/review/*`` and ``/api/cover-letter/{id}/review/*`` (WORK-PACKAGES
Contract 2). Every write awaits the document re-audit and answers with the
refreshed ATS report response (``review_state`` on it), the truthfulness report
(or null) and ``review_state``. The logic lives in ``services/review_actions.py``.

Status mapping: unknown document → 404; malformed ``finding_key`` → 422; a key
the current report does not list, ``undo`` without a decision, or ``undo`` of an
``added`` decision, *take-out* of a stem-only finding (RULING B-1), or *take-out*
on a passage whose job title / employer name holds the wording (WP-R), or
*supported* on a wording the profile does not hold (#797, ``not_in_profile``),
or *add-evidence* / *supported* on a term a recorded denial covers (build-2 F2,
``finding_denied`` + ``denials``) → 409 (``detail.error`` names which); the removal rewrite not
installed → 503.
"""
from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from applire.auth.deps import require_user
from applire.auth.deps import ModelWorkDoor, admit_model_work, try_admit_model_work
from applire.models.user import User
from applire.db.session import get_db
from applire.providers import get_provider
from applire.providers.llm.base import LLMProvider
from applire.schemas.ats import ATSReportResponse, SectionChangeModel
from applire.schemas.oracle import TruthfulnessReport
from applire.schemas.testimony import TestimonyResult
from applire.services import review_actions as ra

router = APIRouter(tags=["review"])

Kind = Literal["cv", "cover_letter"]


async def _get_provider(_payer=Depends(admit_model_work)) -> LLMProvider:
    """ADR-096 cl. 4: admitted (``model_work``) before the provider is built;
    the payer decision travels with the request and its background tasks."""
    return get_provider()


# ── bodies & responses ───────────────────────────────────────────────────────


class FindingKeyBody(BaseModel):
    finding_key: str = Field(..., min_length=3, max_length=2000)


class KeepBody(FindingKeyBody):
    """#702 — *So lassen*: ``keep=false`` withdraws the decision."""

    keep: bool = True
    #: MD-G9 (adv/holds D-9): on ``send:terminal-review`` with ``keep=true``, the
    #: basis of the open points the client read (``open_points_hash``, or
    #: ``unreviewed_changes_hash`` on an unverified row). A different current set is
    #: 409 ``open_points_changed``.
    basis: Optional[str] = Field(default=None, max_length=64)


class AddEvidenceBody(FindingKeyBody):
    text: str = Field(..., min_length=1, max_length=20_000)


class ReviewStateResponse(BaseModel):
    review_state: dict


class ReviewReportResponse(ReviewStateResponse):
    report: ATSReportResponse
    truthfulness: Optional[TruthfulnessReport] = None


class AddEvidenceResponse(ReviewReportResponse):
    testimony: TestimonyResult
    # ADR-099 cl. 6 (WP-C, additive): the answer did not clear the finding —
    # the "Stimmt das?" card now offers only "Entfernen".
    remove_only: bool = False
    still_listed: bool = False


class MoveBody(FindingKeyBody):
    """ADR-099 cl. 6 — "Wohin gehört das?": one of the stations ``/stations`` named."""

    station_id: str = Field(..., min_length=1, max_length=500)


class TranslateBody(BaseModel):
    """ADR-099 cl. 9 — "Diese Stellen übersetzen": a subset of the spans the
    failed document-language check names; omitted = all of them."""

    # SEC-2: the list AND each item are bounded (a span is one sentence or
    # paragraph the check named; 5000 chars like ``removal_text``).
    spans: Optional[list[Annotated[str, StringConstraints(min_length=1, max_length=5000)]]] = Field(
        default=None, max_length=50
    )


class RemovalEvidenceBody(BaseModel):
    """ADR-099 cl. 5 — "Doch, stimmt – wo?" on one item of the removal line."""

    removal_text: str = Field(..., min_length=1, max_length=5000)
    text: str = Field(..., min_length=1, max_length=20_000)


class StationOut(BaseModel):
    station_id: str
    experience_id: Optional[str] = None
    title: str = ""
    organization: str = ""


class StationsResponse(BaseModel):
    stations: list[StationOut]


class RemovalEvidenceResponse(ReviewStateResponse):
    testimony: TestimonyResult


SectionChange = SectionChangeModel  # one shape for the take-out and the R-2 delta


class SupportedResponse(ReviewReportResponse):
    still_listed: bool


class FigureOutProposalResponse(BaseModel):
    """#856 RULING M-13 step 1: the line as it would read (``after``) and the basis
    to send back with [Übernehmen]; ``offered`` false = "Die Zahl ließ sich nicht
    sauber herausnehmen." (then Entfernen / Ja, passt so)."""

    offered: bool
    before: str
    after: Optional[str] = None
    basis: Optional[str] = None


class FigureOutApplyBody(FindingKeyBody):
    line: str = Field(..., min_length=1, max_length=5000)
    basis: str = Field(..., min_length=8, max_length=64)


class TakeOutResponse(ReviewReportResponse):
    changes: list[SectionChange]
    still_listed: bool


# ── helpers ──────────────────────────────────────────────────────────────────


async def _reports(kind: Kind, doc_id: uuid.UUID, db: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    if kind == "cv":
        from applire.services.cv import get_cv_ats_report, get_cv_truthfulness_report

        ats = await get_cv_ats_report(doc_id, db, user_id=user_id)
        truth = await get_cv_truthfulness_report(doc_id, db, user_id=user_id)
    else:
        from applire.services.cover_letter import (
            get_cover_letter_ats_report,
            get_cover_letter_truthfulness_report,
        )

        ats = await get_cover_letter_ats_report(doc_id, db, user_id=user_id)
        truth = await get_cover_letter_truthfulness_report(doc_id, db, user_id=user_id)
    return {"report": ats, "truthfulness": truth.report, "review_state": ats.review_state or {}}


async def _run(coro):
    try:
        return await coro
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except ra.FindingNotListed as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "finding_not_listed", "message": str(exc)})
    except ra.NoDecision as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "no_decision", "message": str(exc)})
    except ra.UndoUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "undo_unavailable_for_added", "message": str(exc)})
    except ra.TakeOutStemOnly as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "take_out_unavailable_stem_only", "message": str(exc)})
    except ra.TakeOutProtectedName as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "take_out_unavailable_protected_name", "message": str(exc)})
    except ra.FindingAboutEmployer as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "finding_about_employer", "message": str(exc)})
    except ra.FindingDenied as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "finding_denied", "message": str(exc), "denials": exc.denials})
    except ra.NotSupportedByProfile as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "not_in_profile", "message": str(exc)})
    except ra.RewriteUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except ra.ProposalStale as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "proposal_stale", "message": str(exc)})
    except ra.ResolverUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail={"error": "resolver_unavailable", "message": str(exc)})
    except ra.ResolverNotApplicable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "action_not_applicable", "message": str(exc)})
    except ra.ResolverRewriteFailed as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail={"error": "rewrite_failed", "message": str(exc)})
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc))


# ── one set of handlers, mounted for both kinds ──────────────────────────────


def _mount(prefix: str, kind: Kind) -> None:
    async def add_evidence(
        doc_id: uuid.UUID,
        body: AddEvidenceBody,
        db: AsyncSession = Depends(get_db),
        provider: LLMProvider = Depends(_get_provider),
        _auth: User = Depends(require_user),
    ) -> AddEvidenceResponse:
        """ADR-090 cl. 4 — testimony (the `/api/profile/testimony` service), then
        the awaited document re-audit."""
        out = await _run(ra.add_evidence(kind, doc_id, body.finding_key, body.text, db, provider, user_id=_auth.id))
        return AddEvidenceResponse(
            testimony=out.testimony,
            still_listed=out.still_listed,
            remove_only=ra.remove_only(out.record, body.finding_key),
            **await _reports(kind, doc_id, db, _auth.id),
        )

    async def take_out(
        doc_id: uuid.UUID,
        body: FindingKeyBody,
        db: AsyncSession = Depends(get_db),
        provider: LLMProvider = Depends(_get_provider),
        _auth: User = Depends(require_user),
    ) -> TakeOutResponse:
        """ADR-090 cl. 3 — model rewrite of each section holding the wording,
        saved, re-audited in this request, undoable."""
        out = await _run(ra.take_out(kind, doc_id, body.finding_key, db, provider, user_id=_auth.id))
        return TakeOutResponse(
            changes=[SectionChange(**c) for c in out.changes],
            still_listed=out.still_listed,
            **await _reports(kind, doc_id, db, _auth.id),
        )

    async def undo(
        doc_id: uuid.UUID,
        body: FindingKeyBody,
        db: AsyncSession = Depends(get_db),
        _door: ModelWorkDoor = Depends(try_admit_model_work),
        _auth: User = Depends(require_user),
    ) -> ReviewReportResponse:
        """Restore the text a *take it out* / *edited* decision replaced; re-audit."""
        await _run(ra.undo(kind, doc_id, body.finding_key, db, user_id=_auth.id))
        return ReviewReportResponse(**await _reports(kind, doc_id, db, _auth.id))

    async def edited(
        doc_id: uuid.UUID,
        body: FindingKeyBody,
        db: AsyncSession = Depends(get_db),
        _door: ModelWorkDoor = Depends(try_admit_model_work),
        _auth: User = Depends(require_user),
    ) -> ReviewReportResponse:
        """ADR-090 cl. 5 — after a section save opened from a finding: await the
        re-audit; record `edited` when the finding cleared."""
        await _run(ra.edited(kind, doc_id, body.finding_key, db, user_id=_auth.id))
        return ReviewReportResponse(**await _reports(kind, doc_id, db, _auth.id))

    async def kept(
        doc_id: uuid.UUID,
        body: KeepBody,
        db: AsyncSession = Depends(get_db),
        _auth: User = Depends(require_user),
    ) -> ReviewStateResponse:
        """#702 (ADR-060 amended 2026-10-07) — record or withdraw the `kept`
        decision on a cross-document item (`critic:` key). Nothing in the
        document changes, so there is no re-audit."""
        from applire.services import review_signals
        from applire.services.review_state import load_state

        try:
            out = await _run(
                review_signals.keep(
                    kind, doc_id, body.finding_key, db, keep=body.keep, user_id=_auth.id,
                    basis=body.basis,
                    check_basis=body.finding_key == review_signals.TERMINAL_REVIEW_KEY and body.keep,
                )
            )
        except review_signals.OpenPointsChanged:
            # GB-6: the refusal says that the card changed and where to read it
            # again; it carries no state of the card.
            raise HTTPException(status.HTTP_409_CONFLICT, detail={
                "error": "open_points_changed",
                "message": (
                    "The open points changed since this card was read (or the request "
                    "named none): read the review again and decide on the current points."
                ),
                "reread": f"{prefix}/{doc_id}/ats-report",
            })
        return ReviewStateResponse(review_state=load_state(out.record.review_state))

    async def supported(
        doc_id: uuid.UUID,
        body: FindingKeyBody,
        db: AsyncSession = Depends(get_db),
        _door: ModelWorkDoor = Depends(try_admit_model_work),
        _auth: User = Depends(require_user),
    ) -> SupportedResponse:
        """Bug #797 / ruling D2-5 = A (ADR-090 cl. 6 amended) — *Stimmt* on a
        finding the profile already holds: confirm a matching unconfirmed skill,
        re-audit, record `supported` with the receipt. 409 `not_in_profile` when
        a wording is not in the profile (the surface then asks for testimony)."""
        out = await _run(ra.confirm_supported(kind, doc_id, body.finding_key, db, user_id=_auth.id))
        return SupportedResponse(still_listed=out.still_listed, **await _reports(kind, doc_id, db, _auth.id))

    async def walked(
        doc_id: uuid.UUID,
        db: AsyncSession = Depends(get_db),
        _auth: User = Depends(require_user),
    ) -> ReviewStateResponse:
        """Stamp `walked_at` (replaces ADR-081 cl. 5a's browser-local bit)."""
        out = await _run(ra.walked(kind, doc_id, db, user_id=_auth.id))
        from applire.services.review_state import load_state

        return ReviewStateResponse(review_state=load_state(out.record.review_state))

    # ── ADR-099 resolvers (UAT-2 fix round, WP-C) ──────────────────────────

    async def stations(
        doc_id: uuid.UUID,
        body: FindingKeyBody,
        db: AsyncSession = Depends(get_db),
        _auth: User = Depends(require_user),
    ) -> StationsResponse:
        """ADR-099 cl. 6 — the answers of "Wohin gehört das?" (read-only)."""
        out = await _run(ra.stations(kind, doc_id, body.finding_key, db, user_id=_auth.id))
        return StationsResponse(stations=[StationOut(**s) for s in out.stations])

    async def move(
        doc_id: uuid.UUID,
        body: MoveBody,
        db: AsyncSession = Depends(get_db),
        provider: LLMProvider = Depends(_get_provider),
        _auth: User = Depends(require_user),
    ) -> TakeOutResponse:
        """ADR-099 cl. 6 — move the sentence to the owning station (corrector
        edit of that sentence), re-audited in this request, undoable."""
        out = await _run(ra.move(kind, doc_id, body.finding_key, body.station_id, db, provider, user_id=_auth.id))
        return TakeOutResponse(
            changes=[SectionChange(**c) for c in out.changes],
            still_listed=out.still_listed,
            **await _reports(kind, doc_id, db, _auth.id),
        )

    async def as_goal(
        doc_id: uuid.UUID,
        body: FindingKeyBody,
        db: AsyncSession = Depends(get_db),
        provider: LLMProvider = Depends(_get_provider),
        _auth: User = Depends(require_user),
    ) -> TakeOutResponse:
        """ADR-099 cl. 6 — "Ist das erreicht?" → Nein: the sentence is rewritten
        as the goal the profile states; re-audited, undoable."""
        out = await _run(ra.as_goal(kind, doc_id, body.finding_key, db, provider, user_id=_auth.id))
        return TakeOutResponse(
            changes=[SectionChange(**c) for c in out.changes],
            still_listed=out.still_listed,
            **await _reports(kind, doc_id, db, _auth.id),
        )

    async def figure_out(
        doc_id: uuid.UUID,
        body: FindingKeyBody,
        db: AsyncSession = Depends(get_db),
        provider: LLMProvider = Depends(_get_provider),
        _auth: User = Depends(require_user),
    ) -> FigureOutProposalResponse:
        """#856 RULING M-13 step 1 — "Nein, Zahl herausnehmen": the line as it
        would read without the result. Nothing is written or stored."""
        p = await _run(ra.figure_out(kind, doc_id, body.finding_key, db, provider, user_id=_auth.id))
        return FigureOutProposalResponse(offered=p.after is not None, before=p.before, after=p.after, basis=p.basis)

    async def figure_out_apply(
        doc_id: uuid.UUID,
        body: FigureOutApplyBody,
        db: AsyncSession = Depends(get_db),
        _door: ModelWorkDoor = Depends(try_admit_model_work),
        _auth: User = Depends(require_user),
    ) -> TakeOutResponse:
        """#856 RULING M-13 step 2 — [Übernehmen]: the proposed line under its
        basis; a stale basis is 409 ``proposal_stale`` (nothing written).
        Re-audited, undoable."""
        out = await _run(ra.figure_out_apply(kind, doc_id, body.finding_key, body.line, body.basis, db,
                                             user_id=_auth.id))
        return TakeOutResponse(
            changes=[SectionChange(**c) for c in out.changes],
            still_listed=out.still_listed,
            **await _reports(kind, doc_id, db, _auth.id),
        )

    async def translate(
        doc_id: uuid.UUID,
        body: TranslateBody,
        db: AsyncSession = Depends(get_db),
        provider: LLMProvider = Depends(_get_provider),
        _auth: User = Depends(require_user),
    ) -> TakeOutResponse:
        """ADR-099 cl. 9 — "Diese Stellen übersetzen": only those sentences,
        then the re-audit; undoable under ``send:document-language``."""
        out = await _run(ra.translate(kind, doc_id, body.spans, db, provider, user_id=_auth.id))
        return TakeOutResponse(
            changes=[SectionChange(**c) for c in out.changes],
            still_listed=out.still_listed,
            **await _reports(kind, doc_id, db, _auth.id),
        )

    async def recheck(
        doc_id: uuid.UUID,
        db: AsyncSession = Depends(get_db),
        _payer=Depends(admit_model_work),
        _auth: User = Depends(require_user),
    ) -> ReviewReportResponse:
        """ADR-099 cl. 9 / UAT-3h — "Jetzt prüfen": the full report re-run on
        this version (no new version). Model work: admitted at the door (ADR-096
        cl. 4); a re-check that cannot complete keeps the stored reports."""
        await _run(ra.recheck(kind, doc_id, db, user_id=_auth.id))
        return ReviewReportResponse(**await _reports(kind, doc_id, db, _auth.id))

    async def removal_evidence(
        doc_id: uuid.UUID,
        body: RemovalEvidenceBody,
        db: AsyncSession = Depends(get_db),
        provider: LLMProvider = Depends(_get_provider),
        _auth: User = Depends(require_user),
    ) -> RemovalEvidenceResponse:
        """ADR-099 cl. 5 — "Doch, stimmt – wo?": testimony for one removed claim;
        the next version may use it."""
        from applire.services.review_state import load_state

        out = await _run(
            ra.removal_evidence(kind, doc_id, body.removal_text, body.text, db, provider, user_id=_auth.id)
        )
        return RemovalEvidenceResponse(testimony=out.testimony, review_state=load_state(out.record.review_state))

    async def shorten(
        doc_id: uuid.UUID,
        db: AsyncSession = Depends(get_db),
        provider: LLMProvider = Depends(_get_provider),
        _auth: User = Depends(require_user),
    ) -> TakeOutResponse:
        """ADR-099 cl. 7 (letter) — "Auf {n} Seite kürzen": one corrector call
        + re-audit; undoable under ``page:page-overflow``."""
        out = await _run(ra.shorten_letter(kind, doc_id, db, provider, user_id=_auth.id))
        return TakeOutResponse(
            changes=[SectionChange(**c) for c in out.changes],
            still_listed=out.still_listed,
            **await _reports(kind, doc_id, db, _auth.id),
        )

    async def keep_length(
        doc_id: uuid.UUID,
        db: AsyncSession = Depends(get_db),
        _door: ModelWorkDoor = Depends(try_admit_model_work),
        _auth: User = Depends(require_user),
    ) -> ReviewReportResponse:
        """ADR-099 cl. 7 (letter) — "{n} Seiten behalten": decision ``kept``; the
        re-audit decides the page-length row."""
        await _run(ra.keep_length(kind, doc_id, db, user_id=_auth.id))
        return ReviewReportResponse(**await _reports(kind, doc_id, db, _auth.id))

    tag = "cv" if kind == "cv" else "cover-letter"
    for name, fn, model in (
        ("shorten", shorten, TakeOutResponse),
        ("keep-length", keep_length, ReviewReportResponse),
        ("stations", stations, StationsResponse),
        ("move", move, TakeOutResponse),
        ("as-goal", as_goal, TakeOutResponse),
        ("figure-out", figure_out, FigureOutProposalResponse),
        ("figure-out-apply", figure_out_apply, TakeOutResponse),
        ("translate", translate, TakeOutResponse),
        ("recheck", recheck, ReviewReportResponse),
        ("removal-evidence", removal_evidence, RemovalEvidenceResponse),
        ("add-evidence", add_evidence, AddEvidenceResponse),
        ("take-out", take_out, TakeOutResponse),
        ("undo", undo, ReviewReportResponse),
        ("edited", edited, ReviewReportResponse),
        ("walked", walked, ReviewStateResponse),
        ("kept", kept, ReviewStateResponse),
        ("supported", supported, SupportedResponse),
    ):
        fn.__name__ = f"review_{name.replace('-', '_')}_{tag.replace('-', '_')}"
        router.add_api_route(
            f"{prefix}/{{doc_id}}/review/{name}", fn, methods=["POST"], response_model=model,
        )


_mount("/api/cv", "cv")
_mount("/api/cover-letter", "cover_letter")

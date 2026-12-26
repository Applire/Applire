# Copyright (C) 2024-2026 Tobias Rosenbaum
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

import json
import uuid
from typing import Awaitable

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from applire.internal_errors import internal_server_error
from applire.auth.deps import require_user, user_or_signed_link
from applire.auth.deps import ModelWorkDoor, admit_model_work, try_admit_model_work
from applire.models.user import User
from applire.config import settings
from applire.db.session import get_db
from applire.exceptions import LLMRateLimitError, LLMTimeoutError
from applire.providers import get_provider
from applire.providers.llm.base import LLMProvider
from applire.schemas.ats import ATSReportResponse
from applire.schemas.oracle import TruthfulnessReportResponse
from applire.schemas.outcome_critic import OutcomeCriticReportResponse
from applire.schemas.cv import CVGenerateRequest, CVGenerateResponse, CVPageOverflow, CVPageOverflowChoiceRequest, CVPageOverflowPreview, CVPageOverflowPreviewRequest, CVProfileDiffResponse, CVSignatureOverrideRequest, CVSignatureOverrideResponse, CVStatusResponse
from applire.schemas.cv_sections import (
    AssistAcceptRequest,
    AssistAcceptResponse,
    AssistAnswerRequest,
    AssistAnswerResponse,
    AssistStartRequest,
    AssistStartResponse,
    CVSectionsResponse,
    RewriteRequest,
    RewriteResponse,
    SectionPatchRequest,
    SectionPatchResponse,
)
from applire.services.cv import generate_cv, get_cv_ats_report, get_cv_critic_report, get_cv_docx, get_cv_html, get_cv_pdf, get_cv_status, get_cv_truthfulness_report, get_docx_filename, get_pdf_filename, list_cvs_for_job, set_cv_signature_override
from applire.services.cv import PageOverflowBadRoles, PageOverflowConflict, preview_page_overflow_roles, set_page_overflow_choice
from applire.services.cv_diff import get_cv_profile_diff
from applire.exceptions import ReconcileFailedError
from applire.services.cv_assist import (
    accept_assist_answer,
    rewrite_section,
    start_assist_session,
    submit_assist_answer,
)
from applire.schemas.cv_certificates import (
    CertificateActionRequest,
    CertificateNameRequest,
    CVCertificatesResponse,
)
from applire.services import certificate_panel
from applire.services.cv_section_editor import get_cv_sections, patch_cv_section
from applire.services.flow.orchestrator import record_generated_cv

router = APIRouter(prefix="/api/cv", tags=["cv"])


async def _get_provider(_payer=Depends(admit_model_work)) -> LLMProvider:
    """ADR-096 cl. 4: admitted (``model_work``) before the provider is built;
    the payer decision travels with the request and its background tasks."""
    return get_provider()


@router.post(
    "/generate",
    response_model=CVGenerateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_generate(
    body: CVGenerateRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    _auth: User = Depends(require_user),
) -> CVGenerateResponse:
    """Enqueue async CV generation. Returns immediately with status='pending'.
    Poll GET /api/cv/{cv_id}/status until status='ready'."""
    # #232: derive from the operator-configured external origin, not the
    # incoming request's Host — a reverse proxy on a non-80/443 port drops
    # the port from request.base_url, pointing agents/UIs at the wrong origin.
    base_url = settings.applire_base_url.rstrip("/")
    try:
        response = await generate_cv(
            body.job_id,
            db,
            provider,
            background_tasks,
            body.template,
            base_url,
            target_pages=body.target_pages,
            user_id=_auth.id,
        )
        # 789:248 (ADR-016 amended 2026-11-07, WP-F): record the finished CV on
        # its flow server-side. Scheduled AFTER generate_cv's render task —
        # a response's background tasks run in order — so the person may leave
        # the page while it is written. Web door only (the agent keeps its ledger).
        background_tasks.add_task(record_generated_cv, response.cv_id, user_id=_auth.id)
        return response
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.post_generate")


@router.get("/{cv_id}/status", response_model=CVStatusResponse)
async def get_status(
    cv_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> CVStatusResponse:
    """Poll CV generation progress (17.12). Returns pdf_url/html_url only when ready."""
    # #232: derive from the operator-configured external origin, not the
    # incoming request's Host — a reverse proxy on a non-80/443 port drops
    # the port from request.base_url, pointing agents/UIs at the wrong origin.
    base_url = settings.applire_base_url.rstrip("/")
    try:
        return await get_cv_status(cv_id, db, base_url, user_id=_auth.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.get_status")


@router.get("/{cv_id}/ats-report", response_model=ATSReportResponse)
async def get_cv_ats_report_handler(
    cv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> ATSReportResponse:
    """ADR-039: persisted ATS audit report. `report` is null until generation + audit complete."""
    try:
        return await get_cv_ats_report(cv_id, db, user_id=_auth.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/{cv_id}/truthfulness-report", response_model=TruthfulnessReportResponse)
async def get_cv_truthfulness_report_handler(
    cv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> TruthfulnessReportResponse:
    """ADR-052 / US246: persisted truthfulness self-audit. `report` is null until
    generation + self-audit complete (or for pre-Tiramisu rows)."""
    try:
        return await get_cv_truthfulness_report(cv_id, db, user_id=_auth.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/{cv_id}/critic-report", response_model=OutcomeCriticReportResponse)
async def get_cv_critic_report_handler(
    cv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> OutcomeCriticReportResponse:
    """ADR-060 (third amendment) / E049 49.6: the outcome critic's Pass A
    verdict on the ASSEMBLED CV — advisory-only, never gates delivery.
    `report` is null until generation + the critic pass complete (or for
    pre-two-mount rows); `report.reason` distinguishes did-not-run from
    ran-and-found-nothing."""
    try:
        return await get_cv_critic_report(cv_id, db, user_id=_auth.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/{cv_id}/profile-diff", response_model=CVProfileDiffResponse)
async def get_cv_profile_diff_handler(
    cv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> CVProfileDiffResponse:
    """US147 / ADR-040: deterministic diff of the generated CV vs the Master Profile,
    for the pre-download review. No LLM; reads persisted artifacts only (retention-safe)."""
    try:
        return await get_cv_profile_diff(cv_id, db, user_id=_auth.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/{cv_id}/html", response_class=HTMLResponse)
async def get_html(
    cv_id: uuid.UUID,
    request: Request,
    edit_targets: bool = Query(
        False, description="Mark each editable section with data attributes (the document page's preview)."
    ),
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(user_or_signed_link),
) -> HTMLResponse:
    try:
        # ADR-107 (DL-1): every door serves the CV whatever the review says.
        html = await get_cv_html(cv_id, db, user_id=_auth.id, edit_targets=edit_targets)
        return HTMLResponse(
            content=html,
            headers={
                "X-Frame-Options": "SAMEORIGIN",
                "Content-Security-Policy": "frame-ancestors 'self'",
            },
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.get_html")


@router.get("/{cv_id}/pdf")
async def get_pdf(
    cv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(user_or_signed_link),
) -> Response:
    try:
        pdf_bytes = await get_cv_pdf(cv_id, db, user_id=_auth.id)
        filename = await get_pdf_filename(cv_id, db, user_id=_auth.id)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.get_pdf")


@router.get("/{cv_id}/docx")
async def get_docx(
    cv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(user_or_signed_link),
) -> Response:
    """ADR-079 / E057 / US296: the editable Word export — direct python-docx,
    rendered on demand from tailored_data, no bytes persisted. Mirrors
    GET /{cv_id}/pdf's contract exactly; only the artefact differs."""
    try:
        docx_bytes = await get_cv_docx(cv_id, db, user_id=_auth.id)
        filename = await get_docx_filename(cv_id, db, user_id=_auth.id)
        return Response(
            content=docx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.get_docx")


@router.get("", response_model=list[CVStatusResponse])
async def get_cvs_for_job(
    job_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> list[CVStatusResponse]:
    """List all CVs for a given job (20.11)."""
    # #232: derive from the operator-configured external origin, not the
    # incoming request's Host — a reverse proxy on a non-80/443 port drops
    # the port from request.base_url, pointing agents/UIs at the wrong origin.
    base_url = settings.applire_base_url.rstrip("/")
    try:
        return await list_cvs_for_job(job_id, db, base_url, user_id=_auth.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.get_cvs_for_job")


@router.get("/{cv_id}/sections", response_model=CVSectionsResponse)
async def get_sections(
    cv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> CVSectionsResponse:
    """Return structured sections with gap hints (23.3). Empty sections if no snapshot yet."""
    try:
        return await get_cv_sections(cv_id, db, user_id=_auth.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.get_sections")


@router.post(
    "/{cv_id}/sections/{section_id}/assist",
    response_model=AssistStartResponse,
)
async def post_section_assist(
    cv_id: uuid.UUID,
    section_id: str,
    body: AssistStartRequest,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    _auth: User = Depends(require_user),
) -> AssistStartResponse:
    """Start a Kaile micro-session for one gap (24.1).

    Returns a single focused question. 422 if gap_id not found.
    """
    try:
        return await start_assist_session(cv_id, section_id, body.gap_id, provider, db, user_id=_auth.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.post_section_assist")


@router.patch(
    "/{cv_id}/sections/{section_id}/assist",
    response_model=AssistAnswerResponse,
)
async def patch_section_assist(
    cv_id: uuid.UUID,
    section_id: str,
    body: AssistAnswerRequest,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    _auth: User = Depends(require_user),
) -> AssistAnswerResponse:
    """Submit answer to micro-session, receive suggestion (24.2).

    422 if session_id invalid or expired.
    """
    try:
        return await submit_assist_answer(cv_id, section_id, body.session_id, body.answer, provider, db, user_id=_auth.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.patch_section_assist")


@router.post(
    "/{cv_id}/sections/{section_id}/assist/accept",
    response_model=AssistAcceptResponse,
)
async def post_section_assist_accept(
    cv_id: uuid.UUID,
    section_id: str,
    body: AssistAcceptRequest,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    _auth: User = Depends(require_user),
) -> AssistAcceptResponse:
    """783:60 (ruling V-3 = A) — "Übernehmen": the session's ANSWER goes to
    the profile as testimony (intake ``cv_assist``). 422 = unknown session or
    no answer yet; 404 = no CV / no profile; 503 ``answer_not_saved`` = the
    reconcile call failed, nothing was written, send it again (R2-13)."""
    try:
        return await accept_assist_answer(
            cv_id, section_id, body.session_id, provider, db, user_id=_auth.id
        )
    except ReconcileFailedError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "answer_not_saved",
                "message": "Your answer could not be saved to your profile — please try again.",
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.post_section_assist_accept")


@router.post(
    "/{cv_id}/sections/{section_id}/rewrite",
    response_model=RewriteResponse,
)
async def post_section_rewrite(
    cv_id: uuid.UUID,
    section_id: str,
    body: RewriteRequest,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    _auth: User = Depends(require_user),
) -> RewriteResponse:
    """Single-turn directed rewrite for a CV section (Sprint 22, US089).

    User provides free-text directions and optional gap IDs.
    Returns a suggested rewrite — does NOT save or re-render the CV.
    422 if section_id is unknown.
    """
    try:
        return await rewrite_section(
            cv_id, section_id, body.directions, body.gap_ids, provider, db,
            user_id=_auth.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.post_section_rewrite")


@router.patch(
    "/{cv_id}/sections/{section_id:path}",
    response_model=SectionPatchResponse,
)
async def patch_section(
    cv_id: uuid.UUID,
    section_id: str,
    body: SectionPatchRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _door: ModelWorkDoor = Depends(try_admit_model_work),
    _auth: User = Depends(require_user),
) -> SectionPatchResponse:
    """Write section override and re-render CV HTML (23.4).

    Returns updated HTML and the full list of applied overrides.
    422 if section_id is unknown or content > 10,000 chars.
    """
    try:
        # ADR-107 (DL-1): the rendered CV is returned on every door (an API token
        # included); the open points inform, they never withhold it.
        return await patch_cv_section(
            cv_id, section_id, body.content, body.save_to_profile, db, background_tasks,
            user_id=_auth.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.patch_section")


@router.patch("/{cv_id}/signature", response_model=CVSignatureOverrideResponse)
async def patch_cv_signature(
    cv_id: uuid.UUID,
    body: CVSignatureOverrideRequest,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> CVSignatureOverrideResponse:
    """F-4b (founder ruling, 2026-09-11): set this CV's per-document signature
    override. ``signature_override: null`` resets to the kind default
    (``signature_in_cv``) rather than turning the signature off — mirrors
    ``PATCH /{cv_id}/color`` (``routers/cv_color.py``) in shape and auth.

    Read at both render seams of the CV kind (``get_cv_html``,
    ``_prepare_cv_docx_render``) ahead of the kind default, so toggling and
    re-downloading takes effect without regenerating.
    """
    try:
        effective = await set_cv_signature_override(cv_id, body.signature_override, db, user_id=_auth.id)
        return CVSignatureOverrideResponse(
            cv_id=cv_id,
            signature_override=body.signature_override,
            signature_effective=effective,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post("/{cv_id}/page-overflow", response_model=CVPageOverflow)
async def post_page_overflow_choice(
    cv_id: uuid.UUID,
    body: CVPageOverflowChoiceRequest,
    db: AsyncSession = Depends(get_db),
    _door: ModelWorkDoor = Depends(try_admit_model_work),
    _auth: User = Depends(require_user),
) -> CVPageOverflow:
    """#786 L-3 (founder ruling 2026-10-22): keep the CV's extra page or cut to the
    target. "cut" is deterministic — the page ladder's proposal, exactly the items
    the card named — and can be changed back. 409 when the CV has no decision to
    make or changed since the proposal."""
    try:
        return CVPageOverflow(
            **await set_page_overflow_choice(cv_id, body.choice, db, user_id=_auth.id, roles=body.roles)
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PageOverflowBadRoles as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except PageOverflowConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.page_overflow")


@router.post("/{cv_id}/page-overflow/preview", response_model=CVPageOverflowPreview)
async def post_page_overflow_preview(
    cv_id: uuid.UUID,
    body: CVPageOverflowPreviewRequest,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> CVPageOverflowPreview:
    """R-1: the page count the CV would have with the chosen roles shortened to title,
    company and dates. One render of the candidate (serialised), nothing is written.
    422 for an index that cannot be shortened; 409 when the CV has no page decision."""
    try:
        return CVPageOverflowPreview(
            pages=await preview_page_overflow_roles(cv_id, body.roles, db, user_id=_auth.id)
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PageOverflowBadRoles as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except PageOverflowConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where="cv.page_overflow_preview")


# ── ADR-112 (#894): the certificates of this CV ──────────────────────────────


@router.get("/{cv_id}/certificates", response_model=CVCertificatesResponse)
async def get_certificates(
    cv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: User = Depends(require_user),
) -> CVCertificatesResponse:
    """What this CV prints of the profile's certificates and why, and what it leaves out."""
    return await _certificates("cv.get_certificates", certificate_panel.certificates_of(cv_id, db, user_id=_auth.id))


@router.post("/{cv_id}/certificates/{certificate_id}", response_model=CVCertificatesResponse)
async def post_certificate(
    cv_id: uuid.UUID,
    certificate_id: str,
    body: CertificateActionRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    _door: ModelWorkDoor = Depends(try_admit_model_work),
    _auth: User = Depends(require_user),
) -> CVCertificatesResponse:
    """``included: true`` prints the certificate in this CV and pins it for this
    application; ``false`` takes that back. 409 ``pin_limit`` / ``cv_not_ready``."""
    act = certificate_panel.add if body.included else certificate_panel.take_back
    return await _certificates("cv.post_certificate", act(
        cv_id, certificate_id, db, user_id=_auth.id, background_tasks=background_tasks))


@router.put("/{cv_id}/certificates/{certificate_id}/name", response_model=CVCertificatesResponse)
async def put_certificate_name(
    cv_id: uuid.UUID,
    certificate_id: str,
    body: CertificateNameRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    _door: ModelWorkDoor = Depends(try_admit_model_work),
    _auth: User = Depends(require_user),
) -> CVCertificatesResponse:
    """The person's wording of the name in this CV's language: stored in the profile
    (ADR-110) and printed here."""
    return await _certificates("cv.put_certificate_name", certificate_panel.name_in_document_language(
        cv_id, certificate_id, body.name, db, user_id=_auth.id, background_tasks=background_tasks))


async def _certificates(where: str, act: Awaitable[CVCertificatesResponse]) -> CVCertificatesResponse:
    try:
        return await act
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except certificate_panel.CertificateConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"error_code": exc.code, "message": str(exc)}
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise internal_server_error(exc, where=where)

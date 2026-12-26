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

"""Application router — Iteration 17

Endpoints:
  GET  /api/applications            — list user's pipeline
  POST /api/applications            — add job to tracking
  GET  /api/applications/{id}       — detail with flow state
  PATCH /api/applications/{id}      — update user-managed fields
  DELETE /api/applications/{id}     — remove from pipeline (soft-delete cascade)
  POST /api/applications/{id}/start — create FlowSession (deferred activation)
  POST /api/applications/{id}/pins  — add one fact pin (E056/ADR-077, additive)
  DELETE /api/applications/{id}/pins/{pin_id} — remove one fact pin (idempotent)
"""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from applire.internal_errors import internal_server_error
from applire.auth.deps import require_user
from applire.models.user import User
from applire.db.session import get_db
from applire.models.application import UserStatus, WorkflowStatus
from applire.schemas.application import (
    AddFactPinRequest,
    ApplicationListResponse,
    ApplicationResponse,
    CreateApplicationRequest,
    FactPin,
    PatchApplicationRequest,
)
from applire.schemas.application_mark_hired import MarkHiredResponse
from applire.services.comparisons import start_comparison
from applire.services.fact_pins import add_fact_pin, remove_fact_pin
from applire.services.application import (
    ConflictError,
    create_application,
    delete_application,
    get_application,
    list_applications,
    mark_application_hired,
    patch_application,
    start_application_workflow,
)

router = APIRouter(prefix="/api/applications", tags=["applications"])


@router.get("", response_model=ApplicationListResponse)
async def list_pipeline(
    request: Request,
    workflow_status: WorkflowStatus | None = Query(default=None),
    user_status: UserStatus | None = Query(default=None),
    q: str | None = Query(default=None, description="Search role_title, company_name, notes"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> ApplicationListResponse:
    """List all applications for the current user, sorted updated_at DESC."""
    user = current_user
    return await list_applications(user.id, db, workflow_status, user_status, q)


@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
async def create(
    body: CreateApplicationRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> ApplicationResponse:
    """Add a job to the tracking pipeline.

    Provide start_workflow=true for atomic create-and-start (same code path as POST /{id}/start).
    Requires a pre-existing job_analysis_id — call POST /api/job/analyze first.
    """
    user = current_user
    try:
        app = await create_application(user.id, body, db)
        if body.start_workflow:
            await start_comparison(
                db, background_tasks, user_id=user.id, job_id=app.job_analysis_id
            )
        return app
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="application.create")


@router.get("/{application_id}", response_model=ApplicationResponse)
async def get(
    application_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> ApplicationResponse:
    user = current_user
    try:
        return await get_application(application_id, user.id, db)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.patch("/{application_id}", response_model=ApplicationResponse)
async def patch(
    application_id: uuid.UUID,
    body: PatchApplicationRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> ApplicationResponse:
    """Update user-managed fields. workflow_status is system-managed and will be rejected (422)."""
    user = current_user
    try:
        return await patch_application(application_id, user.id, body, db)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="application.patch")


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(
    application_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> None:
    """Soft-delete the application and cascade to attached FlowSession."""
    user = current_user
    try:
        await delete_application(application_id, user.id, db)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="application.delete")


@router.post("/{application_id}/start", response_model=ApplicationResponse)
async def start_workflow(
    application_id: uuid.UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> ApplicationResponse:
    """Create a FlowSession for a tracking application (deferred activation).

    Returns 409 if a workflow has already been started for this application.
    """
    user = current_user
    try:
        app = await start_application_workflow(application_id, user.id, db)
        await start_comparison(db, background_tasks, user_id=user.id, job_id=app.job_analysis_id)
        return app
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="application.start_workflow")


@router.post("/{application_id}/mark-hired", response_model=MarkHiredResponse)
async def mark_hired(
    application_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> MarkHiredResponse:
    user = current_user
    try:
        return await mark_application_hired(application_id, user.id, db)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post(
    "/{application_id}/pins",
    response_model=FactPin,
    status_code=status.HTTP_201_CREATED,
)
async def add_pin(
    application_id: uuid.UUID,
    body: AddFactPinRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> FactPin:
    """Add one fact pin (E056/ADR-077 clause 6 — additive, never list-replace).

    422 when the quote does not resolve fail-closed inside the referenced
    vault entry, on the MAX_FACT_PINS cap, and on duplicates.
    """
    user = current_user
    try:
        return await add_fact_pin(application_id, user.id, body, db)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


@router.delete(
    "/{application_id}/pins/{pin_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_pin(
    application_id: uuid.UUID,
    pin_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> None:
    """Remove one fact pin — idempotent (an absent pin_id is not an error)."""
    user = current_user
    try:
        await remove_fact_pin(application_id, user.id, pin_id, db)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

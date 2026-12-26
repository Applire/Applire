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

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from applire.auth.deps import require_user
from applire.models.user import User
from applire.config import settings
from applire.db.session import get_db
from applire.schemas.flow import (
    AdvanceFlowRequest,
    CreateFlowRequest,
    CreateFlowResponse,
    FlowStateResponse,
)
from applire.services.comparisons import start_comparison
from applire.services.flow.orchestrator import (
    ArtifactNotFoundError,
    ArtifactRequiredError,
    InvalidTransitionError,
    advance_flow,
    create_flow,
    get_flow_state,
)

router = APIRouter(prefix="/api/flow", tags=["flow"])


def _base_url(request: Request) -> str:
    # #232: derive from the operator-configured external origin, not the
    # incoming request's Host — a reverse proxy on a non-80/443 port drops
    # the port from request.base_url, pointing agents/UIs at the wrong origin.
    # `request` is accepted (unused) to keep this a drop-in for the three
    # call sites below (they once also passed it to auth.get_current_user).
    del request
    return settings.applire_base_url.rstrip("/")


@router.post("", response_model=CreateFlowResponse, status_code=status.HTTP_201_CREATED)
async def create_flow_session(
    body: CreateFlowRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> CreateFlowResponse:
    """Create or resume a flow session for a job.

    Resolves user_type (new/returning) from profile completeness.
    Idempotent: returns the existing flow if one exists for (user_id, job_id).
    """
    user = current_user
    try:
        flow = await create_flow(body, user.id, db, base_url=_base_url(request))
        if body.job_id is not None:
            await start_comparison(db, background_tasks, user_id=user.id, job_id=body.job_id)
        return flow
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/{flow_id}/state", response_model=FlowStateResponse)
async def get_flow_state_endpoint(
    flow_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> FlowStateResponse:
    """Return current flow step, available actions, and child resource summaries.

    Resolved for its owner only — a flow_id belonging to another authenticated
    user 404s exactly like an unknown one (IDOR guard, same shape as the
    profile.py import-job and job.py gap-job lookups).
    """
    user = current_user
    try:
        return await get_flow_state(flow_id, db, base_url=_base_url(request), user_id=user.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post("/{flow_id}/advance", response_model=FlowStateResponse)
async def advance_flow_endpoint(
    flow_id: uuid.UUID,
    body: AdvanceFlowRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_user),
) -> FlowStateResponse:
    """Request a step transition.

    The backend validates against VALID_TRANSITIONS — illegal jumps return 409.
    Steps that produce an artifact RECORD artifact_id (gap_analysis, interview,
    cv_generation, complete); gap_analysis, interview and complete also REQUIRE
    it — missing it returns 422. `cv_generation` does not (#676 line 35: the step
    is entered in order to generate the CV), but records the id whenever it is
    supplied instead of dropping it. An artifact_id on any other step comes back
    as a `notices` entry on the response.

    Resolved for its owner only — a flow_id belonging to another authenticated
    user 404s exactly like an unknown one (IDOR guard), checked before any
    transition validation so it never leaks the flow's current_step.
    """
    user = current_user
    try:
        return await advance_flow(flow_id, body, db, base_url=_base_url(request), user_id=user.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except InvalidTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "current_step": exc.current,
                "target_step": exc.target,
                "allowed_transitions": exc.allowed,
            },
        )
    except ArtifactRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"artifact_id is required when advancing to '{exc.step}' "
                f"(stores it as {exc.field} on the flow record)"
            ),
        )
    except ArtifactNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"artifact_id {exc.artifact_id} does not reference an existing "
                f"record for step '{exc.step}'"
            ),
        )

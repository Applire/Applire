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
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from applire.internal_errors import internal_server_error
from applire.auth.deps import require_user
from applire.auth.deps import admit_model_work
from applire.models.user import User
from applire.db.session import get_db
from applire.exceptions import (
    LLMProviderUnavailableError,
    LLMRateLimitError,
    LLMResponseParseError,
    LLMTimeoutError,
    LLMTruncatedError,
    ReconcileFailedError,
)
from applire.providers import get_provider
from applire.providers.llm.base import LLMProvider
from applire.schemas.gap import GapAnalysisResponse
from applire.schemas.session import (
    SessionCreateRequest,
    SessionCreateResponse,
    MergeProposalRequest,
    OtherFactsRequest,
    OtherFactsResponse,
    ProfileReviewRequest,
    SessionMessageRequest,
    SessionMessageResponse,
    SessionStateResponse,
    TakeBackNoRequest,
    TakeBackNoResponse,
)
from applire.services.gap import analyze_gaps_for_session
from applire.services.job import get_job_for_user
from applire.exceptions import (
    AnswerIsOfferedOpening,
    answer_is_opening_detail,
    answer_not_saved_detail,
)
from applire.schemas.profile import MergeProposalResponse
from applire.services.interview.closed_answer_undo import NothingToTakeBack
from applire.services.interview.closed_answers import (
    ClosedAnswerNotOffered,
    ClosedAnswerTakesNoText,
    QuestionChanged,
)
from applire.services.session import (
    GapNotAskableError,
    NoFigureNotOffered,
    NoPendingFacts,
    OutcomeNotOffered,
    OutcomeRequired,
    UnknownRequirement,
    answer_other_facts,
    create_profile_review_session,
    create_session,
    get_session_state,
    review_merge_proposal,
    send_message,
    take_back_closed_no,
)
from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

router = APIRouter(prefix="/api/session", tags=["session"])


async def _get_provider(_payer=Depends(admit_model_work)) -> LLMProvider:
    """ADR-096 cl. 4: admitted (``model_work``) before the provider is built;
    the payer decision travels with the request and its background tasks."""
    return get_provider()


def _provider_unavailable_detail() -> dict:
    """#256 — structured, stable, machine-readable error body for a provider
    outage (never the raw provider payload / exception text)."""
    return {
        "error_code": "provider_unavailable",
        "message": "The AI provider is temporarily unavailable. Please try again.",
    }


@router.post("", response_model=SessionCreateResponse, status_code=status.HTTP_201_CREATED)
async def start_session(
    body: SessionCreateRequest,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    user: User = Depends(require_user),
) -> SessionCreateResponse:
    # ADR-092 cl. 5(c) / S-10: the posting must be one the caller is linked to;
    # a foreign or missing job id is the same 404.
    await get_job_for_user(db, body.job_id, user.id)
    try:
        return await create_session(body, db, provider, user_id=user.id)
    except UnknownRequirement as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": "unknown_requirement", "concepts": exc.concepts},
        )
    except GapNotAskableError as exc:
        # ADR-089 clause 1 — a Gap-Click on a cluster whose per-gap budget is
        # spent, or whose coverage is already covered/declined, is refused with
        # a stable machine-readable code the gaps page renders per case; the
        # message names the cluster.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.error_code, "message": exc.message},
        )
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc))
    except LLMRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except LLMProviderUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_provider_unavailable_detail(),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LLM returned invalid JSON",
        )
    except Exception as exc:
        raise internal_server_error(exc, where="session.create_session", logger=logger)


@router.post(
    "/profile-review",
    response_model=SessionCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_profile_review_session(
    body: ProfileReviewRequest | None = None,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    user: User = Depends(require_user),
) -> SessionCreateResponse:
    """US165 — launch the standalone profile-review interview (no JD).
    U-2 — ``issue_id`` asks the clicked hub item first."""
    try:
        return await create_profile_review_session(
            db, provider, user_id=user.id, issue_id=body.issue_id if body else None
        )
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc))
    except LLMRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except LLMProviderUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_provider_unavailable_detail(),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="session.create_profile_review_session", logger=logger)


@router.get(
    "/{session_id}",
    response_model=SessionStateResponse,
    status_code=status.HTTP_200_OK,
)
async def get_session(
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
) -> SessionStateResponse:
    try:
        return await get_session_state(session_id, db, user_id=user.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="session.get_session", logger=logger)


@router.post(
    "/{session_id}/analyze-gaps",
    response_model=GapAnalysisResponse,
    status_code=status.HTTP_200_OK,
)
async def analyze_session_gaps(
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    user: User = Depends(require_user),
) -> GapAnalysisResponse:
    try:
        return await analyze_gaps_for_session(session_id, db, provider, user_id=user.id)
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc))
    except LLMRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except LLMProviderUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_provider_unavailable_detail(),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LLM returned invalid JSON",
        )
    except Exception as exc:
        raise internal_server_error(exc, where="session.analyze_session_gaps", logger=logger)


@router.post(
    "/{session_id}/merge-proposal",
    response_model=MergeProposalResponse,
    status_code=status.HTTP_200_OK,
)
async def post_merge_proposal(
    session_id: uuid.UUID,
    body: MergeProposalRequest,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    user: User = Depends(require_user),
) -> MergeProposalResponse:
    """ADR-099 cl. 11 — "Zusammenführen" for a dispute of this review: one
    verified model call, nothing written (commit = message outcome
    ``merge_confirm``)."""
    try:
        p = await review_merge_proposal(
            session_id, body.conflict_id, db, provider, user_id=user.id,
            choice=body.choice.as_prompt_choice() if body.choice else None,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="session.merge_proposal", logger=logger)
    return MergeProposalResponse.from_proposal(p)


@router.post(
    "/{session_id}/other-facts",
    response_model=OtherFactsResponse,
    status_code=status.HTTP_200_OK,
)
async def post_other_facts(
    session_id: uuid.UUID,
    body: OtherFactsRequest,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    user: User = Depends(require_user),
) -> OtherFactsResponse:
    """TF-6 (ADR-099 cl. 11 am. 2026-12-23) — yes/no to the other facts a
    typed dispute reply carried. The facts are the session's held offer; the
    body carries none. Yes = the interview door writes them as the person's
    statement; no = dropped. No offer → 409 ``no_pending_facts``."""
    try:
        return await answer_other_facts(session_id, body.accept, db, provider, user_id=user.id)
    except NoPendingFacts:
        # Before the LookupError arm (it is one).
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"error_code": "no_pending_facts"}
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ReconcileFailedError:
        # R2-13 — nothing was committed; the offer stays, the same yes can be resent.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=answer_not_saved_detail(),
        )
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc))
    except LLMRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except LLMProviderUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_provider_unavailable_detail(),
        )
    except Exception as exc:
        raise internal_server_error(exc, where="session.post_other_facts", logger=logger)


@router.post(
    "/{session_id}/take-back-no",
    response_model=TakeBackNoResponse,
    status_code=status.HTTP_200_OK,
)
async def post_take_back_no(
    session_id: uuid.UUID,
    body: TakeBackNoRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
) -> TakeBackNoResponse:
    """#890 — "Zurücknehmen" beside a requirement a click on "Trifft nicht zu"
    recorded. No model call; also after the interview ended."""
    try:
        return TakeBackNoResponse(
            **await take_back_closed_no(session_id, body.concept, db, user_id=user.id)
        )
    except NothingToTakeBack:
        # Before the LookupError arm (it is one).
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="nothing_to_take_back")
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="session.post_take_back_no", logger=logger)


@router.post(
    "/{session_id}/message",
    response_model=SessionMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def post_message(
    session_id: uuid.UUID,
    body: SessionMessageRequest,
    db: AsyncSession = Depends(get_db),
    provider: LLMProvider = Depends(_get_provider),
    user: User = Depends(require_user),
) -> SessionMessageResponse:
    if not body.message.strip() and body.outcome is None and body.closed_answer is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="message must not be empty",
        )
    try:
        return await send_message(
            session_id, body.message.strip(), db, provider, user_id=user.id,
            outcome=body.outcome, merged_text=body.merged_text,
            no_figure=body.no_figure,
            closed_answer=body.closed_answer, question=body.question,
        )
    except QuestionChanged:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="question_changed")
    except (ClosedAnswerNotOffered, ClosedAnswerTakesNoText) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="closed_answer_not_offered" if isinstance(exc, ClosedAnswerNotOffered)
            else "closed_answer_takes_no_text",
        )
    except NoFigureNotOffered:
        # #856 RULING M-5a — the switch belongs under a gap question only.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="no_figure_not_offered"
        )
    except AnswerIsOfferedOpening:
        # WP-Q4 (g) — an offered bridge opening sent unchanged; nothing was
        # appended or saved. Before the ValueError arm (it is one).
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=answer_is_opening_detail(),
        )
    except OutcomeRequired:
        # ADR-099 cl. 11 — the one follow-up on this dispute is spent.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="outcome_required")
    except OutcomeNotOffered:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="outcome_not_offered"
        )
    except ReconcileFailedError:
        # R2-13 — "not saved" is distinct from "changed nothing": the turn
        # raised before its single commit, so nothing persisted and no
        # follow-up was generated. 503 = retry the same message.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=answer_not_saved_detail(),
        )
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc))
    except LLMRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except LLMProviderUnavailableError:
        # #256 — a provider outage (5xx, or the OpenRouter/Requesty malformed-
        # 200 quirk) mid-turn. The turn is atomic (single commit per turn,
        # #179) and this is raised before that commit, so nothing was
        # persisted — the same message can be resent unchanged.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_provider_unavailable_detail(),
        )
    except LLMTruncatedError as exc:
        # #179: the turn is atomic (single commit after question generation), so a
        # truncated question rolled the whole turn back — honest + retryable.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"{exc} The turn was not saved — resend the same message to retry.",
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except LLMResponseParseError:
        # GB-28 step 1 (WP-V) — an unreadable model reply (e.g. the question
        # writer's second JSON object) is a ValueError subclass and used to fall
        # into the 409 arm below, unlogged. The turn commits once, after its
        # question is written, so nothing was saved: same answer as a failed
        # merge, and one log line (session + class, never the answer).
        logger.warning(
            "session message %s: turn not saved (LLMResponseParseError: unreadable reply)",
            session_id,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=answer_not_saved_detail(),
        )
    except json.JSONDecodeError:
        # Before the ValueError arm (JSONDecodeError is one); it was unreachable.
        logger.warning("session message %s: turn not saved (JSONDecodeError)", session_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LLM returned invalid JSON",
        )
    except ValueError as exc:
        logger.warning(
            "session message %s: refused with 409 (%s)", session_id, type(exc).__name__
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        raise internal_server_error(exc, where="session.post_message", logger=logger)

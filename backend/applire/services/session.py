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

"""
Session service — orchestrates the interview state machine across REST calls.

Turn 1  (POST /api/session):
    resolve mode (auto-detect or override) → check for existing active session (idempotent)
    → [lazy gap analysis for MODE A] → GapDetector → QuestionGenerator → persist state

Turn N  (POST /api/session/{id}/message):
    load state → done-signal check (pre-LLM) → hard-ceiling check
    → ResponseParser → ProfileUpdater → persist profile
    → if gaps remain AND under ceiling: QuestionGenerator → next question
    → else: mark complete with reason

GET /api/session/{id}:
    load session → return SessionStateResponse for agent recovery / pause-resume
"""

import contextvars
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from applire.config import settings
from applire.constants import (
    INTERVIEW_MAX_QUESTIONS_PER_GAP,
    INTERVIEW_SESSION_TTL_DAYS as _SESSION_TTL_DAYS,
    INTERVIEW_TARGET_MIN_GUIDED,
    INTERVIEW_TARGET_MIN_TARGETED,
    MODE_B_COMPLETENESS_THRESHOLD,
)
from applire.exceptions import AnswerIsOfferedOpening, ReconcileFailedError
from applire.models.gap import GapAnalysis
from applire.models.job import JobAnalysis
from applire.utils.language_detection import resolve_jd_language
from applire.models.profile import MasterProfile
from applire.models.session import InterviewSession
from applire.models.user_settings import UserSettings
from applire.services.owner_resolution import owned_row, resolve_user_id
from applire.providers.llm.base import LLMProvider
# #480 PR 7 — `EnrichmentRecord`, `ProfileMetadata` and `record_denials` are no
# longer imported here: the interview's last three hand-rolled vault writes (the
# skill confirmation, the probe flag, the denial escalation) are typed acts
# through `commit_ops` now, and the trail is invariant 3's, not this module's.
from applire.schemas.profile import MasterProfileData, MasterProfileResponse, render_localized_confirmation
from applire.schemas.session import (
    ClosedAnswerRecorded,
    ClusterCoverage,
    ConfirmationPrompt,
    ConflictSummary,
    CurrentConflict,
    InterpretedAnswer,
    OtherFactsResponse,
    InterviewState,
    QuestionPosition,
    ReviewItem,
    SavedNames,
    SessionCreateRequest,
    SessionCreateResponse,
    NoFigureRecorded,
    SessionMessageResponse,
    SessionStateResponse,
)
from applire.services import gap_coverage
from applire.services.ats_audit import _norm as ats_norm
from applire.services.ats_audit import surface_present
from applire.services.gap import analyze_gaps, has_clustering_input
from applire.services.gap_coverage import AnswerScope
from applire.services.interview import no_example as no_example_follow_up
from applire.services.interview import refusal_reask
from applire.services.profile.reconcile import no_figure as no_figure_items
from applire.services.interview import closed_answer_undo, closed_answers
from applire.services.interview.budget import answered_question_count, derive_hard_ceiling
from applire.services.interview.question_position import (
    bound_position,
    positions_written,
    written_entity_ids,
)
from applire.services.interview.signals import is_termination_signal
from applire.services.choice_grounding import (
    answer_is_offered_opening,
    choice_presentation,
    is_bare_completion,
    cut_opening_text,
    offered_choices_in_answer,
    strip_offered_opening,
)
from applire.services.interview.sufficiency import (
    _concept_matches_ledger_key,
    concept_is_required,
    is_interview_sufficient,
)
from applire.services.keyword_ledger import (
    assert_claimable_backed,
    upgrade_ledger_for_concepts,
)
from applire.services.interview.scope_question import (
    KIND_ASKED_STATE_KEY,
    is_fact_built_cluster,
    is_leadership_kind_cluster,
    is_scope_cluster,
    kind_entry_key,
    plan_leadership_kind,
    queue_size_bullet_asks,
    size_bullet_decision,
    bullet_replace_decision,
    queue_bullet_replace_asks,
    queue_closed_reask,
    is_size_bullet_cluster,
    keep_reask_next,
    is_bullet_replace_cluster,
)
from applire.services.interview_graph import (
    _NUMBER_DECIDES_FIELDS,
    build_confirmation_clusters,
    build_conflict_clusters,
    build_gate_clusters,
    filter_answered_concepts,
    gap_detector,
    gap_detector_mode_b,
    gap_display_label,
    interpret_conflict_answer,
    outcome_of_choice,
    interpret_gate_answer,
    is_confirmation_cluster,
    is_conflict_cluster,
    is_gate_cluster,
    question_generator_with_profile,
)
from applire.services.profile.reconcile.interview_bridge import (
    reconcile_interview_turn,
)
from applire.content_log import content_logger
from applire.content_log import label

logger = logging.getLogger(__name__)
clog = content_logger(__name__)


# ---------------------------------------------------------------------------
# UI language resolver
# ---------------------------------------------------------------------------


async def get_ui_language(db: AsyncSession, *, user_id: uuid.UUID | None = None) -> str:
    """Resolve the user's UI language for conversational LLM output (ADR-038).

    Reads the CE stub user's settings; returns 'en' when no explicit choice
    exists (``ui_language`` is nullable since the 2026-08-01 amendment — NULL
    means the user never chose). Single seam for the future multi-user (OIDC)
    lookup. Job-scoped conversation should use ``get_conversation_language``
    instead, which adds the JD-language fallback.

    ADR-092 / D-10: the CALLER's settings row (``UNIQUE(user_id)``).
    """
    uid = resolve_user_id(user_id, site="session.get_ui_language")
    result = await db.execute(
        select(UserSettings).where(UserSettings.user_id == uid)
    )
    row = result.scalar_one_or_none()
    return (row.ui_language if row else None) or "en"


async def get_conversation_language(
    db: AsyncSession, job_id: uuid.UUID | str | None = None,
    *,
    user_id: uuid.UUID | None = None,
) -> str:
    """Resolve the language for job-scoped conversational output.

    ADR-038 amendment 2026-08-01 (#400/#313): an explicitly chosen
    ``ui_language`` always wins; without one (no settings row, or a row
    auto-created by an unrelated settings write — ``ui_language`` NULL), a
    job-scoped conversation follows the language the JD is written in, the
    language the user is demonstrably operating in on a headless/agent-channel
    journey. 'en' remains the last-resort default only when there is no job
    to route on.
    """
    uid = resolve_user_id(user_id, site="session.get_conversation_language")
    result = await db.execute(
        select(UserSettings).where(UserSettings.user_id == uid)
    )
    row = result.scalar_one_or_none()
    if row is not None and row.ui_language:
        return row.ui_language
    if isinstance(job_id, str):
        # Interview state JSONB stores job_id as a string.
        try:
            job_id = uuid.UUID(job_id)
        except ValueError:
            job_id = None
    if job_id is not None:
        job_result = await db.execute(
            select(JobAnalysis).where(JobAnalysis.id == job_id)
        )
        job = job_result.scalar_one_or_none()
        if job is not None:
            return resolve_jd_language(job)
    return "en"


def _profile_source_text(profile: dict | None) -> str:
    """The profile text that came from the candidate's own source documents:
    role titles, employers' bullets, education and project text — never the
    summary (extraction writes it in BOTH languages) and never skill names
    (posting terms read as English)."""
    p = profile or {}
    parts: list[str] = []
    for w in p.get("work_experience") or []:
        if isinstance(w, dict):
            parts.append(str(w.get("role") or ""))
            parts.extend(str(x) for x in (w.get("responsibilities") or []) if x)
            parts.extend(str(x) for x in (w.get("achievements") or []) if x)
    for e in p.get("education") or []:
        if isinstance(e, dict):
            parts.extend(str(e.get(k) or "") for k in ("degree", "field_of_study", "description"))
            parts.extend(str(x) for x in (e.get("bullets") or []) if x)
    for pr in p.get("projects") or []:
        if isinstance(pr, dict):
            parts.append(str(pr.get("description") or ""))
    return " ".join(x for x in parts if x.strip())


async def get_profile_conversation_language(
    db: AsyncSession, profile: dict | None, *, user_id: uuid.UUID | None = None
) -> str:
    """787:46 (Hazelnut build 4, founder ruling E-12 2026-10-22) — the language
    of a PROFILE-scoped conversation (Mode C enrichment): an explicitly chosen
    ``ui_language`` wins; without one, the language the profile's source
    documents are written in (``detect_language`` — the shared fact, ADR-066);
    'en' only when the profile carries no source text at all. The profile-wide
    sibling of :func:`get_conversation_language` (Mode C has no JD to route on).
    """
    uid = resolve_user_id(user_id, site="session.get_profile_conversation_language")
    row = (
        await db.execute(select(UserSettings).where(UserSettings.user_id == uid))
    ).scalar_one_or_none()
    if row is not None and row.ui_language:
        return row.ui_language
    text = _profile_source_text(profile)
    if not text.strip():
        return "en"
    from applire.utils.language_detection import detect_language

    return detect_language(text)


# ---------------------------------------------------------------------------
# US163 — deferred integrity gate injection (ADR-041 amended)
# ---------------------------------------------------------------------------


def _account_name(profile_record: MasterProfile | None) -> str | None:
    if profile_record is None:
        return None
    return ((profile_record.profile_json or {}).get("personal_info") or {}).get("name")


async def _pending_gate_clusters(
    db: AsyncSession, lang: str, account_name: str | None, *, user_id: uuid.UUID | None = None
) -> tuple[list[str], dict, dict]:
    """Build gate-first pseudo-clusters for every open parked gate (US167).

    Returns the GapDetector-shaped ``(ids, categories, clusters_by_id)`` so the
    caller can prepend the gate ids ahead of the JD gaps, mandatory and
    job-irrelevant. Empty when nothing is parked — the no-gate path is unchanged.
    """
    user_id = resolve_user_id(user_id, site="session._pending_gate_clusters")
    from applire.services.profile import list_open_gates  # lazy: avoid import cycle

    records = await list_open_gates(db, user_id=user_id)
    if not records:
        return [], {}, {}
    inputs = [
        {
            "upload_id": r.id,
            "gate": r.gate_status,
            "account_name": account_name,
            "cv_name": ((r.staged_extraction or {}).get("personal_info") or {}).get("name"),
        }
        for r in records
    ]
    return build_gate_clusters(inputs, lang)


def _gate_entry(state: InterviewState, cluster_id: str) -> dict | None:
    """The stored gate descriptor for a critical-gaps entry, or None if not a gate."""
    if not is_gate_cluster(cluster_id):
        return None
    return (state.get("gate_clusters") or {}).get(cluster_id)


async def _resolve_gate(
    db: AsyncSession, upload_id: str, action: str, provider: LLMProvider
) -> None:
    """Apply the user's gate decision, tolerating an already-resolved upload.

    The merge reconciles the parked extraction into the master profile via the
    ADR-046 engine, so the interview's provider is threaded through (rather than
    the global factory) — that keeps the merge on the same LLM the session uses
    and makes the path injectable in tests.
    """
    from applire.services.profile import (  # lazy: avoid import cycle
        StagedExtractionAlreadyResolved,
        StagedExtractionNotFound,
        resolve_staged_extraction,
    )

    try:
        await resolve_staged_extraction(
            db, uuid.UUID(upload_id), action=action, provider=provider
        )
    except (StagedExtractionAlreadyResolved, StagedExtractionNotFound):
        # Idempotent on resume / TTL eviction — the gate is no longer open, so
        # there is nothing to apply; advancing past it is the correct behaviour.
        pass


async def _ask_or_complete_at(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    next_index: int,
    lang: str,
) -> SessionMessageResponse:
    """Position the session at ``next_index`` and emit its question (gate-aware)
    or complete when no gaps remain. Used after a gate is resolved."""
    skipped = closed_answer_undo.not_asked(state)
    next_index = _next_valid_index(state["critical_gaps"], next_index, skipped)
    state["current_gap_index"] = next_index
    gaps_remaining = _count_remaining(state["critical_gaps"], next_index, skipped)

    profile_record = await _load_profile(state["profile_id"], db)
    if gaps_remaining <= 0:
        return await _complete_session(record, state, db, "gaps_resolved", provider, profile_record)

    next_gap = state["critical_gaps"][next_index]
    gate_entry = _gate_entry(state, next_gap)
    conflict_entry = _conflict_entry(state, next_gap)
    confirmation_entry = _confirmation_entry(state, next_gap)
    if gate_entry is not None:
        next_question = gate_entry["question"]
        next_choices = gate_entry["choices"]
    elif conflict_entry is not None:
        next_question = conflict_entry["question"]
        next_choices = conflict_entry["choices"]
    elif confirmation_entry is not None:
        next_question = confirmation_entry["question"]
        next_choices = confirmation_entry["choices"]
    else:
        next_category = (state.get("gap_categories") or {}).get(next_gap)
        job_context = (
            await _load_job_context(state["job_id"], db, user_id=record.user_id)
            if state.get("mode") == "guided"
            else None
        )
        q_data = await _cluster_question(
            state, profile_record.profile_json, provider, db,
            user_id=record.user_id,
            session_id=str(record.id),
            gap_category=next_category, job_context=job_context, lang=lang,
        )
        next_question = q_data["question"]
        next_choices = q_data["choices"]

    state["current_question"] = next_question
    state["current_choices"] = next_choices
    state["messages"].append({"role": "assistant", "content": next_question})
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return SessionMessageResponse(
        complete=False,
        question=next_question,
        gaps_remaining=gaps_remaining,
        choices=next_choices,
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
        review_section=_review_item_section(state, _current_gap_id(state)),
        review_item=_review_item(state, _current_gap_id(state)),
    )


async def _handle_gate_answer(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    current_idx: int,
    gate_entry: dict,
    message: str,
) -> SessionMessageResponse:
    """Resolve a deferred Tier-1 gate from the user's answer (US163).

    A clear yes/no merges or discards the parked upload and advances; an unclear
    answer re-asks the same blocking question (safe default: never auto-merge).
    """
    decision = interpret_gate_answer(message)

    if decision == "unclear":
        question = gate_entry["question"]
        choices = gate_entry["choices"]
        state["current_question"] = question
        state["current_choices"] = choices
        state["messages"].append({"role": "assistant", "content": question})
        record.state = state
        record.updated_at = datetime.now(timezone.utc)
        await db.commit()
        gaps_remaining = _count_remaining(
            state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
        )
        return SessionMessageResponse(
            complete=False, question=question, gaps_remaining=gaps_remaining, choices=choices,
            current_gap_id=_current_gap_id(state),
            addressed_gap_ids=list(state.get("addressed_gaps", [])),
        )

    action = "merge" if decision == "merge" else "discard"
    await _resolve_gate(db, gate_entry["upload_id"], action, provider)

    current_gap = state["critical_gaps"][current_idx]
    state["addressed_gaps"] = state.get("addressed_gaps", []) + [current_gap]
    state["questions_asked"] = state.get("questions_asked", 0) + 1
    record.questions_asked = state["questions_asked"]

    lang = await get_conversation_language(
        db, job_id=state.get("job_id"), user_id=record.user_id
    )
    return await _ask_or_complete_at(record, state, db, provider, current_idx + 1, lang)


# ---------------------------------------------------------------------------
# US165 — standalone profile-review interview (no JD): conflict resolution
# ---------------------------------------------------------------------------


def _conflict_entry(state: InterviewState, cluster_id: str) -> dict | None:
    """The stored conflict descriptor for a critical-gaps entry, or None."""
    if not is_conflict_cluster(cluster_id):
        return None
    return (state.get("conflict_clusters") or {}).get(cluster_id)


class OutcomeRequired(ValueError):
    """ADR-099 cl. 11 — the one follow-up on this dispute is spent; only a
    structured outcome answers it now (409 ``outcome_required``)."""

    def __init__(self) -> None:
        super().__init__("outcome_required")


class OutcomeNotOffered(ValueError):
    """An outcome this dispute does not offer, or one sent while the current
    item is not a dispute (422 ``outcome_not_offered``)."""

    def __init__(self) -> None:
        super().__init__("outcome_not_offered")


def _conflict_outcomes(entry: dict) -> tuple[str, list[str]]:
    from applire.services.profile.decisions import conflict_shape

    return conflict_shape(entry.get("section"), entry.get("field"), entry.get("entity_id"))


def _current_conflict(state: InterviewState) -> CurrentConflict | None:
    """The dispute the review asks about now, or None."""
    if state.get("entry") != "profile_review":
        return None
    idx = state.get("current_gap_index", 0)
    gaps = state.get("critical_gaps") or []
    if not (0 <= idx < len(gaps)):
        return None
    entry = _conflict_entry(state, gaps[idx])
    if entry is None:
        return None
    shape, outcomes = _conflict_outcomes(entry)
    return CurrentConflict(
        conflict_id=entry["conflict_id"],
        shape=shape,  # type: ignore[arg-type]
        outcomes=outcomes,
        entity_label=entry.get("entity_label"),
        section=entry.get("section"),
        field=entry.get("field"),
        existing_value_display=entry.get("existing_value_display"),
        incoming_value_display=entry.get("incoming_value_display"),
        incoming_source=entry.get("source"),
        existing_language=(entry.get("languages") or {}).get("existing"),
        incoming_language=(entry.get("languages") or {}).get("incoming"),
    )


def _review_item(state: InterviewState, cluster_id: str | None) -> ReviewItem | None:
    """ADR-111 — which code-built question the review asks now, for a reader that
    renders it in its own form; only the kinds that have one."""
    from applire.services.profile import language_hint

    entry = _confirmation_entry(state, cluster_id) if cluster_id else None
    if entry is None or not language_hint.is_code_built(entry):
        return None
    context = entry.get("context") or {}
    return ReviewItem(
        kind=language_hint.KIND,
        entry_label=context.get("entry_label"),
        start_date=context.get("start_date"),
        end_date=context.get("end_date"),
        option_keys=list(entry.get("option_keys") or []),
    )


def _follow_up_used(state: InterviewState) -> bool:
    current = _current_conflict(state)
    if current is None:
        return False
    return current.conflict_id in (state.get("conflict_follow_ups") or [])


def _review_item_section(state: InterviewState, cluster_id: str | None) -> str | None:
    """R2-8 (7) (Hazelnut build 4, WP-V) — the vault section of the profile-review
    item ``cluster_id`` names: a conflict's own ``section``, a confirmation's
    ``context.section``; None for anything else. A FACT read off the stored
    descriptor, so the review drawer offers "two separate roles — keep both"
    only on a role entry, also when it was opened without a Health issue."""
    if not cluster_id:
        return None
    conflict = _conflict_entry(state, cluster_id)
    if conflict is not None:
        return conflict.get("section") or None
    confirmation = _confirmation_entry(state, cluster_id)
    if confirmation is not None:
        return (confirmation.get("context") or {}).get("section") or None
    return None


def _confirmation_entry(state: InterviewState, cluster_id: str) -> dict | None:
    """The stored confirmation descriptor for a critical-gaps entry, or None.

    E037 PQ #4 — an N-option import ambiguity surfaced in the profile-review
    interview (question + per-option buttons), distinct from a 2-value conflict.
    """
    if not is_confirmation_cluster(cluster_id):
        return None
    return (state.get("confirmation_clusters") or {}).get(cluster_id)


from applire.services.profile.reconcile import denial_check as _denial_check  # noqa: E402


def _is_denial_check(entry: dict) -> bool:
    """GB-22 family 9, built by code (MD-4: the option keys prove it)."""
    return (
        ((entry or {}).get("context") or {}).get("kind") == _denial_check.KIND
        and _denial_check.is_code_built(entry or {})
    )


def _names_no_closed_option(entry: dict, chosen: str) -> bool:
    """A question whose buttons alone answer it (GB-22 family 9, ADR-111 family 10),
    answered with something else."""
    from applire.services.profile import language_hint

    if language_hint.is_code_built(entry):
        return language_hint.chosen_level(entry, chosen) is None
    return _is_denial_check(entry) and (
        resolve_option_key(entry, chosen) not in _denial_check.OPTION_KEYS
    )


def _denial_check_spends_reask(entry: dict) -> bool:
    """True once a denial check was re-asked already (the second non-button
    answer leaves it open); marks the entry re-asked otherwise. Only family 9
    has the one-re-ask bound; every other family keeps #730's re-ask."""
    from applire.services.profile import language_hint

    if (
        not _is_denial_check(entry) and not language_hint.is_code_built(entry)
        and not _entity_answer.is_entity_ask(entry)
    ):
        return False
    if entry.get("reasked"):
        return True
    entry["reasked"] = True
    return False


async def _resolve_confirmation_safely(
    db: AsyncSession,
    confirmation_id: str,
    chosen_option: str,
    *,
    user_id: uuid.UUID | None = None,
) -> None:
    """Record the user's confirmation choice, tolerating an already-resolved one.

    ``user_id`` is the session row's owner (MD-24 (2)): the agent door's
    profile review (ruling A-1) reached this with no explicit owner and fell
    back to the implicit one, which the door ratchet refuses.
    """
    from applire.services.profile import resolve_confirmation  # lazy: avoid cycle

    try:
        await resolve_confirmation(confirmation_id, chosen_option, db, user_id=user_id, written=True)
    except LookupError:
        # Idempotent on resume: the confirmation is already gone from pending, so
        # advancing past it is correct.
        pass


async def answer_parked_confirmation(
    confirmation_id: str, chosen: str, db: AsyncSession, *, user_id: uuid.UUID
) -> MasterProfileResponse:
    """The profile page's door: the same write as in the review, then the close.

    Raises ``LookupError`` (no such open question) and ``ConfirmationAnswerUnmatched``
    (nothing written, the question stays open)."""
    from applire.services.profile import _get_latest, resolve_confirmation  # lazy: avoid cycle

    profile_record = await _get_latest(db, user_id)
    entry = next(
        (c for c in (await _open_confirmations(profile_record) if profile_record else [])
         if c["confirmation_id"] == confirmation_id), None,
    )
    if entry is None:
        raise LookupError(f"Confirmation '{confirmation_id}' not found")
    context = entry.get("context") or {}
    if context.get("incoming_skill") or _entity_answer.is_entity_ask(entry):
        await _apply_interview_confirmation(
            db, profile_record, context, chosen, session_id=f"profile-page:{confirmation_id}",
            option_key=resolve_option_key(entry, chosen),
            keyed=bool(entry.get("option_keys")), pending_conf=entry,
        )
    return await resolve_confirmation(confirmation_id, chosen, db, user_id=user_id, written=True)


async def _merge_placement_answer(
    db: AsyncSession,
    record: InterviewSession,
    state: InterviewState,
    provider: LLMProvider,
    confirmation: dict,
    chosen: str,
    lang: str,
) -> bool | None:
    """MD-SG15 — the person answered the merge's "which employer was that?" card.

    The merge re-reads the turn the ask came from (the person's own words,
    ``context.placement_turn``) with the reply attached as ``placement``, so a
    named employer gets the clause's facts and a reply naming none writes no
    bullet for it (prompt rule 3). Which of the two the reply is, is the
    merge's reading (ADR-062 cl. 1). The reply itself is recorded by the
    resolve that follows (``apply._apply_resolve_confirmation``) and every later
    merge reads it as ``earlier_placements``.

    Returns None when ``confirmation`` is no placement ask with its turn (the
    caller's other branches apply), else whether the merge wrote anything. A
    merge that could not be read raises ``ReconcileFailedError`` BEFORE the
    resolve: nothing was saved and the question stays open (R2-13).
    """
    from applire.services.profile.reconcile import placement as _placement

    statement = _placement.statement_of(confirmation)
    turn = _placement.turn_of(confirmation) if statement else None
    if turn is None:
        return None
    profile_record = await _load_profile(state["profile_id"], db)
    merged = await reconcile_interview_turn(
        db,
        profile_record=profile_record,
        gap="",
        question=str(turn.get("question") or ""),
        answer=turn["answer"],
        provider=provider,
        session_id=str(record.id),
        lang=lang,
        placement=_placement.placement_of(statement, chosen),
    )
    return bool(merged.changes)


async def _handle_confirmation_answer(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    current_idx: int,
    confirmation_entry: dict,
    message: str,
) -> SessionMessageResponse:
    """Resolve a pending import-time confirmation from the user's choice (E037 PQ #4).

    Deterministic (no LLM): the user picks one of the engine's options. Any
    non-empty answer records the choice and advances; an empty answer re-asks the
    same question + options (never guess an identity judgement)."""
    options = confirmation_entry.get("options") or confirmation_entry.get("choices") or []
    chosen = (message or "").strip()

    if not chosen:
        question = confirmation_entry["question"]
        state["current_question"] = question
        state["current_choices"] = options
        state["messages"].append({"role": "assistant", "content": question})
        record.state = state
        record.updated_at = datetime.now(timezone.utc)
        await db.commit()
        gaps_remaining = _count_remaining(
            state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
        )
        return SessionMessageResponse(
            complete=False, question=question, gaps_remaining=gaps_remaining, choices=options,
            current_gap_id=_current_gap_id(state),
            addressed_gap_ids=list(state.get("addressed_gaps", [])),
            review_section=_review_item_section(state, _current_gap_id(state)),
            review_item=_review_item(state, _current_gap_id(state)),
        )

    # Adversarial finding (2026-09-09, WP-adv-vault) — founder ruling V-5's
    # resolution turn was wired into `_handle_interview_confirmation_answer`
    # only (a confirmation raised and answered WITHIN the same interview
    # turn). This handler is the OTHER, and more common, resolution route: the
    # standalone profile-review interview (US165) that #686's "Decide now" CTA
    # opens, which is where an engagement confirmation raised by
    # `submit_testimony`, `submit_claims` or a CV import is actually answered
    # — those doors never resolve their own asks in-session. Before this fix,
    # `_resolve_confirmation_safely` below (`profile.resolve_confirmation`) was
    # the ONLY thing that ran: it marks the park resolved and receipts the
    # candidate's raw text, but it is bookkeeping by design
    # (`_apply_resolve_confirmation`'s own docstring) — it never rebuilds the
    # parked op, so the station/project/volunteering V-5's own ADR text
    # describes as "gone" stayed gone on this route, whichever family or door
    # raised it. `context`/`option_keys` reach `confirmation_entry` now
    # (`_open_confirmations` / `build_confirmation_clusters`, fixed alongside
    # this), so the same deterministic turn V-5 built can run here too.
    context = confirmation_entry.get("context") or {}
    if _names_no_closed_option(confirmation_entry, chosen):
        # GB-22 (closed-forms rule) — neither button: re-asked once; a second
        # such answer leaves the question open (the resolve writes nothing for
        # it) and the review moves on.
        if not _denial_check_spends_reask(confirmation_entry):
            review_lang = await get_conversation_language(
                db, job_id=state.get("job_id"), user_id=record.user_id
            )
            review_q, review_options = render_confirmation(confirmation_entry, review_lang)
            return await _re_ask_unmatched_confirmation(
                record, state, db, current_idx, confirmation_entry,
                review_q, review_options, review_lang,
            )
    review_merge_lang = await get_conversation_language(
        db, job_id=state.get("job_id"), user_id=record.user_id
    )
    left_open = False
    if await _merge_placement_answer(
        db, record, state, provider, confirmation_entry, chosen, review_merge_lang
    ) is not None:
        pass  # MD-SG15 — the placement ask's reply was merged; the resolve records it.
    elif _entity_answer.is_entity_ask(confirmation_entry):
        profile_record = await _load_profile(state["profile_id"], db)
        try:
            await _apply_interview_confirmation(
                db, profile_record, context, chosen,
                session_id=str(record.id),
                option_key=resolve_option_key(confirmation_entry, chosen),
                keyed=bool(confirmation_entry.get("option_keys")),
                pending_conf=confirmation_entry,
            )
        except ConfirmationAnswerUnmatched as exc:
            if not _denial_check_spends_reask(confirmation_entry):
                review_q, review_options = render_confirmation(confirmation_entry, review_merge_lang)
                return await _re_ask_unmatched_confirmation(
                    record, state, db, current_idx, confirmation_entry,
                    review_q, review_options, review_merge_lang, not_saved=isinstance(exc, ConfirmationNotWritten),
                )
            left_open = True  # asked twice: it stays on the profile card
    elif context.get("incoming_skill") and resolve_skill_decision(
        confirmation_entry, chosen
    ) is not None:
        # Hazelnut build 3, WP-FR (delivery F12; closes #674's open line "a SKILL
        # confirmation answered on the standalone profile-review route resolves
        # nothing"). Daniel answered "Add 'SQL' as a separate skill" here and the
        # vault never gained SQL: the import's `_apply_upsert_skill` PARKS a
        # family-3 ask without writing the incoming skill, and this route only
        # ran the bookkeeping resolve below. The candidate's decision is now
        # applied by the SAME applier the in-turn door uses (ADR-066 — one
        # implementation; the dedupe waiver stays a call-path capability,
        # `UserConfirmedSkill`, ADR-063 cl. 1). `keep` writes nothing there.
        profile_record = await _load_profile(state["profile_id"], db)
        await _apply_interview_confirmation(
            db, profile_record, context, chosen,
            session_id=str(record.id),
            option_key=resolve_option_key(confirmation_entry, chosen),
            keyed=bool(confirmation_entry.get("option_keys")),
            pending_conf=confirmation_entry,
        )
    elif context.get("incoming_skill"):
        # #730 — an answer naming none of the options must not spend the park
        # here, or the candidate's "neither" is swallowed by the bookkeeping
        # resolve below and the ask is gone for good.
        logger.warning("profile-review confirmation: the answer names none of the options "
            "for the incoming skill — re-asking, park left open (#730)"
        )
        clog.debug(
            "profile-review confirmation: the answer names none of the options "
            "for incoming skill %r — re-asking, park left open (#730)",
            context.get("incoming_skill"),
        )
        return await _re_ask_unmatched_confirmation(
            record,
            state,
            db,
            current_idx,
            confirmation_entry,
            confirmation_entry["question"],
            options,
            await get_conversation_language(
        db, job_id=state.get("job_id"), user_id=record.user_id
    ),
        )

    if not left_open:
        await _resolve_confirmation_safely(
            db, confirmation_entry["confirmation_id"], chosen, user_id=record.user_id
        )

    current_gap = state["critical_gaps"][current_idx]
    state["addressed_gaps"] = state.get("addressed_gaps", []) + [current_gap]
    state["questions_asked"] = state.get("questions_asked", 0) + 1
    record.questions_asked = state["questions_asked"]

    lang = await get_conversation_language(
        db, job_id=state.get("job_id"), user_id=record.user_id
    )
    return await _ask_or_complete_at(record, state, db, provider, current_idx + 1, lang)


# ADR-066 — the ONE implementation of "which option did the candidate pick"
# moved to `reconcile/confirmations.py` on 2026-09-18 (#723), the module that
# WRITES the option keys, because the applier's family-4 resolution now reads
# them too. Re-exported here: these names are part of this module's surface for
# the interview doors and for `test_669_confirmation_option_keys.py`.
from applire.services.profile.reconcile.confirmations import (  # noqa: E402
    SKILL_OPTION_KEYS as _SKILL_OPTION_KEYS,
    match_skill_decision_text as match_skill_decision_text,
    render_answer_not_saved_hint as render_answer_not_saved_hint,
    render_unmatched_answer_hint as render_unmatched_answer_hint,
    resolve_entity_decision as resolve_entity_decision,
    resolve_option_key as resolve_option_key,
    resolve_skill_decision as resolve_skill_decision,
)


class ConfirmationAnswerUnmatched(Exception):
    """The answer to a skill-dedupe confirmation named none of its options
    (#730, ADR-063 amended 2026-09-20).

    Raised BEFORE any write, by the applier rather than the door, so a door that
    does not know about this case fails loudly instead of writing. The two doors
    that own the ask (`_handle_interview_confirmation_answer` and the standalone
    profile-review `_handle_confirmation_answer`) catch it and re-ask the same
    question — the empty-answer path's precedent, one step further: an answer
    that is not one of the options is not an answer.
    """


def _skill_confirmation_decision(
    chosen: str,
    option_key: str | None = None,
    *,
    keyed: bool = False,
    pending_conf: dict | None = None,
) -> str | None:
    """Map the user's answer to a skill-dedupe resolution (#187, #669, #730).

    ``option_key`` is the stable key of the option they picked
    (``resolve_option_key``). When present it decides outright — matching stops
    depending on language at all, which is the whole point of ADR-063's
    2026-09-05 amendment. ``keyed`` says the RECORD carries ``option_keys``: an
    answer that named none of them then resolves to ``None``, never to the
    substring matcher (ADR-063 amended 2026-09-20 — the options are the
    identity).

    **The English substring matcher survives only as the back-compat fallback**
    for confirmations persisted before #669 and for the ones the MODEL emits
    (which carry no keys by construction — ``engine._strip_adapter_only``). It
    is the defect the 2026-09-05 amendment names: a German rendering of *"Keep
    the existing skills"* contains neither "keep" nor "existing", so it fell to
    the ``distinct`` default and the vault GAINED a skill the candidate asked it
    to discard. Pinned in ``test_interview_confirmation_resolution.py``.

    **``None`` where this used to return ``"distinct"``** (#730, founder UAT
    2026-09-20). An unrecognised answer no longer writes: the refusal *"Please
    do not add it as a separate skill …"* matched branch 1 on the word it was
    rejecting, and the fallback wrote the skill for every answer the three
    branches missed. The caller re-asks; nothing reaches the vault.

    ``pending_conf`` (adversarial finding, Nougat UAT-fixes batch, 2026-09-20):
    when the caller can hand over the full record, this is a PURE delegation to
    ``confirmations.resolve_skill_decision`` — ADR-066's one implementation,
    computed fresh from the record instead of from the caller's already-derived
    ``option_key``/``keyed``, so a keyless record's answer is matched against
    its own rendered options (never substring-matched as raw free text) exactly
    as a keyed record's is matched against its keys. The bare
    ``option_key``/``keyed`` shape survives only for the tests that pin the
    back-compat matcher's behaviour directly, with no record to match against.
    """
    if pending_conf is not None:
        return resolve_skill_decision(pending_conf, chosen)
    if option_key in _SKILL_OPTION_KEYS:
        return option_key
    if keyed:
        return None
    return match_skill_decision_text(chosen)


from applire.services.profile.reconcile import entity_answer as _entity_answer  # noqa: E402


class ConfirmationNotWritten(ConfirmationAnswerUnmatched):
    """An offered answer that could not be written (ADR-063 am. 2026-12-25). Raised
    before any write: the question stays open and the person is told."""


async def _apply_engagement_confirmation(
    db: AsyncSession,
    profile_record: MasterProfile,
    pending_conf: dict,
    chosen: str,
    *,
    session_id: str,
) -> bool:
    """Write the entity the candidate just confirmed (founder ruling V-5).

    Symmetrical with `_apply_interview_confirmation`'s skill arm and built to
    the same precedent: the op batch is reconstructed from the confirmation's
    own `context["incoming"]` — the op the reconciler emitted, parked verbatim —
    and the candidate's answer travels as a CAPABILITY
    (`UserConfirmedEngagement`) rather than as an op field, so no schema the
    model can emit gains the power to waive the #177 near-dupe guard
    (ADR-063 clause 1).

    `"distinct"` creates the entry with the guard skipped; `"merge"` folds it
    into the id the builder recorded in `context["existing_ids"]` — an ID, never
    a rendered label, because #669 made the answer's identity
    language-independent and re-deriving it from prose would undo that.

    `pending_bullets` ride along as an `AddBullets` op against the same local
    ref, so they land on whichever entity results. That is what the carrier was
    written for in the first place; it just never had a reader.

    Returns whether anything was applied; raises ``ConfirmationAnswerUnmatched``,
    before any write, when the answer is none of the offered options.
    `grounding=None`: the candidate
    answering their own question is a direct act (§7.4). **Flush, not commit** —
    the caller owns the transaction.
    """
    context = pending_conf.get("context") or {}
    section = context.get("section")
    incoming = context.get("incoming")
    if not _entity_answer.is_entity_ask(pending_conf):
        return False
    option_key = resolve_entity_decision(pending_conf, chosen)
    if option_key is None:
        raise ConfirmationAnswerUnmatched(section)

    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.apply import UserConfirmedEngagement
    from applire.services.profile.reconcile import ops as _ops

    op_cls = _entity_answer.EXECUTORS[section].op_cls
    carried = context.get("pending_bullets") or {}
    if not isinstance(carried, dict):
        carried = {}
    payload = {k: v for k, v in incoming.items() if k != "op"}
    if section in _entity_answer.REF_SECTIONS:
        payload["ref"] = str(payload.get("ref") or "confirmed-1")
    elif section == "education":  # one list, no split; the op carries it itself
        payload["bullets"] = [
            *(payload.get("bullets") or []),
            *(b for f in ("responsibilities", "achievements") for b in carried.get(f) or []),
        ]
    try:
        entity_op = op_cls(**payload)
    except Exception:  # noqa: BLE001 — a parked op from an older release
        logger.warning(
            "interview: could not rebuild the parked %s op from a confirmation "
            "context; the answer cannot be applied deterministically", label(section),
        )
        return False

    decision, target_id = "merge" if _entity_answer.is_merge(option_key) else "distinct", None
    if decision == "merge":
        determined, target_id = _entity_answer.merge_target(
            context, option_key, MasterProfileData.model_validate(profile_record.profile_json)
        )
        if not determined:
            logger.warning(
                "interview: a merge answer over several listed %s entries names none of "
                "them; not applied, the question stays open", label(section),
            )
            return False
    ref = _entity_answer.waiver_ref(entity_op)

    batch: list = [entity_op]
    if section in _entity_answer.REF_SECTIONS and any(carried.values()):
        batch.append(
            _ops.AddBullets(
                target=ref,
                responsibilities=list(carried.get("responsibilities") or []),
                achievements=list(carried.get("achievements") or []),
                technologies=list(carried.get("technologies") or []),
            )
        )

    await commit_ops(
        db,
        batch,
        CommitProvenance(
            source="interview",
            intake="interview_confirmation",
            session_id=session_id,
            actor="candidate",
        ),
        record=profile_record,
        grounding=None,
        snapshot=None,
        embedding_provider=None,
        user_confirmed_engagement=UserConfirmedEngagement(
            ref=ref, decision=decision, target_id=target_id
        ),
    )
    return True


async def _apply_interview_confirmation(
    db: AsyncSession,
    profile_record: MasterProfile,
    context: dict,
    chosen: str,
    *,
    session_id: str,
    option_key: str | None = None,
    keyed: bool = False,
    pending_conf: dict | None = None,
) -> bool:
    """Apply a resolved interview-turn skill confirmation to the profile (#187).

    Returns whether anything was applied — ``False`` when there is nothing to
    apply deterministically (a non-skill confirmation, or "keep the existing
    skills"). The caller advances the interview either way, which is what closes
    the loop.

    Raises :class:`ConfirmationAnswerUnmatched` — before any write — when the
    answer names none of the confirmation's options (#730, ADR-063 amended
    2026-09-20). ``keyed`` is whether the record carries ``option_keys`` and is
    what distinguishes "this answer is not one of the options" from "this record
    predates #669 and only the substring matcher can read it".

    ``pending_conf`` (adversarial finding, Nougat UAT-fixes batch, 2026-09-20):
    the full parked record, handed through so a KEYLESS record's decision is
    resolved against its own rendered options (ADR-063's identity rule, applied
    without keys) instead of substring-matching the candidate's raw free-text
    answer — the gap that let a refusal quoting a rejected option's own word
    ("do not add it as a **separate** skill") still write the skill.

    ADR-063 (#480 PR 7) — **the family-list correction.** The design listed this
    function among the metadata writers; code contact says otherwise. Its
    metadata half (clearing the parked ask) already routes through
    ``ResolveConfirmation`` since PR 5, and what was left here is not a metadata
    write at all: it is a ``skills[]`` upsert that called ``_apply_upsert_skill``
    directly and assigned ``profile_json`` by hand — no trail, no completeness
    recompute, no persisted-denial floor, no deterministic skill enrichment. It
    is therefore routed as an ordinary ``UpsertSkill`` through the committer.

    **The dedupe bypass is a CALL-PATH capability, not an op field.** Skill
    dedupe is the reported vector: the candidate has ANSWERED the question
    ``_apply_upsert_skill``'s stateless containment guard would ask, so
    re-running it re-asks the identical question forever (the #187 loop). The
    waiver travels as ``UserConfirmedSkill(name, decision)`` on ``commit_ops``,
    keyed to the one skill the candidate answered about. Spelling it as a field
    on ``UpsertSkill`` would put a guard-disabling parameter into the *model's*
    vocabulary, which is precisely what ADR-063 clause 1's governing rule
    forbids — and one hallucinated key would then switch the guard off.

    ``grounding=None``: the candidate answering their own question is a direct
    act (§7.4), which is also what keeps the incoming skill ``confirmed``, as it
    was before the routing. **Flush, not commit** — the caller owns the
    transaction, exactly as it did when this function returned a dict.
    """
    if _is_denial_check(pending_conf or {"context": context}):
        # GB-22 (family 9): the write is the resolve's (`apply._apply_resolve_
        # confirmation`); here only "is the answer one of the two buttons?".
        if option_key in _denial_check.OPTION_KEYS:
            return True
        raise ConfirmationAnswerUnmatched()
    incoming = context.get("incoming_skill")
    if not incoming:
        # Founder ruling V-5 (2026-09-09) — the ENGAGEMENT arm.
        #
        # This branch used to read: *"Not a skill confirmation (entity near-dupe
        # etc.) — advancing is enough to break the loop; entity-merge resolution
        # is out of #187's scope."* Advancing broke the loop and lost the
        # answer: the park closed with a receipt saying the candidate's choice
        # was recorded, and the station, the project or the volunteering — plus
        # any bullets carried onto `context["pending_bullets"]` — were never
        # written. Reproduced in `test_confirmation_carried_bullets_are_lost`.
        ask = pending_conf or {"context": context}
        if not _entity_answer.is_entity_ask(ask):
            # A model-asked question that carries no entry: nothing to write.
            return False
        if await _apply_engagement_confirmation(
            db, profile_record, ask, chosen, session_id=session_id,
        ):
            return True
        raise ConfirmationNotWritten(context.get("section"))

    decision = _skill_confirmation_decision(
        chosen, option_key, keyed=keyed, pending_conf=pending_conf
    )
    if decision is None:
        # #730 — the answer named no option. Refuse the write and let the door
        # re-ask. This is the guard the founder UAT of 2026-09-20 needed: the
        # refusal *"Please do not add it as a separate skill and do not merge it
        # into my existing Collaboration skill either"* used to resolve to
        # `distinct` (it quotes the option it rejects), and the denied skill
        # reached the vault at `confirmed` and then the delivered CV.
        logger.warning("interview confirmation: the answer names none of the options for "
            "the incoming skill — refusing the write and re-asking (#730). "
            "option_key=%r keyed=%s",
            label(option_key),
            label(keyed),
        )
        clog.debug(
            "interview confirmation: the answer names none of the options for "
            "incoming skill %r — refusing the write and re-asking (#730). "
            "option_key=%r keyed=%s",
            incoming,
            option_key,
            keyed,
        )
        raise ConfirmationAnswerUnmatched(incoming)
    if decision == "keep":
        # "Neither / keep the existing skills" — discard the incoming; the
        # existing skills stand unchanged. Family 3 carries this option since
        # #730 (`skill_containment_confirmation`), family 2 always has.
        logger.info("interview confirmation: candidate declined the incoming skill "
            "(option key 'keep') — nothing written"
        )
        clog.debug(
            "interview confirmation: candidate declined incoming skill %r "
            "(option key 'keep') — nothing written",
            incoming,
        )
        return False

    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.apply import UserConfirmedSkill
    from applire.services.profile.reconcile.ops import UpsertSkill

    await commit_ops(
        db,
        [
            UpsertSkill(
                name=incoming,
                category=context.get("category"),
                proficiency=context.get("proficiency"),
                evidence=list(context.get("evidence_refs") or []),
            )
        ],
        CommitProvenance(
            source="interview",
            intake="interview_confirmation",
            session_id=session_id,
            actor="candidate",
        ),
        record=profile_record,
        grounding=None,
        # ADR-063 amendment (5) / #339 — an interview turn snapshots nothing.
        snapshot=None,
        user_confirmed_skill=UserConfirmedSkill(name=incoming, decision=decision),
    )
    return True


async def _ask_queued_confirmation(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    queue: list[dict],
    current_idx: int,
    lang: str,
) -> SessionMessageResponse:
    """Ask the next confirmation the SAME turn already owed the candidate (#353).

    The head of ``queue`` becomes the new ``pending_interview_confirmation``, so
    the next answer is resolved by the same deterministic handler (#187) — no LLM
    re-run, no reconciler pass that could fail to re-emit it.

    #669 residual (2026-09-17 close-out) — a state-dict-shaped queue entry
    carries the same language-independent form ``_confirmation_state`` stores
    (plain ``question``/``options`` are the ENGLISH back-compat fields, see
    ``reconcile/confirmations.py::_build``); rendering happens HERE, against
    ``lang``, exactly like ``_ask_confirmation``'s ``_to_confirmation_prompts``
    call for the turn's FIRST confirmation. Before this, the promoted head's
    plain English fields were surfaced verbatim and ``option_keys`` was never
    carried at all — the delivery-run defect (`11b-interview-confirm-sap-pp.
    json`): a German answer to the re-emitted (English, key-less) confirmation
    resolves through the back-compat English substring matcher instead.
    """
    head, tail = queue[0], queue[1:]
    state["resolving_confirmation"] = True
    state["pending_interview_confirmation"] = head
    state["pending_interview_confirmation_queue"] = tail
    question, options = render_confirmation(head, lang)
    state["current_question"] = question
    state["current_choices"] = options
    state["messages"].append({"role": "assistant", "content": question})
    # RULING 787:L7 (founder 2026-10-22) — a confirmation is not gap
    # elicitation: `questions_asked` (the ADR-080 budget AND the header count)
    # does not move for it. See `_handle_interview_confirmation_answer`.
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()
    gaps_remaining = _count_remaining(
        state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
    )
    return SessionMessageResponse(
        complete=False,
        question=question,
        gaps_remaining=gaps_remaining,
        choices=options,
        pending_confirmations=[
            _confirmation_prompt_from_state(c, lang) for c in queue
        ],
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
    )


def _confirmation_state(confirmation) -> dict:
    """The JSONB-safe session-state shape of one parked confirmation.

    #480 PR 5 — it carries ``confirmation_id`` now. A turn's asks are parked
    durably on ``metadata.pending_confirmations`` since the durable CLEAR
    exists, and the id is what lets the in-session answer address the parked
    entry through ``ResolveConfirmation``. A session that persisted only
    question/options/context could never clear its own park — which is exactly
    why durable parking had to wait for this PR.
    """
    # #669 — the STORED form is language-independent; rendering happens at the
    # projection against the reader's current `ui_language`. `option_keys` is
    # what the ANSWER resolves on (`resolve_option_key`), so it has to survive
    # the round-trip through session state, not only through the durable park.
    # All three keys are absent from a state dict written before this change,
    # and every reader below defaults them.
    return {
        "confirmation_id": getattr(confirmation, "confirmation_id", None),
        "question": confirmation.question,
        "options": list(confirmation.options),
        "context": dict(confirmation.context),
        "question_i18n": (
            dict(confirmation.question_i18n)
            if getattr(confirmation, "question_i18n", None)
            else None
        ),
        "options_i18n": (
            [dict(o) for o in confirmation.options_i18n]
            if getattr(confirmation, "options_i18n", None)
            else None
        ),
        "option_keys": list(getattr(confirmation, "option_keys", []) or []),
    }


def render_confirmation(pending_conf: dict, lang: str, *, user_id: uuid.UUID | None = None) -> tuple[str, list[str]]:
    """One parked confirmation as this reader's language sees it (#669).

    Mirrors ``RequestConfirmation.rendered`` for the dict form that lives in
    session state and in ``metadata.pending_confirmations`` — same fallback
    chain (``[lang] ?? de ?? en ?? the plain field``), so a record persisted
    before this change renders exactly as it always did.
    """
    i18n = pending_conf.get("options_i18n")
    q_i18n = pending_conf.get("question_i18n")
    return render_localized_confirmation(
        question=pending_conf.get("question", "") or "",
        options=list(pending_conf.get("options") or []),
        question_i18n=q_i18n if isinstance(q_i18n, dict) else None,
        options_i18n=i18n if isinstance(i18n, list) else None,
        lang=lang,
    )


def _confirmation_prompt_from_state(pending_conf: dict, lang: str) -> ConfirmationPrompt:
    """One state-dict-shaped parked confirmation as a rendered API DTO (#669
    residual, 2026-09-17 close-out).

    ``_to_confirmation_prompts`` (below) does the same job for the engine's
    ``RequestConfirmation``/``PendingConfirmation`` op objects (``.rendered()``
    + ``.option_keys``); this is its counterpart for the ``_confirmation_state``
    dict shape that lives in ``pending_interview_confirmation_queue`` — the
    ONLY other place a confirmation is turned into the wire DTO, so no site
    can emit one without going through a ``lang``-aware renderer that also
    carries ``option_keys``.
    """
    question, options = render_confirmation(pending_conf, lang)
    return ConfirmationPrompt(
        question=question,
        options=options,
        context=dict(pending_conf.get("context") or {}),
        option_keys=list(pending_conf.get("option_keys") or []),
    )


async def _re_ask_unmatched_confirmation(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    current_idx: int,
    entry: dict,
    question: str,
    options: list[str],
    lang: str,
    *,
    not_saved: bool = False,
) -> SessionMessageResponse:
    """Re-ask a confirmation whose answer named none of its options (#730,
    ADR-063 amended 2026-09-20). Shared by BOTH resolution doors.

    Nothing is written, nothing is resolved, ``questions_asked`` does not move —
    the ask is not spent, because it was not answered. The empty-answer paths in
    both doors are the precedent (``session.py`` "An empty answer re-asks the
    same question + options (never guess)"); the only thing that is new is that
    an answer which is not one of the options counts as "never guess" too.

    The response carries ``pending_confirmations`` so the AGENT door sees the
    option TEXTS and their stable ``option_keys`` again on the re-ask — the first
    ask already carries them (``_ask_confirmation`` /
    ``_ask_queued_confirmation``) and a re-ask that dropped them would leave an
    agent with rendered strings only, which is the shape #730's answer came out
    of (ADR-063 door parity).
    """
    hint = render_answer_not_saved_hint(lang) if not_saved else render_unmatched_answer_hint(lang)
    prompt = f"{hint}\n\n{question}"
    state["current_question"] = prompt
    state["current_choices"] = list(options)
    state["messages"].append({"role": "assistant", "content": prompt})
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()
    gaps_remaining = _count_remaining(
        state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
    )
    return SessionMessageResponse(
        complete=False,
        question=prompt,
        gaps_remaining=gaps_remaining,
        choices=list(options),
        pending_confirmations=[
            ConfirmationPrompt(
                question=question,
                options=list(options),
                context=dict(entry.get("context") or {}),
                option_keys=list(entry.get("option_keys") or []),
            )
        ],
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
    )


def _denied_names(profile_record: MasterProfile) -> dict[str, str]:
    """The recorded nos, normalised name -> name as stored."""
    meta = (profile_record.profile_json or {}).get("metadata") or {}
    return {
        ats_norm(str(d["concept"])): str(d["concept"])
        for d in meta.get("denied_concepts") or [] if isinstance(d, dict) and d.get("concept")
    }


async def _handle_interview_confirmation_answer(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    current_idx: int,
    pending_conf: dict,
    message: str,
    lang: str,
) -> SessionMessageResponse:
    """Resolve a reconciler-emitted interview-turn confirmation (#187).

    Deterministic (no LLM re-run): the user's choice is applied via the carried
    context, then the interview advances. An empty answer re-asks the same
    question + options (never guess)."""
    # #669 — render in the reader's language; resolve on the stable key.
    question, options = render_confirmation(pending_conf, lang)
    context = pending_conf.get("context") or {}
    chosen = (message or "").strip()

    if not chosen:
        state["current_question"] = question
        state["current_choices"] = options
        state["messages"].append({"role": "assistant", "content": question})
        record.state = state
        record.updated_at = datetime.now(timezone.utc)
        await db.commit()
        gaps_remaining = _count_remaining(
            state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
        )
        return SessionMessageResponse(
            complete=False, question=question, gaps_remaining=gaps_remaining,
            choices=options,
            current_gap_id=_current_gap_id(state),
            addressed_gap_ids=list(state.get("addressed_gaps", [])),
        )

    profile_record = await _load_profile(state["profile_id"], db)
    noted_before = _denied_names(profile_record)
    ledger_before = await closed_answer_undo.ledger_now(db, state)
    try:
        applied = await _apply_interview_confirmation(
            db, profile_record, context, chosen, session_id=str(record.id),
            option_key=resolve_option_key(pending_conf, chosen),
            keyed=bool(pending_conf.get("option_keys")),
            pending_conf=pending_conf,
        )
    except ConfirmationAnswerUnmatched as exc:
        # #730 — nothing was written and the ask is NOT spent: the park stays
        # open, `questions_asked` does not advance (a re-ask is not a new
        # question, exactly as on the empty-answer path above) and the same
        # question comes back with its options.
        # GB-22 (closed-forms rule) — a denial check is re-asked ONCE; a second
        # answer that is neither button leaves it open (it stays on the profile
        # card) and the interview moves on.
        if not _denial_check_spends_reask(pending_conf):
            return await _re_ask_unmatched_confirmation(
                record, state, db, current_idx, pending_conf, question, options, lang,
                not_saved=isinstance(exc, ConfirmationNotWritten),
            )
        applied = False
        left_open = True
    else:
        left_open = False
    if not left_open and not applied:
        merged = await _merge_placement_answer(
            db, record, state, provider, pending_conf, chosen, lang
        )
        if merged is not None:
            applied = merged

    # #480 PR 5 — the turn's ask is parked DURABLY on
    # `metadata.pending_confirmations` now, so answering it in session state is
    # only half the act: the park has to be cleared too, or a later session
    # rebuilds a confirmation cluster for a question the candidate already
    # answered (`_open_confirmations` → `build_confirmation_clusters`).
    #
    # Through the op and the committer, never by mutating the parked list here.
    # `ResolveConfirmation` is the ONLY act permitted to touch this one metadata
    # list (design §4.5 — which is precisely why it is its own op and not folded
    # into `SetProfileMeta`, whose key enum keeps the REST of `metadata`
    # op-unreachable). So the clear is receipted on the enrichment trail and
    # carries the committer's invariant set, identical to the
    # import/profile-review door's clear. Editing `profile_json` at this call
    # site instead would mint a new direct writer of the very attribute
    # ADR-063 clause 6 is closing down.
    #
    # Unconditional on `applied`: "keep the existing skills" and non-skill
    # confirmations resolve nothing in the vault, but the candidate still
    # ANSWERED, so the ask is spent either way.
    confirmation_id = pending_conf.get("confirmation_id")
    if confirmation_id and not left_open:
        await _resolve_confirmation_safely(db, confirmation_id, chosen, user_id=record.user_id)

    # RULING RP-1: a no this answer stored ("Nein, trifft nicht zu" to a denial check)
    # closes what it names now and stands in the receipt, like any other no.
    profile_record = await _load_profile(state["profile_id"], db)
    new_nos = [c for k, c in _denied_names(profile_record).items() if k not in noted_before]
    if new_nos:
        asked = state["critical_gaps"][current_idx]
        await closed_answer_undo.remember(
            db, record, state, gap=asked, concepts=new_nos, question="", typed=True,
            ledger=ledger_before)
        await _record_denials_on_ledger(state, asked, chosen, db, new_nos=new_nos)
        await closed_answer_undo.settle_topics(
            db, state, gap=asked, profile_json=profile_record.profile_json)
        _TYPED_NO.set(True)

    # Consume the pending confirmation AND the one-shot flag — the loop is closed.
    state.pop("pending_interview_confirmation", None)
    state.pop("resolving_confirmation", None)

    # #353 — the SAME turn may have owed more than one confirmation. Promote the
    # next one from the queue and ask it instead of advancing: every question the
    # reconciler raised is answered by the candidate, none is dropped in silence.
    # #763 (adversarial pass 2026-10-17) — this door answers the confirmation
    # deterministically and never re-runs the reconciler, so a free-text answer
    # that picked no option and wrote nothing used to advance with no receipt.
    receipt = _confirmation_no_write_receipt(applied, chosen, options)

    queue = list(state.get("pending_interview_confirmation_queue") or [])
    if queue:
        return _with_receipt(
            await _ask_queued_confirmation(record, state, db, queue, current_idx, lang),
            receipt,
        )
    state.pop("pending_interview_confirmation_queue", None)

    current_gap = state["critical_gaps"][current_idx]
    # B4 (delivery re-probe 2026-11-29) — the no-example follow-up the gap
    # answer owed is asked now, before the deferred coverage follow-up: one
    # question per turn, the person's own open item first.
    owed_item = no_example_follow_up.take_owed(state, current_gap)
    if owed_item is not None and not await _gap_left_open(state, db, record, current_gap):
        from types import SimpleNamespace

        owed_turn = SimpleNamespace(
            denial_recorded=False, no_write_receipt=None, addressed=applied, written_at=None,
            conflict_summaries=None,
        )
        return _with_receipt(
            await _ask_no_example_follow_up(
                record, state, db, current_gap, current_idx, owed_item, owed_turn, lang,
            ),
            _follow_up_receipt(receipt),
        )
    follow_up = await _ask_deferred_follow_up(
        record, state, db, provider, current_gap, current_idx, profile_record, lang, applied,
    )
    if follow_up is not None:
        return _with_receipt(follow_up, receipt)
    if current_gap not in state.get("addressed_gaps", []):
        state["addressed_gaps"] = state.get("addressed_gaps", []) + [current_gap]
    # RULING 787:L7 (founder 2026-10-22; Hazelnut b3 WP-V, UX audit Marcus
    # Q7/Q8) — skill-merge confirmation / disambiguation turns no longer count
    # against the interview's question budget: `questions_asked` counts gap
    # elicitation only. Before, every answered confirmation advanced it, and
    # ADR-080's ceiling `per_gap * n + 2` has a MEASURED +2 — so confirmations
    # spent the terminal headroom and a third ended a fully-worked interview
    # on `max_questions_reached`. The gap answer that raised the confirmation
    # was already counted (send_message's own increment).

    return _with_receipt(
        await _ask_or_complete_at(record, state, db, provider, current_idx + 1, lang),
        receipt,
    )


async def _gap_left_open(
    state: InterviewState, db: AsyncSession, record: InterviewSession, current_gap: str
) -> bool:
    """Ruling K-1 read at ask time: the person left ``current_gap`` open while
    another question was on screen (the latest analysis row's cluster)."""
    job_id = state.get("job_id")
    if not job_id:
        return False
    row = (
        await db.execute(
            select(GapAnalysis)
            .where(
                GapAnalysis.job_analysis_id == uuid.UUID(str(job_id)),
                GapAnalysis.user_id == record.user_id,
                GapAnalysis.deleted_at.is_(None),
            )
            .order_by(GapAnalysis.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    cluster = gap_coverage.cluster_by_id(row.gap_clusters, current_gap) if row is not None else None
    return cluster is not None and gap_coverage.is_left_open(cluster)


async def _ask_deferred_follow_up(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    current_gap: str,
    current_idx: int,
    profile_record: MasterProfile,
    lang: str,
    applied: bool,
) -> SessionMessageResponse | None:
    """783:179 — the partial-coverage follow-up a gap answer earned while a
    confirmation was asked first. The gate is the one the answer's own turn
    passed (`open_members`, parked as facts), re-read against the per-gap
    record NOW: a gap the candidate left open meanwhile (ruling K-1), a spent
    budget or members no longer open on the record are not asked. ``None`` =
    nothing owed; the caller advances as before."""
    deferred = state.pop("deferred_follow_up", None)
    if not isinstance(deferred, dict) or deferred.get("gap") != current_gap:
        return None
    job_id = state.get("job_id")
    if not job_id:
        return None
    row = (
        await db.execute(
            select(GapAnalysis)
            .where(
                GapAnalysis.job_analysis_id == uuid.UUID(str(job_id)),
                GapAnalysis.user_id == record.user_id,
                GapAnalysis.deleted_at.is_(None),
            )
            .order_by(GapAnalysis.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    cluster = gap_coverage.cluster_by_id(row.gap_clusters, current_gap) if row is not None else None
    if (
        cluster is None
        or gap_coverage.is_left_open(cluster)
        or gap_coverage.remaining_budget(cluster, INTERVIEW_MAX_QUESTIONS_PER_GAP) <= 0
    ):
        return None
    still_open = {ats_norm(str(m)) for m in (cluster.get("gaps") or [])}
    open_members = [m for m in deferred.get("open_members") or [] if ats_norm(str(m)) in still_open]
    if not open_members:
        return None
    from types import SimpleNamespace

    turn = SimpleNamespace(
        denied_concepts=list(deferred.get("recorded_denials") or []),
        conflict_summaries=None, denial_recorded=False, no_write_receipt=None,
        addressed=applied,
    )
    questions_for_gap = state.get("questions_per_gap", {}).get(current_gap, 1)
    return await _ask_partial_coverage_follow_up(
        record, state, db, provider, current_gap, current_idx, open_members,
        profile_record.profile_json, turn, questions_for_gap, lang, _coverage_of(cluster),
    )


def _confirmation_no_write_receipt(
    applied: bool, chosen: str, options: list[str]
) -> str | None:
    """#763 — the no-write receipt for an answered interview confirmation.

    The SAME predicate the reconciled turn uses (`witness.compute_no_write`,
    read-only): nothing was written, and the answer states something positive.
    One addition this door needs: an answer that IS one of the offered options
    is a decision the candidate made ("keep the existing skills"), not a
    statement that went missing — it never gets a receipt. No model ran here,
    so there is no `empty_reason`: the fail-safe `no_write` copy applies.
    """
    if applied:
        return None
    norm = chosen.strip().casefold()
    if any(norm == (o or "").strip().casefold() for o in options):
        return None
    from applire.services.profile.reconcile.interview_bridge import no_write_receipt_of
    from applire.services.profile.reconcile.witness import compute_no_write

    return no_write_receipt_of(compute_no_write(chosen, None))


def _with_receipt(
    response: SessionMessageResponse, receipt: str | None
) -> SessionMessageResponse:
    if receipt is None:
        return response
    return response.model_copy(update={"no_write_receipt": receipt})


async def _resolve_conflict_safely(
    db: AsyncSession,
    conflict_id: str,
    resolution: str,
    value: object = None,
    *,
    user_id: uuid.UUID | None = None,
    languages: dict | None = None,
) -> str | None:
    """Apply the user's correction, tolerating an already-resolved conflict.
    Returns the resolution actually written, None when the dispute was
    already gone."""
    from applire.services.profile import last_applied_resolution, resolve_conflict  # lazy: avoid import cycle

    try:
        await resolve_conflict(
            conflict_id, resolution, value, db, user_id=user_id, languages=languages
        )
    except LookupError:
        # Idempotent on resume: the conflict is already gone from pending, so
        # advancing past it is correct.
        return None
    return last_applied_resolution()


#: "Beide behalten" / "keep both" — words that make the legacy keep/use word
#: matcher unsafe (SF-PROFILE.22: it heard "behalten" and kept ONE). A typed
#: answer carrying one of them is read by the model, never by the word sets.

_OUTCOME_FOR_RESOLUTION = {
    "existing": "keep_current",
    "incoming": "take_new",
    "both": "keep_both",
    "merge": "merge",
    "manual": "manual",
    "same": "same_two_languages",
}


#: "merge" is absent: it needs a sentence the person confirms.
_RESOLUTION_FOR_OUTCOME = {
    "keep_current": "existing", "take_new": "incoming", "keep_both": "both", "same_two_languages": "same",
}


async def _handle_conflict_answer(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    current_idx: int,
    conflict_entry: dict,
    message: str,
    *,
    outcome: str | None = None,
    merged_text: str | None = None,
) -> SessionMessageResponse:
    """Resolve a pending Tier-2 conflict from the user's answer (US165;
    ADR-099 cl. 11, Hazelnut build 5).

    * A structured ``outcome`` (the hub's buttons) is written as given — it
      must be one the dispute offers. ``merge_confirm`` carries the sentence.
    * Typed text on a team-size dispute: :func:`read_size_reply` alone (the
      chip, a bare number → a side or ``manual``; anything else → the one
      re-ask, no model — RULING MD-G22).
    * Other typed text: the offered button text or one side's value verbatim
      decides (no word list, MD-G23); anything else is read by ONE
      model call → an offered outcome, a corrected value written in the
      candidate's own words (``manual``, RULING A1-1), or ONE follow-up. After
      that follow-up only a structured outcome answers (``OutcomeRequired``).
    """
    from applire.services.profile.decisions import interpret_reply

    shape, outcomes = _conflict_outcomes(conflict_entry)
    conflict_id = conflict_entry["conflict_id"]
    resolution: str | None = None
    value: object = None
    interpreted = InterpretedAnswer()
    # TF-6 — the typed reply's OTHER career facts (verbatim, checked in
    # `interpret_reply`); offered only once this dispute is resolved.
    other_facts: list[str] = []

    if outcome is not None:
        if outcome == "merge_confirm":
            if "merge" not in outcomes or not (merged_text or "").strip():
                raise OutcomeNotOffered()
            resolution, value = "merge", merged_text.strip()  # type: ignore[union-attr]
        elif outcome in outcomes:
            resolution = _RESOLUTION_FOR_OUTCOME[outcome]
        else:
            raise OutcomeNotOffered()
    else:
        # RULING MD-G22 (adv/vault re-probe 4) — a typed reply to a team-size
        # dispute is read deterministically and never by the model: the chip
        # or a bare number decides (a bare number that is neither side is the
        # person's correction, ``manual``); anything else is the one re-ask,
        # nothing written; a second such reply → ``outcome_required``.
        size_dispute = conflict_entry.get("field") in _NUMBER_DECIDES_FIELDS
        # K-1 — the offered text of any outcome is that outcome, no model.
        picked = outcome_of_choice(message, conflict_entry.get("choices"), outcomes)
        decision, typed = "unclear", None
        if size_dispute:
            from applire.services.interview_graph import read_size_reply

            decision, typed = read_size_reply(
                message, conflict_entry["existing_value"], conflict_entry["incoming_value"],
                conflict_entry.get("choices"),
            )
        else:
            # MD-G23 (NF-19) — only the exact chip or a side's value verbatim
            # decides without the model; "beide" / "zusammen" and every other
            # typed reply go to the one model reading below (keep_both / merge
            # are among its offered outcomes where the dispute has them).
            decision = interpret_conflict_answer(
                message,
                conflict_entry["existing_value"],
                conflict_entry["incoming_value"],
                # #218 — the drawer submits the offered choice verbatim; trust the
                # button over the prose inside it.
                choices=conflict_entry.get("choices"),
                field=conflict_entry.get("field"),
            )
        if picked in _RESOLUTION_FOR_OUTCOME:
            resolution = _RESOLUTION_FOR_OUTCOME[picked]
        elif decision in ("existing", "incoming"):
            resolution = decision
        elif decision == "manual":
            resolution, value = "manual", typed
            interpreted = InterpretedAnswer(corrected_value=str(typed))
        else:
            follow_ups = list(state.get("conflict_follow_ups") or [])
            if conflict_id in follow_ups:
                raise OutcomeRequired()
            lang = await get_conversation_language(
                db, job_id=state.get("job_id"), user_id=record.user_id
            )
            from applire.services.profile.decisions import ReplyReading

            # MD-G22 — no model reads a size reply (it wrote the stale or the
            # negated number: NF-17); the re-ask is the existing follow-up.
            reading = ReplyReading() if size_dispute or picked == "merge" else await interpret_reply(
                provider,
                reply=message,
                entry_label=conflict_entry.get("entity_label"),
                field=conflict_entry.get("field") or "",
                existing=conflict_entry["existing_value"],
                incoming=conflict_entry["incoming_value"],
                outcomes=outcomes,
                lang=lang,
            )
            if reading.outcome is not None:
                resolution = _RESOLUTION_FOR_OUTCOME.get(reading.outcome)
                if resolution is None:
                    # "combine them" typed: a merge needs a sentence the
                    # candidate confirms — ask through the follow-up.
                    reading = type(reading)(follow_up=None)
            elif reading.corrected_value is not None:
                resolution, value = "manual", reading.corrected_value
                interpreted = InterpretedAnswer(corrected_value=reading.corrected_value)
            if resolution is not None:
                other_facts = list(reading.other_facts)
            if resolution is None:
                from applire.services.profile.decisions import default_follow_up, size_follow_up

                follow_up = reading.follow_up or (
                    size_follow_up(lang) if size_dispute else default_follow_up(lang)
                )
                # The follow-up leads; the dispute's own question (both values)
                # stays under it, so a text-only reader (the agent door) still
                # sees what is being asked.
                question = f"{follow_up}\n\n{conflict_entry['question']}"
                state["conflict_follow_ups"] = follow_ups + [conflict_id]
                state["current_question"] = question
                state["messages"].append({"role": "assistant", "content": question})
                record.state = state
                record.updated_at = datetime.now(timezone.utc)
                await db.commit()
                gaps_remaining = _count_remaining(
                    state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
                )
                return SessionMessageResponse(
                    complete=False, question=question, gaps_remaining=gaps_remaining,
                    choices=conflict_entry["choices"],
                    current_gap_id=_current_gap_id(state),
                    addressed_gap_ids=list(state.get("addressed_gaps", [])),
                    review_section=_review_item_section(state, _current_gap_id(state)),
                    review_item=_review_item(state, _current_gap_id(state)),
                    interpreted=InterpretedAnswer(follow_up=follow_up),
                )

    before = await _conflict_wordings(db, record, conflict_entry) if resolution == "same" else []
    applied = await _resolve_conflict_safely(
        db, conflict_id, resolution, value, user_id=record.user_id,
        languages=conflict_entry.get("languages") if resolution == "same" else None,
    )
    if applied is None:
        # NF-9 — the dispute this question showed was re-based on a size a
        # later answer stored (or its "Bisher" was no longer stored): nothing
        # was written; ask again with the current values.
        changed = await _changed_conflict_entry(db, record, state, conflict_entry)
        if changed is not None:
            return await _reask_changed_conflict(record, state, db, current_idx, changed)
    profile_updated_at = None
    if applied is None:
        # ADV-8 — the dispute was already gone: nothing was written and no
        # snapshot was taken, so no outcome, no verifier, no Undo basis.
        interpreted = interpreted.model_copy(update={
            "outcome": None, "verifier": None, "corrected_value": None, "already_answered": True,
        })
    else:
        interpreted = interpreted.model_copy(update={
            "outcome": _OUTCOME_FOR_RESOLUTION.get(applied),
            "verifier": (
                ("passed" if applied == "merge" else "failed") if resolution == "merge" else None
            ),
        })
        from applire.services.profile import _get_latest  # lazy: avoid import cycle

        written = await _get_latest(db, record.user_id)
        profile_updated_at = written.updated_at if written is not None else None
        if applied == "same" and written is not None:
            interpreted = interpreted.model_copy(
                update={"saved_names": _saved_names(written.profile_json, conflict_entry, before)}
            )
        # TF-6 (ADR-099 cl. 11 am. 2026-12-23) — a resolved dispute replaces
        # any older offer. The facts are held HERE, server-side: the confirm
        # door (`answer_other_facts`) reads them from this state only, never
        # from the client, and nothing is saved until the person says yes.
        if other_facts:
            from applire.services.profile.reconcile.position_terms import sentences_with

            state["pending_other_facts"] = {
                "conflict_id": conflict_id, "facts": other_facts,
                # The facts are cuts; the title check reads their sentences.
                "spoken": sentences_with(other_facts, message),
            }
            interpreted = interpreted.model_copy(update={"other_facts": other_facts})
        else:
            state.pop("pending_other_facts", None)

    current_gap = state["critical_gaps"][current_idx]
    state["addressed_gaps"] = state.get("addressed_gaps", []) + [current_gap]
    state["questions_asked"] = state.get("questions_asked", 0) + 1
    record.questions_asked = state["questions_asked"]

    lang = await get_conversation_language(
        db, job_id=state.get("job_id"), user_id=record.user_id
    )
    response = await _ask_or_complete_at(record, state, db, provider, current_idx + 1, lang)
    return response.model_copy(
        update={"interpreted": interpreted, "profile_updated_at": profile_updated_at}
    )


async def _conflict_wordings(db: AsyncSession, record: InterviewSession, entry: dict) -> list[str]:
    """The two wordings the question showed and those recorded before the answer."""
    from applire.services.profile import _get_latest, names  # lazy: avoid import cycle

    row = await _get_latest(db, record.user_id)
    held = next((e for e in (row.profile_json if row else {}).get(entry.get("section") or "") or []
                 if e.get("id") == entry.get("entity_id")), {})
    shown = [v for v in (entry.get("incoming_value"), entry.get("existing_value")) if isinstance(v, str)]
    return [*shown, *names.recorded(held, str(entry.get("field") or "")).values()]


def _saved_names(profile_json: dict, entry: dict, before: list[str]) -> SavedNames | None:
    """ADR-110 — the two recorded wordings as stored, for the saved card, and the one
    that found no language (ruling T-2)."""
    from applire.services.profile import names
    from applire.services.profile.reconcile import aliases

    section, field = str(entry.get("section") or ""), str(entry.get("field") or "")
    row = next(
        (e for e in profile_json.get(section) or [] if e.get("id") == entry.get("entity_id")), None
    )
    pair = names.recorded(row, field) if row is not None else {}
    if len(pair) != 2:
        return None
    other = next(iter(names.left_out(pair, *before)), None)
    return SavedNames(
        section=section, entry_id=str(entry["entity_id"]), field=field, de=pair["de"], en=pair["en"],
        other=other, other_kept=other is not None and other in (row.get(aliases.ALIAS_FIELDS.get(section, {}).get(field)) or []),
    )


async def _changed_conflict_entry(
    db: AsyncSession, record: InterviewSession, state: InterviewState, shown: dict
) -> dict | None:
    """NF-9 — the open dispute that re-based the one ``shown`` (same entry,
    field and stated value, another id), as a review cluster entry rendered
    with the CURRENT values; ``None`` when there is none (the dispute was
    answered or its entry is gone — the ADV-8 "already answered" path)."""
    from applire.services.profile import _get_latest  # lazy: avoid import cycle
    from applire.services.profile.reconcile.apply import _norm

    profile_record = await _get_latest(db, record.user_id)
    if profile_record is None:
        return None
    successor = next(
        (
            c for c in await _open_conflicts(profile_record)
            if c["conflict_id"] != shown.get("conflict_id")
            and (c["section"], c["field"], c.get("entity_id"))
            == (shown.get("section"), shown.get("field"), shown.get("entity_id"))
            and _norm(c["incoming_value"]) == _norm(shown.get("incoming_value"))
        ),
        None,
    )
    if successor is None:
        return None
    lang = await get_conversation_language(db, job_id=state.get("job_id"), user_id=record.user_id)
    _ids, _cats, by_id = build_conflict_clusters([successor], lang)
    return next(iter(by_id.values()))


async def _reask_changed_conflict(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    current_idx: int,
    entry: dict,
) -> SessionMessageResponse:
    """NF-9 — the same review item, asked again with the dispute's current
    values (the dispute's own question; no new copy). The item keeps its place
    in the review; its descriptor now names the re-based dispute."""
    current_gap = state["critical_gaps"][current_idx]
    clusters = dict(state.get("conflict_clusters") or {})
    clusters[current_gap] = entry
    state["conflict_clusters"] = clusters
    state["current_question"] = entry["question"]
    state["current_choices"] = entry["choices"]
    state["messages"].append({"role": "assistant", "content": entry["question"]})
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return SessionMessageResponse(
        complete=False, question=entry["question"],
        gaps_remaining=_count_remaining(
            state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
        ),
        choices=entry["choices"],
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
        review_section=_review_item_section(state, _current_gap_id(state)),
        review_item=_review_item(state, _current_gap_id(state)),
    )


def _to_confirmation_prompts(confirmations, lang: str = "en") -> list[ConfirmationPrompt]:
    """Map engine RequestConfirmation ops to the API confirmation DTO (US185).

    #669 — rendering happens HERE, at the projection, against the reader's
    language (ADR-063 amended 2026-09-05, clause 2), and the DTO carries
    ``option_keys`` so the agent door (ADR-058 parity) sees the same stable
    identity the UI door does. ``lang`` defaults to ``"en"`` so a caller that
    has not resolved a language yet behaves exactly as it did before.
    """
    prompts: list[ConfirmationPrompt] = []
    for c in confirmations:
        question, options = c.rendered(lang)
        prompts.append(
            ConfirmationPrompt(
                question=question,
                options=options,
                context=dict(c.context),
                option_keys=list(c.option_keys),
            )
        )
    return prompts


async def _ask_confirmation(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    turn,
    current_gap: str,
    current_idx: int,
) -> SessionMessageResponse:
    """Surface a reconciler ambiguity as a targeted confirmation question (US185).

    The underlying answer was already applied (the ambiguity is a refinement, not
    the gap going unmet), so the current gap is marked addressed and a one-shot
    ``resolving_confirmation`` flag makes the *next* turn advance rather than
    re-ask. The engine resolves the entity identity from the user's answer — the
    system asks, it never guesses (mirrors the US163/US165 confirm principle).

    #187 — the confirmation op (question, options, context) is persisted in state
    so the NEXT turn resolves it DETERMINISTICALLY (no LLM re-run), mirroring the
    import-time ``_handle_confirmation_answer`` mechanism. Without this the
    stateless reconciler re-emits the identical confirmation every turn and the
    interview loops forever.

    #353 — a turn may owe the candidate MORE THAN ONE confirmation (two skills
    of the same family, e.g. 'SAP PP' and 'SAP MM' against an existing 'SAP').
    Only ``[0]`` used to be persisted, so every further confirmation was shown
    once in the response DTO and then existed nowhere: the next turn found no
    pending confirmation and advanced, losing the candidate's second skill with
    no error (ADR-061 — silent loss becomes visible state). The head is asked
    now; the tail is persisted in
    ``pending_interview_confirmation_queue`` and promoted one at a time by
    ``_handle_interview_confirmation_answer``."""
    # #669 — the parked form is language-independent (`_confirmation_state`);
    # what the candidate SEES is rendered here, against the conversation's
    # language, exactly like every LLM-generated question on this surface.
    lang = await get_conversation_language(
        db, job_id=state.get("job_id"), user_id=record.user_id
    )
    confirmations = [_confirmation_state(c) for c in turn.pending_confirmations]
    confirmation = turn.pending_confirmations[0]
    question, choices = confirmation.rendered(lang)
    if current_gap not in state.get("addressed_gaps", []):
        state["addressed_gaps"] = state.get("addressed_gaps", []) + [current_gap]
    state["resolving_confirmation"] = True
    state["pending_interview_confirmation"] = confirmations[0]
    state["pending_interview_confirmation_queue"] = confirmations[1:]
    state["current_question"] = question
    state["current_choices"] = list(choices)
    state["messages"].append({"role": "assistant", "content": question})
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()
    gaps_remaining = _count_remaining(
        state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
    )
    return SessionMessageResponse(
        complete=False,
        question=question,
        gaps_remaining=gaps_remaining,
        choices=list(choices),
        pending_confirmations=_to_confirmation_prompts(turn.pending_confirmations, lang),
        pending_conflicts=turn.conflict_summaries or None,
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
        denial_recorded=turn.denial_recorded,  # #380
        no_write_receipt=turn.no_write_receipt,  # #763
        changes_applied=_turn_wrote(turn),  # ADR-089 — the agent door's status reads it
        profile_updated_at=getattr(turn, "written_at", None),  # NF-1
    )


async def _get_active_profile_review_session(
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> InterviewSession | None:
    """The active standalone profile-review session, if one is in flight.

    A profile-review session is recorded as ``mode='guided'`` with no
    ``job_analysis_id``. Real guided (JD) sessions always carry a job, and the
    Mode-C enrichment sessions are ``mode='profile_enrich'``, so
    "guided + job IS NULL" identifies a profile review uniquely (resume-safe,
    ADR-004)."""
    user_id = resolve_user_id(user_id, site="session._get_active_profile_review_session")
    result = await db.execute(
        select(InterviewSession)
        .where(
            InterviewSession.job_analysis_id.is_(None),
            InterviewSession.user_id == user_id,
            InterviewSession.mode == "guided",
            InterviewSession.status == "active",
            InterviewSession.deleted_at.is_(None),
        )
        .order_by(InterviewSession.created_at.desc())
    )
    return result.scalars().first()


async def _open_conflicts(profile_record: MasterProfile) -> list[dict]:
    """Unresolved ADR-013 conflicts on the profile, shaped for the cluster builder."""
    from applire.services.profile.entity_label import label_for
    from applire.utils.display import format_display_value

    profile_data = MasterProfileData.model_validate(profile_record.profile_json)
    if profile_data.metadata is None:
        return []
    return [
        {
            "conflict_id": c.conflict_id,
            "section": c.section,
            "field": c.field,
            "existing_value": c.existing_value,
            "incoming_value": c.incoming_value,
            # ADR-099 cl. 11 — what the outcome set and the current_conflict
            # block need (the entry identity decides keep_both, A1-i1).
            "entity_id": c.entity_id,
            "entity_label": label_for(profile_data, c.entity_id),
            "existing_value_display": format_display_value(c.existing_value),
            "incoming_value_display": format_display_value(c.incoming_value),
            # #685 — `Conflict.source` carried the real provenance all along and
            # this dict simply dropped it, so `_CONFLICT_COPY` had nothing to say
            # but "an import suggested" — for an INTERVIEW answer, on the
            # founder's own install (2026-09-06).
            "source": c.source,
            # ADR-110 — the language each side is written in (a tag, or none).
            "languages": c.languages,
        }
        for c in profile_data.metadata.pending_conflicts
        if not c.resolved
    ]


async def _open_confirmations(profile_record: MasterProfile) -> list[dict]:
    """Unresolved import-time confirmations (E037 PQ #4), shaped for the cluster
    builder. Each is an N-option ambiguity the reconciler could not auto-resolve.

    Adversarial finding (2026-09-09, WP-adv-vault) — this used to carry only
    ``{confirmation_id, question, options}``, dropping ``context`` and
    ``option_keys`` exactly the way ``_open_conflicts`` used to drop
    ``Conflict.source`` before #685. Two consequences, both silent:

    1. an engagement near-dupe ambiguity raised by ``submit_testimony`` /
       ``submit_claims`` / a CV import and answered through THIS surface (the
       standalone profile-review interview, US165 — what #686's "Decide now"
       CTA opens) could never reach founder ruling V-5's resolution turn
       (``session._apply_engagement_confirmation``), because that turn is
       rebuilt from ``context["incoming"]`` / ``context["existing_ids"]``,
       which never arrived here. The candidate's answer was recorded as
       "resolved" and the station/project/volunteering was still never
       created or merged — V-5's own defect, reproduced via the door +
       resolution-route combination the adversarial brief named explicitly.
    2. with no ``options_i18n`` either, ``build_confirmation_clusters``
       rendered the door's ALWAYS-ENGLISH plain ``question``/``options``
       fields verbatim regardless of the reader's ``ui_language`` — a German
       session saw an English question (#669's whole point, undone one layer
       up).

    Both are fixed together: this now carries the full language-independent
    shape ``PendingConfirmation`` already persists.
    """
    profile_data = MasterProfileData.model_validate(profile_record.profile_json)
    if profile_data.metadata is None:
        return []
    return [
        _entity_answer.with_named_candidates({
            "confirmation_id": c.confirmation_id,
            "question": c.question,
            "options": list(c.options),
            "context": dict(c.context),
            "question_i18n": dict(c.question_i18n) if c.question_i18n else None,
            "options_i18n": [dict(o) for o in c.options_i18n] if c.options_i18n else None,
            "option_keys": list(c.option_keys),
        }, profile_data)
        for c in profile_data.metadata.pending_confirmations
        if not c.resolved
    ]


async def _tag_name_disputes(conflicts: list[dict], provider: LLMProvider) -> None:
    """ADR-110 cl. 4 — a name dispute parked by a door that makes no language call (an
    interview answer, a question from before this field) is tagged when the review
    opens: one small call, only when one is untagged. The tags live on the review's
    own descriptors; the answer carries them (``ResolveField.languages``)."""
    from applire.schemas.profile import Conflict
    from applire.services.profile import names

    asked = [
        Conflict(
            conflict_id=c["conflict_id"], section=c["section"], field=c["field"],
            entity_id=c.get("entity_id"), existing_value=c["existing_value"],
            incoming_value=c["incoming_value"], source=c.get("source") or "",
            languages=c.get("languages"),
        )
        for c in conflicts
    ]
    await names.propose_languages(provider, asked)
    tags = {c.conflict_id: c.languages for c in asked}
    for c in conflicts:
        c["languages"] = tags.get(c["conflict_id"])


async def create_profile_review_session(
    db: AsyncSession,
    provider: LLMProvider,
    lang: str | None = None,
    *,
    user_id: uuid.UUID | None = None,
    issue_id: str | None = None,
) -> SessionCreateResponse:
    """Launch the standalone profile-review interview (US165).

    No ``job_id``: the session walks the user's open Tier-2 conflicts and resolves
    each in place through the ADR-013 merge. Resume-safe — a second call returns
    the in-flight session rather than starting a new one.

    U-2 (Hazelnut build 5): ``issue_id`` (a hub item's ``HealthIssue.id``) is
    asked FIRST. An in-flight review already asking that item resumes; one
    asking another item is closed and a fresh review starts on the clicked
    one (the founder clicked "Beheben" on X and was asked Y). An id that is
    no open conflict/confirmation → ``LookupError`` (404).
    """
    from applire.services.profile import get_profile_for_user

    uid = resolve_user_id(user_id, site="session.create_profile_review_session")
    profile_record = await get_profile_for_user(db, uid)
    if profile_record is None:
        raise LookupError("No profile found — upload a CV first")

    if lang is None:
        lang = await get_ui_language(db, user_id=uid)

    existing = await _get_active_profile_review_session(db, user_id=uid)
    if existing is not None:
        if issue_id is None or _current_gap_id(dict(existing.state)) == issue_id:
            return _resumed_response(existing)
        # U-2 — the clicked item is not the one in flight: close that review
        # (nothing unanswered is lost — every item is still open on the
        # profile and the new review asks them after the clicked one).
        existing.status = "complete"
        existing.updated_at = datetime.now(timezone.utc)
        await db.flush()

    conflicts = await _open_conflicts(profile_record)
    await _tag_name_disputes(conflicts, provider)
    conflict_ids, conflict_categories, conflict_by_id = build_conflict_clusters(
        conflicts, lang
    )
    # E037 PQ #4 — import-time ambiguities surface alongside conflicts, as their
    # own N-option question + per-option buttons (not a garbled 2-value conflict).
    confirmations = await _open_confirmations(profile_record)
    confirm_ids, confirm_categories, confirm_by_id = build_confirmation_clusters(
        confirmations, lang
    )

    review_ids = conflict_ids + confirm_ids
    review_categories = {**conflict_categories, **confirm_categories}
    review_by_id = {**conflict_by_id, **confirm_by_id}
    if issue_id is not None:
        if issue_id not in review_by_id:
            raise LookupError(f"issue_not_found: {issue_id}")
        review_ids = [issue_id] + [r for r in review_ids if r != issue_id]

    # ADR-080 — the budget follows the plan. Every conflict/confirmation cluster
    # here is answered deterministically in ONE turn (no LLM re-ask, no follow-up),
    # so this plan's real cost is well under the derived worst case; the shared
    # derivation is used anyway, because a second formula for one mode plan is the
    # ADR-066 defect this ADR exists to remove.
    hard_ceiling = derive_hard_ceiling(
        len(review_ids), cap=settings.interview_max_questions_guided
    )

    state: InterviewState = _build_state(
        mode="guided",
        job_id=None,
        gap_analysis_id=None,
        profile_id=profile_record.id,
        critical_gaps=review_ids,
        gap_categories=review_categories,
        gap_clusters_by_id=review_by_id,
        current_question="",
        hard_ceiling=hard_ceiling,
    )
    state["entry"] = "profile_review"
    state["conflict_clusters"] = conflict_by_id
    state["confirmation_clusters"] = confirm_by_id

    # Nothing flagged — record a complete session and tell the user they're clear.
    if not review_ids:
        record = _make_session_record(
            job_id=None,
            gap_analysis_id=None,
            profile_id=profile_record.id,
            user_id=profile_record.user_id,
            mode="guided",
            status="complete",
            state=state,
            hard_ceiling=hard_ceiling,
        )
        db.add(record)
        await db.commit()
        await db.refresh(record)
        all_clear = "No open issues to review — your Master Profile is in good shape!"
        return SessionCreateResponse(
            session_id=record.id,
            mode="guided",
            first_question=all_clear,
            question=all_clear,
            estimated_questions=0,
            hard_ceiling=0,
            gaps_total=0,
            gaps_remaining=0,
        )

    first_entry = review_by_id[review_ids[0]]
    first_question = first_entry["question"]
    first_choices = first_entry["choices"]
    state["current_question"] = first_question
    state["current_choices"] = first_choices
    state["messages"].append({"role": "assistant", "content": first_question})
    state["questions_asked"] = 1

    record = _make_session_record(
        job_id=None,
        gap_analysis_id=None,
        profile_id=profile_record.id,
        user_id=profile_record.user_id,
        mode="guided",
        status="active",
        state=state,
        hard_ceiling=hard_ceiling,
        questions_asked=1,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    return SessionCreateResponse(
        session_id=record.id,
        mode="guided",
        first_question=first_question,
        question=first_question,
        estimated_questions=_estimated_questions("guided", hard_ceiling),
        hard_ceiling=hard_ceiling,
        gaps_total=len(review_ids),
        gaps_remaining=len(review_ids),
        choices=first_choices,
        current_gap_id=review_ids[0],
        review_section=_review_item_section(state, review_ids[0]),
        review_item=_review_item(state, review_ids[0]),
        current_conflict=_current_conflict(state),
        follow_up_used=False,
    )


async def review_merge_proposal(
    session_id: uuid.UUID,
    conflict_id: str,
    db: AsyncSession,
    provider: LLMProvider,
    *,
    user_id: uuid.UUID | None = None,
    choice: dict | None = None,
):
    """ADR-099 cl. 11 — "Zusammenführen" inside a profile review: the same
    service as ``POST /api/profile/conflicts/{id}/merge-proposal``, scoped to
    a dispute this review owns. Nothing is written. ``choice`` = the pick on
    a value question (am. 2026-11-02, M-1c)."""
    from applire.services.profile import propose_conflict_merge

    uid = resolve_user_id(user_id, site="session.review_merge_proposal")
    record = await owned_row(db, InterviewSession, session_id, uid)
    if record is None:
        raise LookupError(f"Session {session_id} not found")
    clusters = (dict(record.state or {}).get("conflict_clusters") or {})
    if not any(c.get("conflict_id") == conflict_id for c in clusters.values()):
        # 422, not 404: a 404 on this route means "not your session" (S-10).
        raise ValueError(f"conflict_not_in_review: {conflict_id}")
    return await propose_conflict_merge(conflict_id, db, provider, user_id=uid, choice=choice)


#: TF-6 — the fields that name a new entry on the receipt, in this order.
_ENTRY_NAME_KEYS = ("role", "degree", "name", "title", "language")
_ENTRY_PLACE_KEYS = ("company", "institution", "organization", "issuer")


def _written_items(value: object) -> list[str]:
    """TF-6 — a change's new value as receipt lines: a text as is, each text of
    a list (the added bullets), a new entry by its name and place."""
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, dict):
        parts = [
            next((str(value[k]).strip() for k in keys if str(value.get(k) or "").strip()), "")
            for keys in (_ENTRY_NAME_KEYS, _ENTRY_PLACE_KEYS)
        ]
        label = ", ".join(p for p in parts if p)
        return [label] if label else []
    if isinstance(value, (list, tuple)):
        return [line for item in value for line in _written_items(item)]
    return []


class NoPendingFacts(LookupError):
    """TF-6 — the session holds no offer of other facts (never made, already
    answered, or replaced): 409 ``no_pending_facts``. Nothing is written."""

    def __init__(self) -> None:
        super().__init__("no_pending_facts")


async def answer_other_facts(
    session_id: uuid.UUID,
    accept: bool,
    db: AsyncSession,
    provider: LLMProvider,
    *,
    user_id: uuid.UUID | None = None,
) -> OtherFactsResponse:
    """TF-6 (founder ruling, ADR-099 cl. 11 am. 2026-12-23) — the person's yes
    or no to the other facts their typed dispute reply carried.

    The facts come ONLY from the offer this session holds
    (``state["pending_other_facts"]``, written by `_handle_conflict_answer`);
    the request carries no text. ``accept`` false drops the offer and writes
    nothing. ``accept`` true runs the facts through the interview door
    (`reconcile_interview_turn`) as the person's own statement, exactly like an
    interview answer: same provenance, same stance/grounding/denial checks, the
    same committer. ``gap`` and ``question`` stay empty: the dispute's question
    carries CV values, which are not the person's words (F-1 precedent). A
    failed reconcile raises ``ReconcileFailedError`` before anything is
    committed and the offer stays, so the same yes can be sent again.

    Raises ``LookupError`` for a missing or foreign session (S-10) and
    :class:`NoPendingFacts` when there is no offer (also on a second call).
    """
    uid = resolve_user_id(user_id, site="session.answer_other_facts")
    record = await owned_row(db, InterviewSession, session_id, uid)
    if record is None:
        raise LookupError(f"Session {session_id} not found")
    state: InterviewState = dict(record.state or {})
    pending = state.get("pending_other_facts") or {}
    facts = [f for f in (pending.get("facts") or []) if isinstance(f, str) and f.strip()]
    if not facts:
        raise NoPendingFacts()

    if not accept:
        state.pop("pending_other_facts", None)
        record.state = state
        record.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return OtherFactsResponse(accepted=False)

    lang = await get_conversation_language(db, job_id=state.get("job_id"), user_id=record.user_id)
    profile_record = await _load_profile(state["profile_id"], db)
    turn = await reconcile_interview_turn(
        db,
        profile_record=profile_record,
        gap="",
        question="",
        answer=" ".join(facts),
        provider=provider,
        session_id=str(record.id),
        lang=lang,
        spoken=pending.get("spoken") or None,
    )
    # R2-6 (4) — a turn whose record changed something carries no receipt.
    if turn.changes and turn.no_write_receipt is not None:
        turn.no_write_receipt = None
    state.pop("pending_other_facts", None)
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    # The door owns its transaction (ADR-063 cl. 6): vault and offer together.
    await db.commit()

    written: list[str] = []
    for change in turn.changes:
        if change.action == "removed":
            continue
        for item in _written_items(change.new_value):
            if item not in written:
                written.append(item)
    return OtherFactsResponse(
        accepted=True,
        changes_applied=bool(turn.changes),
        written=written,
        denied_concepts=list(turn.denied_concepts),
        no_write_receipt=turn.no_write_receipt,
        open_questions=len(turn.conflict_summaries) + len(turn.pending_confirmations),
        profile_updated_at=turn.written_at,
    )


# ---------------------------------------------------------------------------
# POST /api/session
# ---------------------------------------------------------------------------


async def gap_cluster_ids(job_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> list[str] | None:
    """Return the gap-cluster ids from the job's latest gap analysis.

    Used by the agent channel (`resolve_gap`) to validate a caller-supplied
    ``gap_id`` with exact membership before opening a targeted micro-session —
    the same fail-fast discipline `submit_claims` applies to ledger concepts,
    so an agent gets the valid ids back instead of a silently generic session.
    Returns ``None`` when no analysis exists yet (call ``analyze_gaps`` first);
    ``[]`` when an analysis exists but has no gap clusters (near-complete match).
    """
    uid = resolve_user_id(user_id, site="session.gap_cluster_ids")
    result = await db.execute(
        select(GapAnalysis)
        .where(
            GapAnalysis.job_analysis_id == job_id,
            GapAnalysis.user_id == uid,
            GapAnalysis.deleted_at.is_(None),
        )
        .order_by(GapAnalysis.created_at.desc())
        .limit(1)
    )
    gap_analysis = result.scalar_one_or_none()
    if gap_analysis is None:
        return None
    return [c.get("id") for c in (gap_analysis.gap_clusters or []) if c.get("id")]


def is_micro_session(record: InterviewSession, *, user_id: uuid.UUID | None = None) -> bool:
    """Whether `record` is a Gap-Click micro-session (US265/19.9), never a
    full MODE A/B interview — the one predicate `create_session`'s
    idempotency branch and `resolve_gap`'s guard (mcp/server.py) both use.

    #627 follow-up: neither signal used before this was safe alone.
      - `hard_ceiling == 1` is an operator-overridable `Settings` field
        (`interview_max_questions_targeted`/`_guided`, config.py) — a
        self-hoster who sets either to 1 would have every FULL interview
        misidentified as a micro-session too, under the default (12/20)
        this never surfaces.
      - `mode == "targeted"` cannot tell a micro-session apart from a full
        MODE A targeted interview at all — `_create_micro_session` also
        persists `mode="targeted"`.

    The authoritative signal is the `micro_session` marker
    `_build_state`/`_create_micro_session` stamp into the session's own
    state at creation. `hard_ceiling == 1` is kept ONLY as a fallback for a
    session persisted before this marker existed (a self-hoster's
    pre-upgrade DB row) — every session created by this codebase from here
    on always carries the marker explicitly (default False).
    """
    state = record.state or {}
    if "micro_session" in state:
        return bool(state["micro_session"])
    return record.hard_ceiling == 1


async def active_full_interview_exists(job_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> bool:
    """Whether the job has an active FULL interview (MODE A or MODE B) —
    i.e. an active session that is NOT a Gap-Click micro-session.

    Lets the agent channel (`resolve_gap`) refuse to stomp an in-progress full
    interview — `_create_micro_session` completes any active session wholesale,
    which would silently discard its remaining question plan. A leftover
    micro-session is safe to reap either way.

    #627 follow-up — replaces `active_session_mode`, whose only caller
    compared the returned mode string to `"targeted"`: that correctly
    protected an in-progress MODE B guided run, but a MODE A targeted run
    and a Gap-Click micro-session BOTH persist `mode="targeted"`, so it
    silently let a half-finished targeted interview get stomped too.
    `is_micro_session` is the predicate that actually tells them apart.
    """
    uid = resolve_user_id(user_id, site="session.active_full_interview_exists")
    active = await _get_active_session(job_id, db, user_id=uid)
    return active is not None and not is_micro_session(active)


# ---------------------------------------------------------------------------
# ADR-089 — the per-gap record at the interview doors: one budget for every
# door, the refusal of a cluster that cannot be asked, the prior exchanges a
# later question may read, and the outcome every answered turn writes. The
# facts themselves (classification, coverage, budget) are `gap_coverage`'s —
# this module only calls them (ADR-066).
# ---------------------------------------------------------------------------


class GapNotAskableError(Exception):
    """ADR-089 clause 1/7 — a session was requested on a gap cluster that can
    no longer be asked: its per-gap budget is spent, its coverage is already
    ``covered``/``declined``, or the candidate left it open by hand (ruling
    K-1). The REST door answers HTTP 409 with the machine-readable
    ``error_code`` (``gap_budget_spent`` | ``gap_already_covered`` |
    ``gap_left_open``); the agent door (``resolve_gap``) answers
    ``invalid_input`` with the same ``message``, which names the cluster."""

    def __init__(self, error_code: str, message: str, cluster_id: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.cluster_id = cluster_id


# ADR-038 — every candidate-facing string the per-gap record adds follows the
# session's conversation language (``get_conversation_language``), exactly like
# the deterministic gate and dispute copy in ``interview_graph`` (``_GATE_COPY``):
# a German UI renders these verbatim (the 409 ``message``, the empty-plan first
# question), and an agent relays them. Unknown languages fall back to English.
_GAP_RECORD_COPY: dict[str, dict[str, str]] = {
    "en": {
        "declined": (
            '"{label}" is already settled — every requirement in it was '
            "declined, so there is nothing left to ask."
        ),
        "covered": (
            '"{label}" is already covered — every requirement in it is backed '
            "by the profile, so there is nothing left to ask."
        ),
        "spent": (
            '"{label}" has already been asked {asked} time(s) — its question '
            "budget ({per_gap} per gap, across every interview) is spent."
        ),
        "left_open": (
            '"{label}" was left open on the gaps page — nothing is asked about '
            "it until it is picked up again there."
        ),
        "all_worked": (
            "Every gap in this analysis has already been worked through — "
            "you can proceed to CV generation."
        ),
        "identical_retry": (
            "This testimony is identical to the answer gap {gap_id} last "
            "recorded — that call already went through, so nothing was "
            "charged again. Call analyze_gaps to see the gap's coverage, or "
            "pass NEW testimony (e.g. the answer to its follow_up_question)."
        ),
    },
    "de": {
        "declined": (
            "„{label}“ ist bereits geklärt — jede Anforderung darin wurde "
            "verneint, hier gibt es nichts mehr zu fragen."
        ),
        "covered": (
            "„{label}“ ist bereits abgedeckt — jede Anforderung darin ist durch "
            "das Profil belegt, hier gibt es nichts mehr zu fragen."
        ),
        "spent": (
            "„{label}“ wurde bereits {asked}-mal gefragt — das Fragenbudget "
            "({per_gap} pro Lücke, über alle Interviews hinweg) ist aufgebraucht."
        ),
        "left_open": (
            "„{label}“ wurde auf der Lückenseite offen gelassen — dazu wird nichts "
            "gefragt, bis die Lücke dort wieder aufgenommen wird."
        ),
        "all_worked": (
            "Jede Lücke dieser Analyse wurde bereits bearbeitet — "
            "du kannst mit der CV-Generierung weitermachen."
        ),
        "identical_retry": (
            "Diese Aussage ist identisch mit der Antwort, die Lücke {gap_id} "
            "zuletzt gespeichert hat — dieser Aufruf ist bereits durchgelaufen, "
            "es wurde nichts erneut angerechnet. Rufe analyze_gaps auf, um die "
            "Abdeckung der Lücke zu sehen, oder übergib NEUE Aussagen (z. B. die "
            "Antwort auf ihre follow_up_question)."
        ),
    },
}


def gap_record_copy(key: str, lang: str = "en", *, user_id: uuid.UUID | None = None, **fields: object) -> str:
    """One per-gap-record string in the conversation language (ADR-038)."""
    strings = _GAP_RECORD_COPY.get(lang, _GAP_RECORD_COPY["en"])
    return strings[key].format(**fields)


def _prior_asked(cluster: dict | None) -> int:
    """``outcome.asked`` off a persisted cluster entry — 0 for a legacy row."""
    outcome = (cluster or {}).get("outcome") or {}
    try:
        return max(int(outcome.get("asked") or 0), 0)
    except (TypeError, ValueError):
        return 0


async def _left_open_cluster_ids(
    job_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> set[str]:
    """Ids of the clusters the candidate left open by hand (ruling K-1), read
    from the owner's latest analysis row of the job — the row the gaps page writes."""
    user_id = resolve_user_id(user_id, site="session._left_open_cluster_ids")
    row = (
        await db.execute(
            select(GapAnalysis)
            .where(
                GapAnalysis.job_analysis_id == job_id,
                GapAnalysis.user_id == user_id,
                GapAnalysis.deleted_at.is_(None),
            )
            .order_by(GapAnalysis.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return set()
    return {
        str(c.get("id"))
        for c in row.gap_clusters or []
        if isinstance(c, dict) and c.get("id") and gap_coverage.is_left_open(c)
    }


def gap_not_askable(cluster: dict, lang: str = "en", *, user_id: uuid.UUID | None = None) -> GapNotAskableError | None:
    """The refusal for a cluster ``gap_coverage.is_askable`` rejects, else None.

    ADR-089 clause 1: "a session opened on a cluster with no budget left is
    refused with a message naming it". The error code says which of the two
    facts refused it; a cluster that is both covered and spent reports
    ``gap_already_covered`` — nothing is left to ask either way, and "covered"
    is the fact the candidate can act on.
    """
    per_gap = INTERVIEW_MAX_QUESTIONS_PER_GAP
    if gap_coverage.is_askable(cluster, per_gap):
        return None
    cluster_id = str(cluster.get("id") or "")
    label = str(cluster.get("label") or cluster_id)
    coverage = gap_coverage.stored_or_derived_coverage(cluster)
    if (
        gap_coverage.is_left_open(cluster)
        and coverage not in ("covered", "declined")
        and gap_coverage.remaining_budget(cluster, per_gap) > 0
    ):
        # Ruling K-1 — the candidate's own "enough"; the message names the way
        # back (the gaps page's "Pick it up again"). Precedence covered/declined
        # > spent > left open: a cluster whose budget an in-flight session spent
        # after it was left open cannot be picked up again, so it reports
        # "spent" (the same order the gaps page and the liability panel use).
        return GapNotAskableError(
            "gap_left_open", gap_record_copy("left_open", lang, label=label), cluster_id,
        )
    if coverage == "declined":
        return GapNotAskableError(
            "gap_already_covered", gap_record_copy("declined", lang, label=label), cluster_id,
        )
    if coverage == "covered" or gap_coverage.remaining_budget(cluster, per_gap) > 0:
        return GapNotAskableError(
            "gap_already_covered", gap_record_copy("covered", lang, label=label), cluster_id,
        )
    return GapNotAskableError(
        "gap_budget_spent",
        gap_record_copy("spent", lang, label=label, asked=_prior_asked(cluster), per_gap=per_gap),
        cluster_id,
    )


_PRIOR_EXCHANGES_MAX = 6


def _cluster_turn_pairs(state: dict, cluster_id: str) -> list[dict]:
    """The (question, answer) pairs a session's transcript holds for one
    cluster, read through its ``cluster_turns`` index (ADR-089 clause 6).

    Indexes that do not point at an assistant question followed by a user
    answer are skipped, never guessed — a malformed row contributes nothing.
    """
    messages = state.get("messages") or []
    pairs: list[dict] = []
    for turn in state.get("cluster_turns") or []:
        if not isinstance(turn, dict) or turn.get("cluster_id") != cluster_id:
            continue
        q_idx, a_idx = turn.get("q"), turn.get("a")
        if not isinstance(q_idx, int) or not isinstance(a_idx, int):
            continue
        if not (0 <= q_idx < a_idx < len(messages)):
            continue
        q_msg, a_msg = messages[q_idx], messages[a_idx]
        if (q_msg or {}).get("role") != "assistant" or (a_msg or {}).get("role") != "user":
            continue
        question = str(q_msg.get("content") or "").strip()
        answer = str(a_msg.get("content") or "").strip()
        if question and answer:
            pairs.append({"question": question, "answer": answer})
    return pairs


async def _prior_exchanges(
    db: AsyncSession,
    cluster: dict | None,
    *,
    user_id: uuid.UUID | None = None,
    exclude_session_id: str | None = None,
) -> list[dict]:
    """Earlier (question, answer) pairs on ``cluster``, oldest first (ADR-089
    clause 6).

    Read from the sessions its ``outcome.session_ids`` references — NEVER
    copied into the analysis row or into the asking session's state, so an
    answer lives exactly as long as the transcript it belongs to (VVT §4.1): a
    session past its retention period is gone and simply contributes nothing.
    ``exclude_session_id`` is the asking session itself, whose own exchanges
    already reach the prompt as its "Recent conversation".
    """
    user_id = resolve_user_id(user_id, site="session._prior_exchanges")
    if not cluster:
        return []
    cluster_id = str(cluster.get("id") or "")
    session_ids = (cluster.get("outcome") or {}).get("session_ids") or []
    pairs: list[dict] = []
    for sid in session_ids:
        if not sid or str(sid) == str(exclude_session_id or ""):
            continue
        try:
            uid = uuid.UUID(str(sid))
        except ValueError:
            continue
        row = (
            await db.execute(
                select(InterviewSession).where(
                    InterviewSession.id == uid,
                    InterviewSession.user_id == user_id,
                    InterviewSession.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            continue
        pairs.extend(_cluster_turn_pairs(dict(row.state or {}), cluster_id))
    return pairs[-_PRIOR_EXCHANGES_MAX:]


async def _latest_cluster_with_ledger(
    job_id: uuid.UUID, cluster_id: str, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> tuple[dict | None, list | None]:
    """The cluster entry as the job's latest analysis row carries it, and that
    row's keyword ledger (a legacy cluster's coverage is derived against it,
    exactly as ``GapAnalysisResponse`` derives it) — ``(None, None)`` when the
    latest row does not carry the cluster."""
    user_id = resolve_user_id(user_id, site="session._latest_cluster_with_ledger")
    result = await db.execute(
        select(GapAnalysis)
        .where(
            GapAnalysis.job_analysis_id == job_id,
            GapAnalysis.user_id == user_id,
            GapAnalysis.deleted_at.is_(None),
        )
        .order_by(GapAnalysis.created_at.desc())
        .limit(1)
    )
    row = result.scalar_one_or_none()
    if row is None:
        return None, None
    return gap_coverage.cluster_by_id(row.gap_clusters, cluster_id), row.keyword_ledger


async def _latest_cluster(
    job_id: uuid.UUID, cluster_id: str, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> dict | None:
    """The cluster entry as the owner's latest analysis row carries it, or None."""
    user_id = resolve_user_id(user_id, site="session._latest_cluster")
    cluster, _ledger = await _latest_cluster_with_ledger(
        job_id, cluster_id, db, user_id=user_id
    )
    return cluster


async def last_recorded_answer(
    job_id: uuid.UUID, cluster_id: str, db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> str | None:
    """The answer the cluster's record last recorded, or None (ADR-089 clause 7).

    The agent door refuses a call whose testimony is identical (after
    normalisation) to this one: an agent retrying a call whose turn already
    committed would otherwise be charged a second question for the same words.
    """
    uid = resolve_user_id(user_id, site="session.last_recorded_answer")
    cluster = await _latest_cluster(job_id, cluster_id, db, user_id=uid)
    if cluster is None:
        return None
    pairs = await _prior_exchanges(db, cluster, user_id=uid)
    return pairs[-1]["answer"] if pairs else None


def same_testimony(a: str | None, b: str | None, *, user_id: uuid.UUID | None = None) -> bool:
    """Whether two answers are the same testimony after normalisation (ADR-089
    clause 7's retry test): the ATS normaliser (NFKC, dash folding, whitespace,
    case) plus trailing sentence punctuation — a resent answer that lost its
    final full stop is still the same answer."""
    def _n(text: str | None) -> str:
        return ats_norm(text or "").rstrip(" .!?;:…")

    na, nb = _n(a), _n(b)
    return bool(na) and na == nb


async def cluster_coverage_for(
    job_id: uuid.UUID, cluster_id: str, db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> ClusterCoverage | None:
    """The cluster's coverage as the job's latest analysis row records it — the
    agent door's fallback when a turn wrote no record of its own."""
    uid = resolve_user_id(user_id, site="session.cluster_coverage_for")
    return _coverage_of(
        *await _latest_cluster_with_ledger(job_id, cluster_id, db, user_id=uid)
    )


def _is_pending_micro_on(record: InterviewSession, cluster_id: str) -> bool:
    """An active Gap-Click micro-session on exactly ``cluster_id`` that already
    holds an answered turn — i.e. a follow-up (or a confirmation) it asked is
    waiting for its answer. Re-opening the same gap resumes it instead of
    retiring it, so the pending question is the one that gets answered and no
    second question is generated for the same slot (ADR-089 clauses 7 and 8)."""
    if not is_micro_session(record):
        return False
    state = record.state or {}
    return (
        list(state.get("critical_gaps") or []) == [cluster_id]
        and int(state.get("questions_asked") or 0) > 1
    )


def _seed_questions_per_gap(clusters_by_id: dict[str, dict]) -> dict[str, int]:
    """The in-session per-gap counter, seeded from the cross-session record.

    ``questions_per_gap[cid]`` is "questions asked on this gap, the current one
    included" (default 1 via ``.get(cid, 1)``). ADR-089 clause 1 makes the
    budget cross-session, so a cluster already asked ``k`` times elsewhere
    starts at ``k + 1``: the counter and ``outcome.asked`` agree at every
    answer, and every existing ``questions_for_gap < per_gap`` gate (the
    ADR-064 probe, the no-change follow-up) reads the shared budget unchanged.
    """
    seeded: dict[str, int] = {}
    for cid, cluster in clusters_by_id.items():
        asked = _prior_asked(cluster)
        if asked > 0:
            seeded[cid] = asked + 1
    return seeded


def _coverage_of(
    cluster: dict | None, keyword_ledger: list | None = None
) -> ClusterCoverage | None:
    """The API projection of a persisted cluster entry (facts only). A legacy
    cluster with no stored ``coverage`` is derived against ``keyword_ledger`` —
    the same derivation the analysis response applies, so both readers agree."""
    if not cluster or not cluster.get("id"):
        return None
    coverage = gap_coverage.stored_or_derived_coverage(cluster, keyword_ledger)
    return ClusterCoverage(
        cluster_id=str(cluster["id"]),
        coverage=coverage,
        open_concepts=[str(m) for m in (cluster.get("gaps") or []) if m],
        budget_remaining=gap_coverage.remaining_budget(
            cluster, INTERVIEW_MAX_QUESTIONS_PER_GAP
        ),
    )


async def _cluster_question(
    state: InterviewState,
    profile: dict,
    provider: LLMProvider,
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
    session_id: str | None = None,
    **kwargs,
) -> dict:
    """``question_generator_with_profile`` for the session's current gap, with
    the ADR-089 clause 6 input view: a MODE A cluster that earlier sessions
    already asked carries those exchanges (read from the referenced
    transcripts, :func:`_prior_exchanges`). ``prior_exchanges`` is passed only
    when there is one, so a first-time cluster's call is unchanged."""
    user_id = resolve_user_id(user_id, site="session._cluster_question")
    # RULING I-5: a queued re-ask shows the question the refusing answer
    # answered, word for word — no writer call, no new copy.
    reask = refusal_reask.reask_question(state)
    if reask:
        return {"question": reask, "choices": None}
    if state.get("mode") == "targeted":
        cluster_id = _current_gap_id(state)
        cluster = (state.get("gap_clusters_by_id") or {}).get(cluster_id) if cluster_id else None
        prior = await _prior_exchanges(
            db, cluster, user_id=user_id, exclude_session_id=session_id
        )
        if prior:
            kwargs["prior_exchanges"] = prior
    return await question_generator_with_profile(state, profile, provider, **kwargs)


def _members_named_by(
    answer: str, members: list[str], keyword_ledger: list[dict] | None
) -> set[str]:
    """The members ``answer`` literally names — ``surface_present`` (THE shared
    presence predicate, #122) over each matching ledger row's surface forms, or
    the member string itself. The same fact the #188 seam's eligibility check
    used until 2026-12-26."""
    from applire.services.keyword_ledger import _matches, _norm

    answer_norm = ats_norm(answer or "")
    if not answer_norm:
        return set()
    named: set[str] = set()
    for member in members:
        key = _norm(member)
        forms: list[str] = [member]
        for row in keyword_ledger or []:
            if not isinstance(row, dict):
                continue
            row_names = [row.get("concept") or "", *(row.get("surface_forms") or [])]
            if any(_norm(n) and key and _matches(key, _norm(n)) for n in row_names):
                forms.extend(str(n) for n in row_names if n)
        if any(surface_present(f, answer_norm) for f in forms if f):
            named.add(member)
    return named


def _only_mentioned(member: str, keyword_ledger: list[dict], judged: dict[str, str] | None) -> bool:
    """Did this turn's call say of every open row of *member* that the answer only mentions
    it, or shows something else? (``judged``: folded requirement -> kind.)"""
    from applire.prompts.new_evidence import fold

    kinds = [
        (judged or {}).get(fold(r.get("concept")))
        for r in gap_coverage._deciding_rows(member, gap_coverage._rows_for(member, keyword_ledger))
        if r.get("status") != "direct"
    ]
    return bool(kinds) and all(k in ("mention", "other") for k in kinds)


def _with_coverage(
    response: SessionMessageResponse, coverage: ClusterCoverage | None
) -> SessionMessageResponse:
    if coverage is not None:
        response.cluster_coverage = coverage
    return response


def _record_members(row: GapAnalysis, cluster: dict, current_gap: str) -> list[str]:
    """The cluster members the per-gap record classifies: the open members as
    the session's analysis row carries them, plus the session's copy (which
    ``filter_answered_concepts`` may have narrowed at session start), deduped
    by the ATS normal form, row first."""
    persisted = gap_coverage.cluster_by_id(row.gap_clusters, current_gap)
    members: list[str] = []
    seen: set[str] = set()
    for m in [*((persisted or {}).get("gaps") or []), *(cluster.get("gaps") or [])]:
        key = ats_norm(str(m or ""))
        if m and key and key not in seen:
            seen.add(key)
            members.append(str(m))
    return members


async def _judge_turn(
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    *,
    current_gap: str,
    updated_profile: dict,
    session_id: str,
    denial_recorded: bool,
    new_nos: list[str] | None = None,
) -> dict[str, str]:
    """What this answer changes on the comparison's requirements, before the per-gap record
    reads them (ADR-089 cl. 2 / ADR-100 cl. 9, amended 2026-12-26, ruling R2-5).

    1. A typed no (never a clicked one, F-3): the open members of the topic it rules out are closed
       (``coverage_judge.close_ruled_out_members``, 787:167). Raises nothing. The same call
       reads the open members of the other topics; what one of this turn's own nos
       (``new_nos``) rules out there is closed too (RULING RP-1).
    2. The profile entries the comparison has not read, against EVERY open and partly met
       requirement (``keyword_ledger.judge_turn_evidence``). One small call, none when the
       answer added no text. Raises only; rows and score are stored in this turn's commit.

    Until 2026-12-26 a requirement was met here when the answer contained its name, also in
    "I only pulled the list from it". Targeted sessions only. Returns what step 2 said per
    requirement (folded text: done, less, other, mention, none)."""
    gap_analysis_id = state.get("gap_analysis_id")
    if not gap_analysis_id or state.get("mode") != "targeted":
        return {}
    row = (
        await db.execute(
            select(GapAnalysis).where(GapAnalysis.id == uuid.UUID(str(gap_analysis_id)))
        )
    ).scalar_one_or_none()
    if row is None or not row.keyword_ledger:
        return {}
    from applire.services.keyword_ledger import judge_turn_evidence

    if denial_recorded:
        await _close_what_the_no_rules_out(
            state, row, db, provider, current_gap=current_gap, updated_profile=updated_profile,
            new_nos=new_nos or [],
        )
    return await judge_turn_evidence(row, updated_profile or {}, db, provider, session_id=session_id)


async def _close_what_the_no_rules_out(
    state: InterviewState, row: GapAnalysis, db: AsyncSession, provider: LLMProvider,
    *, current_gap: str, updated_profile: dict, new_nos: list[str],
) -> None:
    cluster = (state.get("gap_clusters_by_id") or {}).get(current_gap)
    if not isinstance(cluster, dict) or not cluster:
        return
    members = _record_members(row, cluster, current_gap)
    elsewhere = [
        str(m) for c in row.gap_clusters or []
        if new_nos and isinstance(c, dict) and c.get("id") != current_gap and not c.get("kind")
        for m in c.get("gaps") or []
    ]
    job = (
        await db.execute(select(JobAnalysis).where(JobAnalysis.id == row.job_analysis_id))
    ).scalar_one_or_none()
    if not (members or elsewhere) or job is None:
        return
    from applire.services.gap import _job_inputs
    from applire.services.interview.coverage_judge import close_ruled_out_members

    new_ledger, closed = await close_ruled_out_members(
        row.keyword_ledger, members,
        job_inputs=_job_inputs(job), profile_json=updated_profile or {}, provider=provider,
        elsewhere=elsewhere, by=new_nos,
    )
    if closed:
        if new_nos:
            closed_answer_undo.keep_rows(
                state, [r for r in row.keyword_ledger or [] if r.get("concept") in set(closed)])
        # Issue 859: a document generated while the call above ran may have raised other
        # rows on this ledger. Read it again under the lock and put only the rows this
        # turn moved onto it.
        await db.flush()
        await db.refresh(row, attribute_names=["keyword_ledger"], with_for_update=True)
        moved = {r.get("concept"): r for r in new_ledger if r.get("concept") in set(closed)}
        # ADR-061: every seam that stores a ledger checks the affirmative invariant.
        row.keyword_ledger, _violations = assert_claimable_backed(
            [moved.get(r.get("concept"), r) for r in row.keyword_ledger or []],
            updated_profile, seam="interview denial check",
        )
        await db.flush()


async def _record_cluster_turn(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    *,
    current_gap: str,
    answer: str,
    updated_profile: dict,
    recorded_limits: list[str] | None = None,
    scope_answer: str | None = None,
    charge: bool = True,
    judged: dict[str, str] | None = None,
) -> tuple[dict | None, list[str]]:
    """ADR-089 clauses 2 and 3 — after this turn's ledger seams: classify the
    cluster's open members against the session row's ledger and write the
    outcome onto the per-gap record, in the turn's own transaction
    (``record_turn_outcome`` flushes, never commits; ``send_message``'s one
    commit per turn persists it with the vault write and the transcript).

    Returns ``(recorded_cluster, follow_up_focus)``: the persisted cluster
    entry as written (``None`` when no analysis row carries the cluster — a
    legacy or MODE B session, which keeps its pre-ADR-089 behaviour), and the
    members a partial-coverage follow-up may ask about, in cluster order — the
    OPEN members this turn's answer does not name (ruling B-4, below). Also
    indexes the turn in
    ``state["cluster_turns"]`` so a later session can read the exchange
    (clause 6) — indexes only, never a copy of the text.
    """
    gap_analysis_id = state.get("gap_analysis_id")
    if not gap_analysis_id or state.get("mode") != "targeted":
        return None, []
    clusters_by_id = dict(state.get("gap_clusters_by_id") or {})
    cluster = clusters_by_id.get(current_gap)
    if not isinstance(cluster, dict) or not cluster:
        return None, []

    row = (
        await db.execute(
            select(GapAnalysis).where(GapAnalysis.id == uuid.UUID(str(gap_analysis_id)))
        )
    ).scalar_one_or_none()
    if row is None:
        return None, []

    # The members to classify: the cluster's open members as the session's own
    # analysis row carries them, plus the session's copy (which
    # `filter_answered_concepts` may have narrowed at session start). Reading
    # the row too means a member the filter dropped because it was already
    # `direct` is classified — and so moved to `covered` — instead of staying
    # listed as open on the record.
    members = _record_members(row, cluster, current_gap)
    if not members:
        return None, []

    denied_records = [
        d
        for d in ((updated_profile or {}).get("metadata") or {}).get("denied_concepts") or []
        if isinstance(d, dict) and d.get("concept")
    ]
    facts = gap_coverage.classify_members(members, row.keyword_ledger, denied_records)

    # The transcript index of this answered turn: the user message this turn
    # appended is the last one; the question it answers is the last assistant
    # message before it.
    messages = state.get("messages") or []
    a_idx = len(messages) - 1
    q_idx = next(
        (i for i in range(a_idx - 1, -1, -1) if (messages[i] or {}).get("role") == "assistant"),
        None,
    )
    if q_idx is not None and a_idx >= 0:
        state["cluster_turns"] = list(state.get("cluster_turns") or []) + [
            {"cluster_id": current_gap, "q": q_idx, "a": a_idx}
        ]

    recorded = await gap_coverage.record_turn_outcome(
        db,
        job_id=record.job_analysis_id,
        fallback_gap_analysis_id=uuid.UUID(str(gap_analysis_id)),
        cluster_id=current_gap,
        member_facts=facts,
        session_id=str(record.id),
        # B4 (delivery re-probe 2026-11-29): the reply to the no-example
        # follow-up answers a question of its own — it is not charged.
        charge=charge,
        user_id=record.user_id,
        recorded_limits=recorded_limits,
        scope_answer=scope_answer,
    )
    # The follow-up's focus (ruling B-4, ADR-089 clause 2 amended 2026-09-23):
    # the OPEN members this answer does NOT name. The #188 seam never moves an
    # already-claimable row — a Category B `partial`, a #260 liability — to
    # `direct`, so a member the candidate has JUST described can stay open on
    # the record until the completion recompute re-classifies it. Asking about
    # it again is the re-ask of what they just said (founder UAT 2026-09-23).
    # "Names it" is the seam's own eligibility fact — `surface_present` over
    # the member's ledger surface forms — and decides only what is ASKED next,
    # never coverage: the record stays strict (clause 2's own line). Ruling M-1
    # (2026-09-25): a literal read is only the CANDIDATE set — the drafting
    # call then judges which of them the answer covered in other words and
    # asks only about the rest (`_ask_partial_coverage_follow_up`).
    #
    # With no ledger on the row there is no evidence to classify against:
    # every member reads `open` by absence, which is no reason to ask again —
    # such a turn is charged and indexed, but never earns a partial-coverage
    # follow-up (the pre-ledger behaviour: advance).
    #
    # R2-5 (2026-12-26): a member the answer names AND the turn's call judged a mere mention
    # or something else is a candidate too: the name no longer meets it, so it may get the
    # topic's one follow-up. Whether the answer already said how far it went is the drafting
    # call's judgement (`_COVERED_IN_OTHER_WORDS_RULE`). Without a judgement B-4 stands.
    if row.keyword_ledger:
        named = {
            m for m in _members_named_by(answer, members, row.keyword_ledger)
            if not _only_mentioned(m, row.keyword_ledger, judged)
        }
        # R2-9 (Hazelnut build 4, felix Q7): a posting term the match does not
        # count (`requirement: false`, a ledger fact — G's
        # `member_is_requirement`) never earns a follow-up of its own. Round 2
        # spent a question on "Auditability" right after the candidate had
        # answered the topic, while the sidebar called it "a term from the
        # posting, not a counted requirement".
        open_members = [
            m for m in members
            if facts.get(m) == "open" and m not in named
            and gap_coverage.member_is_requirement(m, row.keyword_ledger)
        ]
    else:
        open_members = []
    if recorded is None:
        return None, open_members

    # Keep the session's own copy in step with the record's `outcome` and
    # `coverage` (the all-members readers, and the "asked before" fact the
    # question generator reads to keep the US265 nudge on the opening question
    # only). Its `gaps` are NOT narrowed here: the ADR-064 probe selection later
    # in this same turn matches the denied concept against the members the
    # question was ABOUT — narrowing first would hide a just-declined member
    # from it. The partial-coverage follow-up narrows them when it asks
    # (`_ask_partial_coverage_follow_up`).
    clusters_by_id[current_gap] = {
        **cluster,
        "outcome": recorded.get("outcome") or gap_coverage.empty_outcome(),
        "coverage": recorded.get("coverage") or "open",
    }
    state["gap_clusters_by_id"] = clusters_by_id
    # The in-session counter agrees with the record (clause 1): after this
    # turn, `outcome.asked` answered turns exist on the cluster.
    qpg = dict(state.get("questions_per_gap") or {})
    qpg[current_gap] = max(int(qpg.get(current_gap, 1)), _prior_asked(recorded))
    state["questions_per_gap"] = qpg
    return recorded, open_members


def _with_choice_presentation(response, state: dict):
    """UAT-2b/2c (ADR-064 amended 2026-11-08) — fill the additive
    ``choice_asks`` / ``choice_unmentioned`` of a turn response from what the
    question generator recorded for exactly these ``choices``
    (``choice_grounding.choice_presentation``; facts, no judgement). One seam
    for every door: the create and message wrappers and the resumed response."""
    asks, unmentioned = choice_presentation(state, getattr(response, "choices", None))
    response.choice_asks = asks
    response.choice_unmentioned = unmentioned
    return response


def _position_model(position: dict | None) -> QuestionPosition | None:
    return QuestionPosition(**position) if position else None


def _with_question_position(response, state: dict):
    """TF-9 — fill the additive ``position`` of a create/turn response: the
    position recorded with exactly the question this response carries
    (``question_position.bound_position``); None for any other question."""
    question = getattr(response, "question", None) or getattr(response, "first_question", None)
    position = bound_position(state, question) if not getattr(response, "complete", False) else None
    response.position = _position_model(position)
    return response


async def create_session(
    request: SessionCreateRequest,
    db: AsyncSession,
    provider: LLMProvider,
    *,
    user_id: uuid.UUID | None = None,
) -> SessionCreateResponse:
    """Create (or resume) a session — the one door wrapper that adds the
    UAT-2b/2c choice presentation to whichever create path answered."""
    response = await _create_session(request, db, provider, user_id=user_id)
    uid = resolve_user_id(user_id, site="session.create_session")
    record = await owned_row(db, InterviewSession, response.session_id, uid)
    if record is not None:
        if response.choices:
            _with_choice_presentation(response, dict(record.state or {}))
        _with_question_position(response, dict(record.state or {}))
        # #856 RULING M-5a — whether the switch belongs under the first question.
        response.no_figure_allowed = record.status != "complete" and _no_figure_allowed(record.state)
        _with_closed_answers(response, record)
        if (record.state or {}).get(closed_answer_undo.STATE_KEY):
            profile = await _load_profile(record.state["profile_id"], db)
            response.closed_no_open, response.closed_no_requirements = (
                await closed_answer_undo.open_receipt(db, record, profile.profile_json)
            )
    return response


def _with_closed_answers(response, record: InterviewSession) -> None:
    """ADR-089 am. 2026-12-26 — which closed answers belong under the question
    on screen, and what "does not apply" would record."""
    live = record.status != "complete"
    response.closed_answers, response.closed_answer_concepts = closed_answers.offered(
        record.state, gap_question=live and _no_figure_allowed(record.state),
        any_question=live and _interview_question(record.state),
    )


async def _create_session(
    request: SessionCreateRequest,
    db: AsyncSession,
    provider: LLMProvider,
    *,
    user_id: uuid.UUID | None = None,
) -> SessionCreateResponse:
    from applire.services.profile import get_profile_for_user

    job_id = request.job_id
    uid = resolve_user_id(user_id, site="session.create_session")

    # Resolve the shared posting. Posting ACCESS (ADR-092 cl. 5c) is the door's
    # check (routers/session.py, the MCP tools) — everything read for the user
    # below is owner-keyed.
    job_result = await db.execute(
        select(JobAnalysis).where(
            JobAnalysis.id == job_id,
            JobAnalysis.deleted_at.is_(None),
        )
    )
    job = job_result.scalar_one_or_none()
    if job is None:
        raise LookupError(f"Job analysis {job_id} not found")

    # Resolve the caller's profile (may be None for MODE B)
    profile_record = await get_profile_for_user(db, uid)

    # --- Mode resolution ---
    if request.mode is not None:
        resolved_mode = request.mode
    else:
        resolved_mode = _auto_detect_mode(profile_record)

    # Resolve conversation language once per request (ADR-038, amended 2026-08-01)
    lang = await get_conversation_language(db, job_id=job.id, user_id=uid)

    # --- Micro-session: target_gap scopes to a single gap (Gap-Click mode, 19.9) ---
    # #627 — target_gap alone is authoritative: a caller naming one specific
    # cluster always gets that cluster's micro-session, regardless of how
    # `mode` resolves. _create_micro_session below never consults
    # resolved_mode at all (it hardcodes mode="targeted" on the record it
    # builds), so gating this branch on `resolved_mode == "targeted"` served
    # no purpose but to trap a caller that sends target_gap without ALSO
    # remembering an explicit mode="targeted" — silently falling through to
    # the idempotency branch below instead of the requested gap.
    if request.requirement_concepts:
        return await _create_requirement_session(
            job_id, profile_record, request.requirement_concepts, db, provider, lang, user_id=uid
        )
    if request.target_gap:
        return await _create_micro_session(
            job_id, job, profile_record, request.target_gap, db, provider, lang, user_id=uid
        )

    # --- Idempotency: return existing active session if one exists for this job ---
    existing = await _get_active_session(job_id, db, user_id=uid)
    if existing is not None:
        # #627 — a Gap-Click micro-session that the user opened and then
        # closed WITHOUT answering stays `active` forever: send_message is
        # the only thing that ever completes it, and closing the panel/tab
        # never calls it (Cancel/close is local-only UI state). A later
        # GENERIC request (no target_gap — "start the/an interview") must
        # not resume that orphaned single question as if it were the
        # freshly requested interview. Retire it exactly the way
        # _create_micro_session retires a stale active session when IT
        # supersedes one, then fall through to a real create. An unanswered
        # micro-session never reached reconcile_interview_turn, so nothing is
        # lost by retiring it — there is no vault write to preserve.
        # is_micro_session (not hard_ceiling==1 directly) so an operator who
        # overrides interview_max_questions_targeted/_guided down to 1 never
        # has a real full interview misidentified and retired here.
        if is_micro_session(existing):
            existing.status = "complete"
            existing.updated_at = datetime.now(timezone.utc)
            await db.flush()
        else:
            return _resumed_response(existing)

    try:
        # --- MODE A: Targeted Gap-Fill ---
        if resolved_mode == "targeted":
            return await _create_targeted_session(
                job_id, job, profile_record, db, provider, lang, user_id=uid
            )

        # --- MODE B: Guided Build ---
        return await _create_guided_session(
            job_id, job, profile_record, db, provider, lang, user_id=uid
        )
    except IntegrityError:
        # Lost a create race: a concurrent request (e.g. React StrictMode
        # double-fire) committed its session after our idempotency check but
        # before our insert.  The unique active-per-job index rejected ours —
        # return the winner instead of surfacing a 500.
        await db.rollback()
        winner = await _get_active_session(job_id, db, user_id=uid)
        if winner is None:
            raise
        return _resumed_response(winner)


def _resumed_response(
    existing: InterviewSession, *, estimated_questions: int | None = None
) -> SessionCreateResponse:
    state: InterviewState = dict(existing.state)
    gaps_total = len(state.get("critical_gaps", []))
    gaps_remaining = gaps_total - state.get("current_gap_index", 0)
    # A resumed Gap-Click micro-session reports its cluster's remaining budget,
    # the same figure a fresh one reports (ADR-089 clause 1) — not the
    # ceiling-midpoint estimate a full interview uses.
    estimated = (
        estimated_questions
        if estimated_questions is not None
        else _estimated_questions(existing.mode, existing.hard_ceiling)
    )
    current_q = state.get("current_question", "")
    current_choices = state.get("current_choices")
    # `resumed` must reflect genuine in-progress work, not mere session
    # pre-existence (issue #44).  The onboarding overlay pre-creates the guided
    # session before routing to /interview, so the interview page's own
    # idempotent create call always lands here — but the user has answered
    # nothing yet.  A freshly created session sits at questions_asked == 1 (first
    # question generated, zero answers); only once the user has answered at least
    # one question (questions_asked > 1) is there somewhere to "continue from".
    real_questions_asked = state.get("questions_asked", existing.questions_asked) or 1
    answered = real_questions_asked > 1
    return SessionCreateResponse(
        session_id=existing.id,
        mode=existing.mode,
        first_question=current_q,
        question=current_q,
        estimated_questions=estimated,
        # The record's own persisted ceiling — the single source of truth,
        # rather than re-deriving it from mode (issue #245).
        hard_ceiling=existing.hard_ceiling,
        gaps_total=gaps_total,
        gaps_remaining=gaps_remaining,
        choices=current_choices,
        resumed=answered,
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
        review_section=_review_item_section(state, _current_gap_id(state)),
        review_item=_review_item(state, _current_gap_id(state)),
        current_conflict=_current_conflict(state),
        follow_up_used=_follow_up_used(state),
        # #259 run-4 finding 9 — the real server-tracked count, so a page
        # refresh restores "N of up to M" instead of resetting to "1 of…".
        questions_asked=real_questions_asked,
        follow_up_concepts=list(state.get("follow_up_concepts") or []) or None,
        pending_confirmations=_resumed_confirmation(state, current_q, current_choices),
        **dict(zip(("choice_asks", "choice_unmentioned"), choice_presentation(state, current_choices))),
    )


def _resumed_confirmation(state: InterviewState, question: str, choices) -> list[ConfirmationPrompt] | None:
    """#856 delivery finding 9: the confirmation a resumed session waits on, as the
    turn response carried it. Rendered as it was asked (``current_question`` /
    ``current_choices`` are the confirmation's own question and options in the
    conversation's language), with the parked context and keys, so the page
    shows the confirmation card and knows its family after a reload."""
    parked = state.get("pending_interview_confirmation") if state.get("resolving_confirmation") else None
    if not isinstance(parked, dict) or not question or not choices:
        return None
    return [ConfirmationPrompt(
        question=question,
        options=list(choices),
        context=dict(parked.get("context") or {}),
        option_keys=list(parked.get("option_keys") or []),
    )]


def _kind_option(cluster: dict | None, message: str) -> str | None:
    """MD-Q5 (1): on a leadership-kind turn, the option the answer names — the
    Q1 module's exact-label match; any other text is ``own_words`` and is never
    interpreted. ``None`` on every other turn."""
    if not is_leadership_kind_cluster(cluster):
        return None
    from applire.services.interview.scope_question import closed_reply_is_question
    from applire.services.profile.leadership_kind import option_for_answer

    if closed_reply_is_question(message) and not cluster.get("reask"):
        # NF-10 — "Fachliche Anleitung – 38 Personen?" asks, it does not
        # answer: no kind and no own-words record (the kind is asked once per
        # role, ever); the ask comes back once. On the re-ask it settles as
        # the person's own words, like any other reply there.
        return None
    return option_for_answer(message)


async def _record_kind_answer(
    db: AsyncSession,
    record: InterviewSession,
    profile_record: MasterProfile,
    cluster: dict | None,
    option: str,
    message: str,
) -> bool:
    """Write the kind answer for the cluster's ONE role through the Q1 writer's
    op, in THIS turn's transaction (``commit_ops`` flushes; the turn's own
    commit persists it with the rest — the denial-escalation precedent above).
    Runs after a successful reconcile, so an own-words answer that is "not
    saved" (R2-13) records nothing either. Returns the commit (NF-1: its
    ``changes`` say whether the vault moved); None when the role is gone."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.interview.scope_question import kind_cluster_entry
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.leadership_kind import (
        ANSWER_INTAKE,
        LeadershipKindEntryNotFound,
        find_entry,
        leadership_kind_op,
        parse_kind_answer,
    )

    entry = kind_cluster_entry(cluster)
    args = {
        "entry_id": str(entry.get("entry_id") or ""),
        "company": str(entry.get("company") or ""),
        "role": str(entry.get("role") or ""),
    }
    try:
        find_entry(MasterProfileData.model_validate(profile_record.profile_json), **args)
    except (LeadershipKindEntryNotFound, LookupError):
        logger.info("leadership-kind answer: the role is no longer in the vault — nothing recorded")
        clog.debug(
            "leadership-kind answer: the role %r is no longer in the vault — nothing recorded",
            kind_entry_key(entry),
        )
        return None
    return await commit_ops(
        db,
        [leadership_kind_op(args["entry_id"], option, answer=message,
                            company=args["company"], role=args["role"], source="interview",
                            # Q3-2 / Q8-2: the number the same answer confirmed or gave.
                            team_size=parse_kind_answer(message)[1] if option != "own_words" else None)],
        CommitProvenance(source="interview", intake=ANSWER_INTAKE,
                         session_id=str(record.id), actor="candidate"),
        record=profile_record,
        grounding=None,
        snapshot=None,
    )


async def _record_no_figure_switch(
    db: AsyncSession,
    record: InterviewSession,
    profile_record: MasterProfile,
    turn: object,
    *,
    message: str,
    question: str | None,
    cluster: dict | None,
    door: str,
) -> dict:
    """#856 RULING M-5a / MD-GB11 — the switch, through the committer.

    The lines THIS answer wrote (per entry) are noted directly, except a line
    that itself carries a figure (MD-GB11 2: never "no figure"). When the
    answer wrote no line, the switch writes nothing by itself (MD-GB11 1): the
    held lines that carry no figure and name a gap concept as a whole word or
    are restated by the answer (``no_figure.restates``) are put to the person in
    the ``no_figure`` confirmation, and only their choice writes. ``{"works": [...]}``, or ``{"works": [], "reason": ...}`` with
    ``figure_in_answer`` / ``asked`` / ``no_work_in_answer``."""
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile import no_figure as nf
    from applire.services.profile.reconcile.confirmations import no_figure_confirmation
    from applire.services.profile.reconcile.ops import RecordNoFigure

    source = door if door in ("interview", "gap", "agent") else "interview"
    provenance = CommitProvenance(source="interview", intake="no_figure_switch",
                                  session_id=str(record.id), actor="candidate")
    written: dict[str, list[str]] = {}
    for change in getattr(turn, "changes", None) or []:
        section = getattr(change, "section", None)
        field = getattr(change, "field", None)
        if section in ("work_experience", "projects") and field in ("responsibilities", "achievements"):
            values = change.new_value if isinstance(change.new_value, list) else [change.new_value]
            entity = getattr(change, "entity_id", None)
            if entity:
                written.setdefault(str(entity), []).extend(
                    str(v) for v in values if isinstance(v, str) and v.strip()
                )
    if written:
        by_entry = {e: [w for w in dict.fromkeys(ws) if not nf.carries_figure(w)] for e, ws in written.items()}
        by_entry = {e: ws for e, ws in by_entry.items() if ws}
        if not by_entry:
            logger.info("no_figure switch: every line the answer wrote carries a figure — nothing noted "
                        "(session=%s, MD-GB11)", record.id)
            return {"works": [], "reason": "figure_in_answer"}
        ops = [
            RecordNoFigure(
                entry_id=entry_id, works=works, statement=message.strip(),
                question=question or None, source=source, session_id=str(record.id),
            )
            for entry_id, works in by_entry.items()
        ]
        await commit_ops(db, ops, provenance, record=profile_record, grounding=None, snapshot=None)
        return {"works": [w for o in ops for w in o.works]}
    concepts = [str(c).strip() for c in (cluster or {}).get("gaps") or [] if str(c).strip()]
    candidates = nf.switch_candidates(profile_record.profile_json or {}, concepts, answer=message)
    works: list[str] = []
    entry_ids: list[str] = []
    for entry_id, lines in candidates.items():
        for line in lines:
            if line not in works:
                works.append(line)
                entry_ids.append(entry_id)
    if not works:
        logger.info("no_figure switch: the answer names no work Applire holds — nothing noted (session=%s)", record.id)
        return {"works": [], "reason": "no_work_in_answer"}
    statement = message.strip()
    ask = no_figure_confirmation(context={
        "kind": "no_figure",
        "answer_key": nf.answer_key(works, statement),
        "works": works,
        "statement": statement,
        "entry_id": entry_ids[0],
        "entry_ids": entry_ids,
        "question": question or None,
        "door": source,
        "session_id": str(record.id),
    })
    result = await commit_ops(db, [ask], provenance, record=profile_record, grounding=None, snapshot=None)
    pending = getattr(turn, "pending_confirmations", None)
    if isinstance(pending, list):
        pending.extend(c for c in result.pending_confirmations
                       if c.confirmation_id not in {p.confirmation_id for p in pending})
    return {"works": [], "reason": "asked"}


async def _record_size_decision(
    db: AsyncSession,
    record: InterviewSession,
    profile_record: MasterProfile,
    cluster: dict | None,
    decision: str,
) -> bool:
    """Q8-6 — write the person's exact closed answer to a size follow-up
    ("Auf N ändern" / "So lassen") through the committer, in THIS turn's
    transaction. None when the record is gone (the bullet was edited or the
    role merged meanwhile): nothing is written. Otherwise the commit."""
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import ResolveSizeCorrection
    from applire.services.profile.size_correction import SizeCorrectionNotFound

    item = (cluster or {}).get("entry") or {}
    try:
        return await commit_ops(
            db,
            [ResolveSizeCorrection(entry_id=str(item.get("entry_id") or ""),
                                   text=str(item.get("text") or ""), decision=decision)],
            CommitProvenance(source="interview", intake="size_correction_answer",
                             session_id=str(record.id), actor="candidate"),
            record=profile_record,
            grounding=None,
            snapshot=None,
        )
    except SizeCorrectionNotFound:
        logger.info("size follow-up: the record is gone — nothing recorded (session=%s)", record.id)
        return None


async def _record_replace_decision(
    db: AsyncSession,
    record: InterviewSession,
    profile_record: MasterProfile,
    cluster: dict | None,
) -> bool:
    """WP-V — "Ersetzen" / "Replace": the proposal replaces the held bullet
    through the committer, in THIS turn's transaction, with the "Ersetzt" line
    and its undo (Q3-4 / Q8-3); the turn's own new bullet, whose facts the
    proposal carries, goes with it (``ReplaceBullet.absorbed``). "Beide
    behalten" writes nothing: both bullets are already stored. Returns the
    commit (empty ``changes`` when the held bullet is gone meanwhile)."""
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import ReplaceBullet

    item = (cluster or {}).get("entry") or {}
    field = item.get("field")
    if field not in ("responsibilities", "achievements") or not item.get("proposal"):
        return None
    return await commit_ops(
        db,
        [ReplaceBullet(
            entry_id=str(item.get("entry_id") or ""), field=field,
            old=str(item.get("held") or ""), new=str(item.get("proposal")),
            absorbed=str(item.get("new") or "") or None,
        )],
        CommitProvenance(source="interview", intake="bullet_replace_answer",
                         session_id=str(record.id), actor="candidate"),
        record=profile_record,
        grounding=None,
        snapshot=None,
    )


def _turn_wrote(turn) -> bool:
    """NF-1 (adv/vault re-probe) — the turn changed the vault, by its reconcile
    (``addressed``) or by a closed answer (``decided``). Read with ``getattr``:
    the deferred follow-up builds a plain namespace turn (783:179)."""
    return bool(getattr(turn, "addressed", False) or getattr(turn, "decided", False))


def _kind_option_turn(profile_record: MasterProfile):
    """The turn result of an option answer: the vault as the writer left it, no
    reconcile call (the option IS the answer)."""
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult

    return InterviewTurnResult(
        profile_dict=dict(profile_record.profile_json or {}), changes=[], addressed=False,
    )


async def _kind_asked_keys(db: AsyncSession, user_id: uuid.UUID) -> set[str]:
    """L5 (MD-Q3): every role an earlier session of this person put the
    leadership-kind ask to (``state[KIND_ASKED_STATE_KEY]``, written when the ask
    is answered) — across jobs, so the ask is made at most once per person and role."""
    rows = (
        await db.execute(
            select(InterviewSession.state).where(InterviewSession.user_id == user_id)
        )
    ).scalars().all()
    keys: set[str] = set()
    for state in rows:
        if isinstance(state, dict):
            keys.update(str(k) for k in state.get(KIND_ASKED_STATE_KEY) or [] if k)
    return keys


#: Wave-1b: a full targeted interview re-plans the leadership-kind ask after
#: each answered cluster (set at creation; a session without it never re-plans).
KIND_REPLAN_STATE_KEY = "kind_replan"


async def _replan_leadership_kind(
    state: dict, profile_json: dict | None, db: AsyncSession, user_id: uuid.UUID,
    current_idx: int,
) -> None:
    """Wave-1b delivery run: Katrin's import stored no ``team_size`` (her CV says
    "zwei Werkstudierende"), so the kind ask planned at session creation had no
    role to ask about; her leadership answer (the last cluster) then recorded the
    headcount and the interview completed without asking its kind. After every
    answered cluster of a full targeted interview, the plan is re-run against the
    profile as it NOW stands: a role that has newly become sized gets its ask,
    queued right after the current cluster (never at an index already passed),
    with one question added to the budget. Same planner, same once-per-person-and-role
    bound (``plan_leadership_kind`` + the asked keys of this and earlier sessions)."""
    if not state.get(KIND_REPLAN_STATE_KEY):
        return
    ids = list(state.get("critical_gaps") or [])
    by_id = dict(state.get("gap_clusters_by_id") or {})
    cats = dict(state.get("gap_categories") or {})
    asked = {*(state.get(KIND_ASKED_STATE_KEY) or []), *await _kind_asked_keys(db, user_id),
             *(state.get(closed_answers.KIND_SKIPPED_KEY) or [])}
    new_ids, new_cats, new_by_id = plan_leadership_kind(
        ids, cats, by_id, profile_json, already_asked=asked
    )
    added = [cid for cid in new_ids if cid not in ids]
    if not added:
        return
    kept = [cid for cid in new_ids if cid not in added]
    at = max(current_idx + 1, min(new_ids.index(cid) for cid in added))
    state["critical_gaps"] = [*kept[:at], *added, *kept[at:]]
    state["gap_categories"] = new_cats
    state["gap_clusters_by_id"] = new_by_id
    state["hard_ceiling"] = int(state.get("hard_ceiling") or 0) + len(added)


async def _create_targeted_session(
    job_id: uuid.UUID,
    job: JobAnalysis,
    profile_record: MasterProfile | None,
    db: AsyncSession,
    provider: LLMProvider,
    lang: str = "en",
    *,
    user_id: uuid.UUID | None = None,
) -> SessionCreateResponse:
    user_id = resolve_user_id(user_id, site="session._create_targeted_session")
    if profile_record is None:
        raise LookupError(
            "No profile found — upload a CV first, or use mode='guided' to build from scratch"
        )

    # Lazy gap analysis — the owner's newest analysis of the shared posting
    gap_result = await db.execute(
        select(GapAnalysis)
        .where(
            GapAnalysis.job_analysis_id == job_id,
            GapAnalysis.user_id == user_id,
            GapAnalysis.deleted_at.is_(None),
        )
        .order_by(GapAnalysis.created_at.desc())
        .limit(1)
    )
    gap_analysis = gap_result.scalar_one_or_none()
    if gap_analysis is None:
        gap_response = await analyze_gaps(job_id, db, provider, user_id=user_id)
        ga_result2 = await db.execute(
            select(GapAnalysis).where(GapAnalysis.id == gap_response.id)
        )
        gap_analysis = ga_result2.scalar_one()

    # #274/#284/#273, amended 2026-12-25 (issue 859, ADR-048): before the question plan is
    # built, the ledger is brought up to the CURRENT profile. Entries written since the
    # comparison, through whatever door, are judged once by a small model call; a word
    # found in the profile raises nothing. The same function as the document seams, so the
    # score is stored with the ledger. ADR-061's invariant runs inside it.
    from applire.services.keyword_ledger import refresh_persist_and_rescore

    await refresh_persist_and_rescore(
        gap_analysis, profile_record.profile_json, db,
        seam="interview start", provider=provider, job=job,
    )

    # #259 — pass the profile so gap_detector can promote a JD-required
    # keyword-only/unquantified concept ahead of nice-to-have breadth within
    # its C/B bucket (services/interview/sufficiency.cluster_needs_priority).
    cluster_ids, cluster_categories, clusters_by_id = gap_detector(
        gap_analysis, profile=profile_record.profile_json
    )

    # #273/#284 — gap_analysis.gap_clusters is a clustering-LLM snapshot that
    # is never recomputed when the ledger is later upgraded (through the
    # judgement of new text just above, THIS session's own #188 write path on a
    # resumed session, or submit_claims). Drop/narrow any cluster whose
    # concepts the ledger now shows as genuinely "direct" — never re-ask a
    # requirement the vault already answers.
    cluster_ids, cluster_categories, clusters_by_id = filter_answered_concepts(
        cluster_ids, cluster_categories, clusters_by_id, gap_analysis.keyword_ledger
    )

    # ADR-089 clause 6 — the full interview honours the per-gap record: a
    # cluster whose coverage is `covered`/`declined`, or whose budget an
    # earlier door (Gap-Click, resolve_gap, an earlier interview) already
    # spent, is not asked again. `is_askable` is the one predicate; the
    # budget the rest get is what the record leaves them (seeded below).
    askable_ids = [
        cid
        for cid in cluster_ids
        # R2-10: the row's ledger rides along, so a topic of posting terms
        # only (no counted requirement) is never planned.
        if gap_coverage.is_askable(
            clusters_by_id[cid], INTERVIEW_MAX_QUESTIONS_PER_GAP, gap_analysis.keyword_ledger or []
        )
    ]
    if len(askable_ids) != len(cluster_ids):
        logger.info(
            "targeted session plan for job %s: skipped %d cluster(s) the per-gap "
            "record marks covered/declined, budget-spent or left open "
            "(ADR-089 clause 6, ruling K-1): %s",
            job_id,
            len(cluster_ids) - len(askable_ids),
            [label(cid) for cid in cluster_ids if cid not in askable_ids],
        )
    skipped_by_record = len(cluster_ids) - len(askable_ids)
    cluster_ids = askable_ids
    cluster_categories = {cid: cluster_categories[cid] for cid in cluster_ids}
    clusters_by_id = {cid: clusters_by_id[cid] for cid in cluster_ids}

    # Founder ruling Q-2 (COORD Q1→Q2, WP-Q2): ONE separate ask for the kind of
    # leadership behind a known team size — after the team-size scope question,
    # else at the end, whatever the posting (delivery re-run 2026-11-15). A full interview only
    # (a Gap-Click micro-session never carries it); the answer is reconciled like
    # any answer and the turn advances.
    if cluster_ids:
        cluster_ids, cluster_categories, clusters_by_id = plan_leadership_kind(
            cluster_ids, cluster_categories, clusters_by_id, profile_record.profile_json,
            already_asked=await _kind_asked_keys(db, user_id),
        )

    # US163: prepend any open deferred Tier-1 gate ahead of the JD gaps —
    # mandatory and job-irrelevant.
    gate_ids, gate_categories, gate_by_id = await _pending_gate_clusters(
        db, lang, _account_name(profile_record), user_id=user_id
    )
    critical_gaps = gate_ids + cluster_ids
    gap_categories = {**cluster_categories, **gate_categories}
    gap_clusters_by_id = {**clusters_by_id, **gate_by_id}

    # ADR-080 — the budget is derived from the plan THIS session will walk, so it
    # is computed here: after `filter_answered_concepts` narrowed the clustering
    # snapshot and after the US163 gates were prepended. Deriving it from the raw
    # `gap_analysis.gap_clusters` instead would buy questions for clusters the
    # session has already decided not to ask. This is the call site #646 is about:
    # ADR-029 targets 5-12 clusters and the budget was a flat 12.
    hard_ceiling = derive_hard_ceiling(
        len(critical_gaps), cap=settings.interview_max_questions_targeted
    )

    if not critical_gaps:
        state: InterviewState = _build_state(
            mode="targeted",
            job_id=job_id,
            gap_analysis_id=gap_analysis.id,
            profile_id=profile_record.id,
            critical_gaps=[],
            gap_categories={},
            gap_clusters_by_id={},
            current_question="",
            hard_ceiling=hard_ceiling,
        )
        record = _make_session_record(
            job_id=job_id,
            gap_analysis_id=gap_analysis.id,
            profile_id=profile_record.id,
            user_id=profile_record.user_id,
            mode="targeted",
            status="complete",
            state=state,
            hard_ceiling=hard_ceiling,
        )
        db.add(record)
        await db.commit()
        await db.refresh(record)
        # #166: "strong match" is only honest when there really are NO critical
        # gaps. has_clustering_input() mirrors cluster_gaps()'s OWN augmented
        # input (persisted category_c PLUS keyword-only honest gaps, #166
        # Important-1) — checking raw category_c alone missed the case where
        # category_c is empty but keyword-only honest gaps were non-empty, so
        # clustering had real input yet still produced nothing askable. When
        # that shared predicate says there was something to cluster, clustering
        # silently failed (JSON-object-mode parse loss, or the keyword-only path)
        # — telling the candidate they're a strong match is a dangerous lie.
        # Emit an honest fallback instead.
        if skipped_by_record:
            # ADR-089 — nothing failed: every cluster the analysis holds has
            # already been worked (covered, declined, or its per-gap budget
            # spent in an earlier door). Saying "strong match" or "clustering
            # failed" would both be false.
            no_gaps_msg = gap_record_copy("all_worked", lang)
        elif has_clustering_input(gap_analysis):
            logger.warning(
                "targeted session %s: clustering had input (category_c=%d) but no "
                "askable clusters/gates — clustering likely failed; emitting honest "
                "fallback",
                record.id,
                len(gap_analysis.category_c or []),
            )
            no_gaps_msg = (
                "The gap interview is currently unavailable — "
                "you can proceed to CV generation."
            )
        else:
            no_gaps_msg = "No critical gaps identified — your profile is a strong match!"
        return SessionCreateResponse(
            session_id=record.id,
            mode="targeted",
            first_question=no_gaps_msg,
            question=no_gaps_msg,
            estimated_questions=0,
            hard_ceiling=0,
            gaps_total=0,
            gaps_remaining=0,
        )

    state = _build_state(
        mode="targeted",
        job_id=job_id,
        gap_analysis_id=gap_analysis.id,
        profile_id=profile_record.id,
        critical_gaps=critical_gaps,
        gap_categories=gap_categories,
        gap_clusters_by_id=gap_clusters_by_id,
        current_question="",
        hard_ceiling=hard_ceiling,
    )
    state["gate_clusters"] = gate_by_id
    state[KIND_REPLAN_STATE_KEY] = True
    # ADR-089 clause 1 — each planned cluster starts from the budget the
    # cross-session record leaves it.
    state["questions_per_gap"] = _seed_questions_per_gap(clusters_by_id)

    first_cluster_id = critical_gaps[0]
    gate_entry = gate_by_id.get(first_cluster_id)
    if gate_entry is not None:
        first_question = gate_entry["question"]
        first_choices = gate_entry["choices"]
    else:
        first_category = gap_categories.get(first_cluster_id)
        q_data = await _cluster_question(
            state, profile_record.profile_json, provider, db,
            user_id=user_id,
            gap_category=first_category, lang=lang,
        )
        first_question = q_data["question"]
        first_choices = q_data["choices"]
    state["current_question"] = first_question
    state["current_choices"] = first_choices
    state["messages"].append({"role": "assistant", "content": first_question})
    state["questions_asked"] = 1

    record = _make_session_record(
        job_id=job_id,
        gap_analysis_id=gap_analysis.id,
        profile_id=profile_record.id,
        user_id=profile_record.user_id,
        mode="targeted",
        status="active",
        state=state,
        hard_ceiling=hard_ceiling,
        questions_asked=1,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    return SessionCreateResponse(
        session_id=record.id,
        mode="targeted",
        first_question=first_question,
        question=first_question,
        estimated_questions=_estimated_questions("targeted", hard_ceiling),
        hard_ceiling=hard_ceiling,
        gaps_total=len(critical_gaps),
        gaps_remaining=len(critical_gaps),
        choices=first_choices,
        current_gap_id=first_cluster_id,
    )


async def _create_guided_session(
    job_id: uuid.UUID,
    job: JobAnalysis,
    profile_record: MasterProfile | None,
    db: AsyncSession,
    provider: LLMProvider,
    lang: str = "en",
    *,
    user_id: uuid.UUID | None = None,
) -> SessionCreateResponse:
    user_id = resolve_user_id(user_id, site="session._create_guided_session")
    # MODE B can start without a profile — create an empty stub if needed.
    #
    # #480 PR 8: the row is created by the vault's own write module, inside the
    # ADR-063 clause-6 token, instead of by a `MasterProfile(profile_json={})`
    # here — the third of the three keyword-argument constructors, and the one
    # that would have made PR 9's strict guard break Mode B outright.
    #
    # It is still EMPTY, byte for byte. This session has learned nothing yet:
    # the stub exists so the session has a `profile_id` to point at, and giving
    # it a metadata block, a completeness score and an enrichment record would
    # be the committer claiming a change to a vault where nothing has happened.
    # The first answer is the first real write, and it goes through `commit_ops`
    # like every other interview turn.
    if profile_record is None:
        from applire.services.profile.commit import create_profile_record

        profile_record = await create_profile_record(db, user_id=user_id)

    sections = gap_detector_mode_b(job)
    job_context = {
        "role_title": await _posting_role_title(db, job, user_id),
        "seniority_level": job.seniority_level or "",
    }

    # US163: an open deferred gate blocks even a from-scratch guided build.
    gate_ids, gate_categories, gate_by_id = await _pending_gate_clusters(
        db, lang, _account_name(profile_record), user_id=user_id
    )
    critical_gaps = gate_ids + sections

    # ADR-080 — same derivation as every other mode plan.
    #
    # This comment used to say the MODE B derivation REPRODUCES the historical
    # constant: 7 core sections plus up to 2 JD-signalled ones, so an ungated
    # 9-section plan derives 2*9+2 = 20, exactly INTERVIEW_HARD_CEILING_GUIDED.
    # That coincidence was the evidence in ADR-080 that the formula is the law
    # the system had been following unevenly — and it ENDED on 2026-09-08, when
    # ADR-028's amendment dropped `professional_summary` from
    # `_MODE_B_CORE_SECTIONS` (epic #683). Six core sections plus up to two
    # signalled ones derives 2*8+2 = 18; the constant stays 20 and is now what
    # ADR-080 clause 4 says it is — the operator's cap, applied after the
    # derivation, not the budget. One section fewer costs two questions of
    # budget, which is exactly what the formula is for; the constant is not
    # re-tuned to hide the change.
    hard_ceiling = derive_hard_ceiling(
        len(critical_gaps), cap=settings.interview_max_questions_guided
    )

    state: InterviewState = _build_state(
        mode="guided",
        job_id=job_id,
        gap_analysis_id=None,
        profile_id=profile_record.id,
        critical_gaps=critical_gaps,
        gap_categories=gate_categories,
        gap_clusters_by_id=gate_by_id,
        current_question="",
        hard_ceiling=hard_ceiling,
    )
    state["gate_clusters"] = gate_by_id

    first_cluster_id = critical_gaps[0]
    gate_entry = gate_by_id.get(first_cluster_id)
    if gate_entry is not None:
        first_question = gate_entry["question"]
        first_choices = gate_entry["choices"]
    else:
        q_data = await question_generator_with_profile(
            state,
            profile_record.profile_json,
            provider,
            gap_category=None,
            job_context=job_context,
            lang=lang,
        )
        first_question = q_data["question"]
        first_choices = None
    state["current_question"] = first_question
    state["current_choices"] = first_choices
    state["messages"].append({"role": "assistant", "content": first_question})
    state["questions_asked"] = 1

    record = _make_session_record(
        job_id=job_id,
        gap_analysis_id=None,
        profile_id=profile_record.id,
        user_id=profile_record.user_id,
        mode="guided",
        status="active",
        state=state,
        hard_ceiling=hard_ceiling,
        questions_asked=1,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    return SessionCreateResponse(
        session_id=record.id,
        mode="guided",
        first_question=first_question,
        question=first_question,
        estimated_questions=_estimated_questions("guided", hard_ceiling),
        hard_ceiling=hard_ceiling,
        gaps_total=len(critical_gaps),
        gaps_remaining=len(critical_gaps),
        choices=first_choices,
        current_gap_id=first_cluster_id,
    )


async def _create_micro_session(
    job_id: uuid.UUID,
    job: JobAnalysis,
    profile_record: MasterProfile | None,
    target_cluster_id: str,
    db: AsyncSession,
    provider: LLMProvider,
    lang: str = "en",
    *,
    user_id: uuid.UUID | None = None,
) -> SessionCreateResponse:
    """Create a micro-session scoped to a single cluster (Gap-Click mode).

    ADR-089 clause 1 — no longer one question: the ceiling is
    ``derive_hard_ceiling(1)`` (ADR-080 clause 3's ``n = 1`` case) and the
    cluster's cross-session budget (``INTERVIEW_MAX_QUESTIONS_PER_GAP`` minus
    ``outcome.asked``) decides how many answers it takes; the ``micro_session``
    marker stays the authoritative predicate (#627).

    Refuses (``GapNotAskableError`` → HTTP 409 / ``invalid_input``) a cluster
    whose budget is spent or whose coverage is ``covered``/``declined``.
    Re-opening a cluster whose micro-session is still waiting for the answer to
    a follow-up RESUMES that session (clauses 7/8): the pending question is the
    one answered, and nothing is generated or charged twice.
    """
    user_id = resolve_user_id(user_id, site="session._create_micro_session")
    if profile_record is None:
        raise LookupError(
            "No profile found — upload a CV first before using Gap-Click mode"
        )

    # Load the owner's latest gap analysis to find the cluster
    gap_result = await db.execute(
        select(GapAnalysis)
        .where(
            GapAnalysis.job_analysis_id == job_id,
            GapAnalysis.user_id == user_id,
            GapAnalysis.deleted_at.is_(None),
        )
        .order_by(GapAnalysis.created_at.desc())
        .limit(1)
    )
    gap_analysis = gap_result.scalar_one_or_none()

    cluster: dict = {
        "id": target_cluster_id,
        "label": target_cluster_id,
        "gaps": [],
        "jd_skills": [],
        "jd_context": "",
    }
    gap_category: str | None = None
    found = False
    if gap_analysis is not None:
        persisted = gap_coverage.cluster_by_id(gap_analysis.gap_clusters, target_cluster_id)
        if persisted is not None:
            cluster = persisted
            gap_category = persisted.get("category")
            found = True

    # Ruling K-1 — a gap the candidate left open is not asked again, not even
    # the follow-up a micro-session opened BEFORE is still waiting on (the
    # resume below would ask it): the refusal comes first.
    if found and gap_coverage.is_left_open(cluster):
        refusal = gap_not_askable(cluster, lang)
        if refusal is not None:
            raise refusal

    existing_active = await _get_active_session(job_id, db, user_id=user_id)
    if existing_active is not None and _is_pending_micro_on(existing_active, target_cluster_id):
        return _resumed_response(
            existing_active,
            estimated_questions=gap_coverage.remaining_budget(
                cluster, INTERVIEW_MAX_QUESTIONS_PER_GAP
            ),
        )

    if found:
        refusal = gap_not_askable(cluster, lang)
        if refusal is not None:
            raise refusal

    micro_ceiling = derive_hard_ceiling(1)
    state: InterviewState = _build_state(
        mode="targeted",
        job_id=job_id,
        gap_analysis_id=gap_analysis.id if gap_analysis else None,
        profile_id=profile_record.id,
        critical_gaps=[target_cluster_id],
        gap_categories={target_cluster_id: gap_category or "C"},
        gap_clusters_by_id={target_cluster_id: cluster},
        current_question="",
        hard_ceiling=micro_ceiling,
        micro_session=True,
    )
    state["questions_per_gap"] = _seed_questions_per_gap({target_cluster_id: cluster})
    q_data = await _cluster_question(
        state, profile_record.profile_json, provider, db,
        user_id=user_id,
        gap_category=gap_category, lang=lang,
    )
    first_question = q_data["question"]
    first_choices = q_data["choices"]
    state["current_question"] = first_question
    state["current_choices"] = first_choices
    state["messages"].append({"role": "assistant", "content": first_question})
    state["questions_asked"] = 1

    if existing_active is not None:
        existing_active.status = "complete"
        existing_active.updated_at = datetime.now(timezone.utc)
        await db.flush()

    record = _make_session_record(
        job_id=job_id,
        gap_analysis_id=gap_analysis.id if gap_analysis else None,
        profile_id=profile_record.id,
        user_id=profile_record.user_id,
        mode="targeted",
        status="active",
        state=state,
        hard_ceiling=micro_ceiling,
        questions_asked=1,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    return SessionCreateResponse(
        session_id=record.id,
        mode="targeted",
        first_question=first_question,
        question=first_question,
        # The answers this cluster can still take (its remaining per-gap
        # budget), not the ceiling's headroom.
        estimated_questions=gap_coverage.remaining_budget(
            cluster, INTERVIEW_MAX_QUESTIONS_PER_GAP
        ),
        hard_ceiling=micro_ceiling,
        gaps_total=1,
        gaps_remaining=1,
        choices=first_choices,
        current_gap_id=target_cluster_id,
    )


class UnknownRequirement(ValueError):
    """A ``requirement_concepts`` entry that is no unasked requirement of the
    job's latest analysis (422 ``unknown_requirement``)."""

    #: SEC-1 — the 422 detail echoes at most this many concepts, each cut to
    #: the schema's per-item bound.
    ECHO_CAP = 10

    def __init__(self, concepts: list[str]) -> None:
        self.concepts = [str(c)[:200] for c in concepts[: self.ECHO_CAP]]
        super().__init__("unknown_requirement")


_REQUIREMENT_PREFIX = "requirement:"


async def _create_requirement_session(
    job_id: uuid.UUID,
    profile_record: MasterProfile | None,
    concepts: list[str],
    db: AsyncSession,
    provider: LLMProvider,
    lang: str = "en",
    *,
    user_id: uuid.UUID | None = None,
) -> SessionCreateResponse:
    """"Jetzt beantworten" (Hazelnut build 5, for WP-C) — ask exactly the
    chosen never-asked requirements, in the given order, one question each.

    The set offered is ``GapAnalysisResponse.unasked_requirements`` of the
    owner's latest analysis — read through the SAME response model the gaps
    page renders from, so the two can never disagree. Each concept becomes a
    one-member pseudo-cluster (``requirement:<concept>``); the turn writes the
    vault through the ordinary interview reconcile, and the requirement leaves
    the unasked set by the existing derivation once the ledger holds evidence
    or a stated limit for it. A scoped session (``micro_session``), so a later
    generic interview request retires it like a Gap-Click one.
    """
    from applire.schemas.gap import GapAnalysisResponse

    uid = resolve_user_id(user_id, site="session._create_requirement_session")
    if profile_record is None:
        raise LookupError("No profile found — upload a CV first")
    row = (
        await db.execute(
            select(GapAnalysis)
            .where(
                GapAnalysis.job_analysis_id == job_id,
                GapAnalysis.user_id == uid,
                GapAnalysis.deleted_at.is_(None),
            )
            .order_by(GapAnalysis.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        raise LookupError("No gap analysis for this job — run the gap check first")
    unasked = {
        (e.concept or "").strip().casefold(): e
        for e in GapAnalysisResponse.model_validate(row).unasked_requirements
    }
    wanted: list[str] = []
    seen: set[str] = set()
    for c in concepts:
        key = (c or "").strip().casefold()
        if key and key not in seen:
            seen.add(key)
            wanted.append((c or "").strip())
    unknown = [c for c in wanted if c.casefold() not in unasked]
    if unknown or not wanted:
        raise UnknownRequirement(unknown or list(concepts))

    ids: list[str] = []
    clusters: dict[str, dict] = {}
    for c in wanted:
        entry = unasked[c.casefold()]
        cid = f"{_REQUIREMENT_PREFIX}{entry.concept}"
        ids.append(cid)
        clusters[cid] = {
            "id": cid,
            "label": entry.concept,
            "gaps": [entry.concept],
            "jd_skills": [entry.concept],
            "jd_context": getattr(entry, "jd_context", None) or "",
            "category": "C",
        }

    existing_active = await _get_active_session(job_id, db, user_id=uid)
    ceiling = derive_hard_ceiling(len(ids))
    state: InterviewState = _build_state(
        mode="targeted",
        job_id=job_id,
        gap_analysis_id=row.id,
        profile_id=profile_record.id,
        critical_gaps=ids,
        gap_categories={i: "C" for i in ids},
        gap_clusters_by_id=clusters,
        current_question="",
        hard_ceiling=ceiling,
        micro_session=True,
    )
    state["entry"] = "requirements"
    q_data = await _cluster_question(
        state, profile_record.profile_json, provider, db,
        user_id=uid, gap_category="C", lang=lang,
    )
    first_question = q_data["question"]
    first_choices = q_data["choices"]
    state["current_question"] = first_question
    state["current_choices"] = first_choices
    state["messages"].append({"role": "assistant", "content": first_question})
    state["questions_asked"] = 1

    if existing_active is not None:
        existing_active.status = "complete"
        existing_active.updated_at = datetime.now(timezone.utc)
        await db.flush()

    record = _make_session_record(
        job_id=job_id,
        gap_analysis_id=row.id,
        profile_id=profile_record.id,
        user_id=profile_record.user_id,
        mode="targeted",
        status="active",
        state=state,
        hard_ceiling=ceiling,
        questions_asked=1,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return SessionCreateResponse(
        session_id=record.id,
        mode="targeted",
        first_question=first_question,
        question=first_question,
        estimated_questions=len(ids),
        hard_ceiling=ceiling,
        gaps_total=len(ids),
        gaps_remaining=len(ids),
        choices=first_choices,
        current_gap_id=ids[0],
    )


# ---------------------------------------------------------------------------
# POST /api/session/{session_id}/message
# ---------------------------------------------------------------------------


def _denied_concept_entry(concept: str, denied_concepts: list[dict]) -> dict | None:
    """Lookup of a concept's raw DURABLE entry off a profile's
    ``metadata.denied_concepts`` — the ``DeniedConcept`` record, never the
    ``keyword_ledger`` mirror (ADR-064: ``KeywordLedgerEntry.denial_level`` is
    refreshed on every ledger rebuild, not durable, and a known second write
    path — ``upgrade_ledger_for_concepts`` in services/keyword_ledger.py —
    can leave it ``None`` on a "denied" ledger row even after a real denial).

    Normalised with ``ats_audit._norm`` (M3 finding-fix, 2026-07-29) — the
    SAME normaliser ``record_denials`` uses for its own dedupe, so a concept
    that IS one durable record there (e.g. "RAG-Pipeline" == "RAG pipeline")
    can never look like two different ones here. A plain ``.strip().casefold()``
    doesn't fold the hyphen, so ``probe_asked``/``denial_level`` bookkeeping
    written under one spelling could go invisible to a probe-gate lookup
    under a variant spelling of the SAME concept.
    """
    norm = ats_norm(concept)
    for entry in denied_concepts:
        if not isinstance(entry, dict):
            continue
        if ats_norm(entry.get("concept") or "") == norm:
            return entry
    return None


def _denial_level_for(concept: str, denied_concepts: list[dict]) -> str | None:
    """``denial_level`` half of :func:`_denied_concept_entry`. Returns
    ``None`` when the concept has no denied_concepts entry at all.
    """
    entry = _denied_concept_entry(concept, denied_concepts)
    return entry.get("denial_level") if entry else None


def _probe_already_asked(concept: str, denied_concepts: list[dict]) -> bool:
    """ADR-064 finding-fix — has the ONE permitted transfer probe already
    been ISSUED for this concept (elicitation bookkeeping), regardless of
    ``denial_level``? A concept with no durable entry yet has never been
    probed — defensively ``False``, never "already probed".
    """
    entry = _denied_concept_entry(concept, denied_concepts)
    return bool(entry.get("probe_asked")) if entry else False


async def _mark_probe_asked(
    db: AsyncSession, profile_record: MasterProfile, concept: str, session_id: str
) -> dict:
    """ADR-064 finding-fix — durably set ``DeniedConcept.probe_asked = True``
    for ``concept`` the moment its transfer probe is ISSUED (never when it is
    answered), so an abandoned session cannot lose it. This is bookkeeping
    ("we asked"), never testimony ("they denied") — it must NOT touch
    ``denial_level``, which only a genuine candidate denial may move.

    ADR-063 (#480 PR 7) — the write is a :class:`MarkProbeAsked` act through
    ``commit_ops`` now; the op's applier owns the normaliser, the fail-safe and
    the reach. Deferred here from PR 2 by the design's own ruling, because
    ``metadata.*`` is op-unreachable by design and the whole metadata-writer
    family had to be shaped before one narrow exception could be carved.

    ``grounding=None`` (ruling 4): bookkeeping is never testimony, and
    ``TurnGrounding`` stays candidate-text-only. **Flush, not commit** — the
    caller's own ``db.commit()`` writes this in the SAME transaction as the
    probe question, which is what keeps an abandoned session from losing it.

    M4 finding-fix (2026-07-29): ``_select_denial_probe_concept`` now REQUIRES
    a durable ``DeniedConcept`` record to exist before it will ever select a
    concept to probe (it no longer treats "no record at all" the same as
    "direct/unprobed") — so reaching "no durable entry" is now a genuine
    contract violation by the caller, not a documented edge case. The applier
    keeps failing safe rather than raising mid-turn or minting a fresh
    ``DeniedConcept`` from bookkeeping alone — inventing a denial record, with
    no candidate statement behind it, would be worse than a probe whose "asked"
    bookkeeping is merely unrecorded: it would durably attribute testimony the
    candidate never gave. The safer half of the fix is requiring the record
    upstream.

    Returns the post-write profile JSON, which the caller hands to the question
    generator.
    """
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import MarkProbeAsked

    await commit_ops(
        db,
        [MarkProbeAsked(concept=concept)],
        CommitProvenance(
            source="interview",
            intake="denial_probe",
            session_id=session_id,
            actor="system",
        ),
        record=profile_record,
        grounding=None,
        snapshot=None,
    )
    return profile_record.profile_json


#: Founder ruling I-4 (Hazelnut build 4, 2026-10-24; R2-9, ADR-064 amended):
#: the denial transfer probe is RETIRED. A direct "no" advances the topic — no
#: probe, no partial-coverage follow-up on the denied members, no retry; the
#: answer's own "but I did Y" is still recorded by the reconciler. Round 2
#: (felix Q9): the probe's "anything near what you just said no to" read as
#: being asked the same thing again. The selection/asking path below stays as
#: dormant code (a session with a probe already on screen still resolves its
#: answer through ``probing_concept``) until the next prompt sweep deletes it.
_DENIAL_TRANSFER_PROBE_ENABLED = False


async def _select_denial_probe_concept(
    state: InterviewState,
    turn,
    updated_profile: dict,
    db: AsyncSession,
    current_gap: str,
) -> str | None:
    """ADR-064 — the ONE deterministic (pure Python, no LLM) trigger for the
    denial transfer probe: the first concept denied on THIS turn
    (``turn.denied_concepts``) that is ALL of

      * JD-critical — ``concept_is_required`` reads ``"required" in
        entry["sources"]`` off the persisted ``GapAnalysis.keyword_ledger``,
        never a hard-coded taxonomy of skills/frameworks/technologies, AND
      * a member of the CURRENT gap cluster (F3 finding-fix, 2026-07-29) —
        matched against ``state["gap_clusters_by_id"][current_gap]["gaps"]``
        with the SAME cross-generator matcher ``concept_is_required`` uses
        for its own ledger lookup (``_concept_matches_ledger_key`` — cluster
        labels and denied-concept text come from independently generated
        LLM output, so byte-identical text can't be assumed). Without this,
        a denial of an UNRELATED requirement (e.g. "FastAPI experience"
        denied while the interview is on the "GCP certification" cluster)
        could fire a probe carrying the wrong gap's label alongside a
        follow-up hint naming a different concept, spend that wrong gap's
        retry budget, and leave the actually-denied gap not advancing, AND

      * backed by a DURABLE ``DeniedConcept`` record (M4 finding-fix,
        2026-07-29) whose ``denial_level`` is still ``"direct"`` and whose
        ``probe_asked`` bookkeeping flag is still ``False``. A concept with
        NO durable record is never selected — ``reconcile_interview_turn``'s
        ``record_denials`` call always writes one for every concept in
        ``turn.denied_concepts`` in the same turn, so "no record" is not a
        normal case to design a probe trigger around; probing without one
        would leave ``_mark_probe_asked``'s bookkeeping with nothing to
        attach to (it fails safe rather than minting a record from
        bookkeeping alone — see its docstring), so the "asked" fact could be
        lost to an abandoned session and a later genuine denial of the same
        concept could re-trigger the probe. Requiring the record is the
        safer half of that agreement.

    ADR-064 finding-fix: gating on ``denial_level`` alone let a probe whose
    answer was unproductive (neither evidence nor a denial — so
    ``denial_level`` never escalates to "partial") fire AGAIN on a later
    genuine denial of the same concept. ``probe_asked`` is written the
    instant the probe is ISSUED (see ``_ask_denial_probe``), independent of
    how the answer is later classified, so it closes that gap without
    writing an unanswered probe up as testimony the candidate never gave.

    Returns ``None`` (never probe) when the session has no ledger at all
    (guided / Mode-B — ``gap_analysis_id`` is unset, mirroring
    ``_record_denials_on_ledger``'s own guard), the current cluster
    has no constituent concepts (same conservative no-op as
    ``_record_denials_on_ledger``), or no denied concept qualifies.
    Deciding WHETHER to probe is this function; deciding HOW to phrase it is
    the model's, via the existing follow-up generation path
    (``_ask_denial_probe`` below) — never the reverse.
    """
    gap_analysis_id = state.get("gap_analysis_id")
    if not gap_analysis_id:
        return None  # guided / Mode B sessions have no ledger — never probe
    result = await db.execute(
        select(GapAnalysis).where(GapAnalysis.id == uuid.UUID(str(gap_analysis_id)))
    )
    gap = result.scalar_one_or_none()
    keyword_ledger = gap.keyword_ledger if gap else None
    if not keyword_ledger:
        return None

    # F6 (2026-07-29): a persisted session `state` predating `gap_clusters_by_id`
    # (legacy JSONB — every in-code creation site populates this key; see
    # `_make_active_session`-style state builders and `gap_detector`) falls
    # through `.get(...) or {}` to an empty cluster with no "gaps" below, so
    # `cluster_concepts` is empty and this function returns `None` — never
    # probes. That is the correct, FAIL-SAFE direction for a legacy record:
    # no behaviour change, just documenting why an old session can't reach
    # the probe rather than raising or guessing a cluster.
    cluster = (state.get("gap_clusters_by_id") or {}).get(current_gap) or {}
    cluster_concepts = [c for c in (cluster.get("gaps") or []) if c]
    if not cluster_concepts:
        return None  # no constituent concepts to match against — never guess

    denied_meta = (updated_profile.get("metadata") or {}).get("denied_concepts") or []
    for concept in turn.denied_concepts:
        if not concept or not concept_is_required(concept, keyword_ledger):
            continue
        # F3 finding-fix (2026-07-29): `_concept_matches_ledger_key` folds via
        # its own `.strip().casefold()`, not `ats_norm` — it does NOT fold
        # hyphens, so "GCP-certification" (cluster gap, clustering LLM) vs
        # "GCP certification" (denied concept, classification LLM) compare
        # unequal and this gate silently never fires. `_concept_matches_
        # ledger_key` also drives `_ledger_entry_for`/`concept_is_required`/
        # `cluster_needs_priority` in services/interview/sufficiency.py —
        # changing its normaliser in place would ALSO change matching there
        # (and casefold() vs ats_norm's `.lower()` differ on e.g. German
        # "ß"), so the fold is applied here, at this call site, instead:
        # pre-fold both sides with the SAME `ats_norm` the rest of this
        # probe path already uses, then let the unchanged helper do its
        # substring comparison on the already-folded text.
        if not any(
            _concept_matches_ledger_key(ats_norm(concept), ats_norm(cc))
            for cc in cluster_concepts
        ):
            continue  # off-cluster denial — advance as before, never probe it
        # M4 finding-fix: require a durable record (`level is not None`) —
        # never probe a concept `_mark_probe_asked` could not durably mark.
        level = _denial_level_for(concept, denied_meta)
        if level == "direct" and not _probe_already_asked(concept, denied_meta):
            return concept
    return None


def _follow_up_receipt(receipt: str | None) -> str | None:
    """Delivery run 2026-11-28 finding 12 — the turn that asks the no-example
    follow-up never says "nothing was taken over — say it again": the turn's
    own question is what it does with the item (RULING I-1), so the repeat-it
    receipt contradicts it at both doors. A truthful receipt ("already in your
    profile") stays."""
    return None if receipt == "no_write" else receipt


async def _ask_no_example_follow_up(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    current_gap: str,
    current_idx: int,
    item: str,
    turn,
    lang: str,
) -> SessionMessageResponse:
    """#853 shape 2 — ask the ruled no-example line about ``item``, once.

    No model call: the line is fixed copy (DE ruled, EN RULING I-1). Marked as
    asked BEFORE it is shown, in the same commit as the question, so a retried
    or abandoned turn cannot ask it twice. Counts against the cluster's per-gap
    budget like any follow-up. The reply is reconciled with ``answer_about =
    item`` (``take_pending`` at the top of the next turn)."""
    no_example_follow_up.mark_asked(state, current_gap, item)
    # B4 (delivery re-probe 2026-11-29): a question of its own — no gap budget
    # spent (its reply is not charged either); one more on the ceiling, so the
    # reply never ends the session on ``max_questions_reached``.
    state["hard_ceiling"] = int(state.get("hard_ceiling") or 0) + 1
    state.pop("deferred_follow_up", None)
    question = no_example_follow_up.follow_up_line(lang, item)
    state["current_question"] = question
    state["current_choices"] = None
    state["messages"].append({"role": "assistant", "content": question})
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()
    logger.info("interview: no-example follow-up asked (#853 shape 2, session=%s)", record.id)
    clog.debug("interview: no-example follow-up asked about %r (session=%s)", item, record.id)
    gaps_remaining = _count_remaining(
        state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state),
    )
    return SessionMessageResponse(
        complete=False,
        question=question,
        gaps_remaining=gaps_remaining,
        pending_conflicts=turn.conflict_summaries if turn.conflict_summaries else None,
        choices=None,
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
        denial_recorded=turn.denial_recorded,
        no_write_receipt=_follow_up_receipt(turn.no_write_receipt),
        changes_applied=_turn_wrote(turn),
        profile_updated_at=getattr(turn, "written_at", None),
    )


async def _ask_denial_probe(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    current_gap: str,
    current_idx: int,
    probe_concept: str,
    updated_profile: dict,
    turn,
    questions_for_gap: int,
    lang: str,
    profile_record: MasterProfile,
) -> SessionMessageResponse:
    """ADR-064 — issue the ONE, terminal transfer-probe follow-up: a direct
    denial of a JD-critical concept earns exactly one more question aimed at
    the broader SKILL AREA the denied concept belongs to, never a repeat of
    the same named form and never a second probe (enforced by the
    ``probing_concept``/``probing_gap`` state markers this sets, consumed
    unconditionally at the top of the NEXT ``send_message`` call, before that
    turn is evaluated for anything else — see the ADR-064 block above the
    hard-ceiling check).

    Wired to the EXISTING follow-up generation path
    (``question_generator_with_profile(..., follow_up_hint=...)``) — same
    entry point as the "more specific example" retry follow-up below, a new
    hint rather than a new generator. The hint names the concept the
    candidate just denied so the model can aim at its skill area; it is
    deliberately NOT elaborate wording — Task 3 owns refining that prompt.
    ``denial_probe=True`` (M8 finding-fix, 2026-07-29) is the ONE difference
    from that other follow-up: it routes through the choices-producing
    schema/prompt (same coverage/truthfulness rules and
    ``filter_ungrounded_choices`` guard as MODE A) instead of the plain
    text-only path, so this ONE question — where partial-versus-denial IS
    the point — gets the same level-tagged denial-choice guarantee every
    other question does. The "more specific example" retry keeps
    ``choices: None`` unchanged.

    Counts against the SAME per-gap retry budget as an ordinary follow-up
    (``questions_per_gap``) — the caller only reaches here when that budget
    is not yet exhausted, so the probe can never push a gap past
    ``INTERVIEW_MAX_QUESTIONS_PER_GAP``.

    ADR-064 finding-fix: ``probing_concept``/``probing_gap`` are one-shot
    ``InterviewState`` markers, not durable — a raised
    ``INTERVIEW_MAX_QUESTIONS_PER_GAP`` lets the SAME gap stay open past
    this turn, and if the probe's answer is unproductive (neither evidence
    nor a denial) ``denial_level`` never escalates to "partial", so those
    markers alone can't keep a later genuine denial of the same concept from
    re-triggering the probe. ``DeniedConcept.probe_asked`` is the durable
    half: it is set to ``True`` HERE, the moment the probe is issued —
    never when it is answered — and written into ``profile_record`` in the
    SAME commit as the question, so an abandoned session cannot lose it.

    #480 PR 7: that write is a `MarkProbeAsked` act through `commit_ops`, which
    flushes; this function's own `db.commit()` below is what makes it durable —
    and is load-bearing exactly as it was when the assignment was inline.
    """
    updated_profile = await _mark_probe_asked(
        db, profile_record, probe_concept, str(record.id)
    )

    qpg = dict(state.get("questions_per_gap", {}))
    qpg[current_gap] = questions_for_gap + 1
    state["questions_per_gap"] = qpg
    state["probing_concept"] = probe_concept
    state["probing_gap"] = current_gap

    follow_up_hint = (
        f'the candidate just denied direct experience with "{probe_concept}" — '
        "ask ONE follow-up about the broader SKILL AREA it belongs to (not the "
        "same named form again), to check for adjacent or transferable experience"
    )
    gap_category = (state.get("gap_categories") or {}).get(current_gap)

    # M8 finding-fix (2026-07-29): `denial_probe=True` routes through the
    # choices-producing schema/prompt (same coverage/truthfulness rules and
    # `filter_ungrounded_choices` guard as MODE A) instead of the plain
    # text-only follow-up path — the branch's own coverage rule must reach
    # the ONE question where partial-versus-denial is the entire point.
    probe_data = await question_generator_with_profile(
        state, updated_profile, provider,
        gap_category=gap_category, follow_up_hint=follow_up_hint, lang=lang,
        denial_probe=True,
    )
    probe_question = probe_data["question"]
    probe_choices = probe_data.get("choices")
    state["current_question"] = probe_question
    state["current_choices"] = probe_choices
    state["messages"].append({"role": "assistant", "content": probe_question})
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()

    gaps_remaining = _count_remaining(
        state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state),
    )
    return SessionMessageResponse(
        complete=False,
        question=probe_question,
        gaps_remaining=gaps_remaining,
        pending_conflicts=turn.conflict_summaries if turn.conflict_summaries else None,
        choices=probe_choices,
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
        # #380: the probe is issued ON the denial turn — the caller must see
        # that the denial landed even though the session keeps asking.
        denial_recorded=turn.denial_recorded,
        no_write_receipt=turn.no_write_receipt,  # #763
        changes_applied=_turn_wrote(turn),  # ADR-089 — the agent door's status reads it
        profile_updated_at=getattr(turn, "written_at", None),  # NF-1
    )


async def _record_denials_on_ledger(
    state: InterviewState,
    current_gap: str,
    answer: str,
    db: AsyncSession,
    *,
    new_nos: list[str] | None = None,
) -> None:
    """Write the person's recorded denials onto the current topic's rows of the persisted
    ledger, IN PLACE and without a model call (ADR-059 cl. 3, #352): a requirement an earlier
    turn or comparison met is reversed when the person now says no. Covers every interview
    channel, since each of them goes through ``send_message``.

    It raises NOTHING (ruling R2-5, issue 859). Until 2026-12-26 it was also #188's raise: an
    open requirement became met when the answer contained its name, with the answer as its
    evidence. Stored test data held "I once attended the monthly S&OP meeting as a listener"
    as proof of S&OP. What an answer shows is judged in :func:`_judge_turn`.

    ``new_nos`` (RULING RP-1): the nos THIS turn stored close the requirements they name in
    every topic, now, by the same string match, instead of at the end of the interview.

    No-op without a ledger (guided / Mode B), without concepts, or without a denial."""
    gap_analysis_id = state.get("gap_analysis_id")
    cluster = (state.get("gap_clusters_by_id") or {}).get(current_gap)
    concepts = [c for c in ((cluster or {}).get("gaps") or []) if c]
    if not gap_analysis_id or not (concepts or new_nos):
        return
    gap = (
        await db.execute(select(GapAnalysis).where(GapAnalysis.id == uuid.UUID(str(gap_analysis_id))))
    ).scalar_one_or_none()
    if gap is None or not gap.keyword_ledger:
        return
    profile_record = await _load_profile(state["profile_id"], db)
    profile_json = (profile_record.profile_json if profile_record else None) or {}
    # ADR-064/#486 — the RECORDS, not just the concept strings: the row takes the durable
    # denial's own `denial_level`, exactly as a rebuild does.
    denied_records = [
        d
        for d in (profile_json.get("metadata") or {}).get("denied_concepts") or []
        if isinstance(d, dict) and d.get("concept")
    ]
    if not denied_records:
        return
    new_ledger, changed = upgrade_ledger_for_concepts(
        gap.keyword_ledger, concepts, answer, denied_concepts=denied_records, upgrade=False,
    )
    if new_nos:
        from applire.services.denial_contradiction import writer_denials

        said = {ats_norm(c) for c in new_nos}
        new_ledger, elsewhere = upgrade_ledger_for_concepts(
            new_ledger, [str(r.get("concept") or "") for r in new_ledger if isinstance(r, dict)], answer,
            denied_concepts=[
                d for d in writer_denials(profile_json)
                if isinstance(d, dict) and ats_norm(str(d.get("concept") or "")) in said
            ],
            upgrade=False,
        )
        changed = changed or elsewhere
    new_ledger, violations = assert_claimable_backed(new_ledger, profile_json, seam="interview denial")
    if changed or violations:
        # JSONB tracking gotcha: a plain _JSON column — reassign the WHOLE list.
        gap.keyword_ledger = new_ledger


class NoFigureNotOffered(ValueError):
    """#856 RULING M-5a — ``no_figure`` was sent on a turn that is not a gap
    question (a confirmation, a dispute, a section question, a closed question
    or the closing turn). Nothing is read or written."""

    def __init__(self) -> None:
        super().__init__("no_figure applies to a gap question only")


async def take_back_closed_no(
    session_id: uuid.UUID, concept: str, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> dict:
    """ADR-089 am. 2026-12-26 — take back ONE requirement of a clicked
    "Trifft nicht zu" (:mod:`applire.services.interview.closed_answer_undo`)."""
    uid = resolve_user_id(user_id, site="session.take_back_closed_no")
    record = await owned_row(db, InterviewSession, session_id, uid)
    if record is None:
        raise LookupError(f"Session {session_id} not found")
    profile = await _load_profile(record.state["profile_id"], db)
    return await closed_answer_undo.take_back(db, record, profile, concept)


#: #856 — the switch's receipt for this turn, read by :func:`send_message`.
_NO_FIGURE_RECEIPT: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "no_figure_receipt", default=None
)


#: TF-9 — the work entries the turn that answered a position-bound question
#: saved to (``question_position.positions_written``), read by :func:`send_message`.
_SAVED_TO: contextvars.ContextVar[list | None] = contextvars.ContextVar(
    "question_saved_to", default=None
)


#: ADR-089 am. 2026-12-26 — the concepts this turn's clicked no recorded, read by
#: :func:`send_message`.
_CLOSED_NO: contextvars.ContextVar[list | None] = contextvars.ContextVar(
    "closed_no_recorded", default=None
)


#: RULING F-3 — this turn's words recorded a new no, read by :func:`send_message`.
_TYPED_NO: contextvars.ContextVar[bool] = contextvars.ContextVar("typed_no_recorded", default=False)


def _interview_question(state: dict | None) -> bool:
    """Whether the turn on screen is a question of the interview's own plan:
    not a dispute, a gate, a confirmation or a profile review. ADR-089 am.
    2026-12-26: "Überspringen" is offered on every one of them."""
    state = state or {}
    if state.get("entry") == "profile_review" or not state.get("critical_gaps"):
        return False
    current_gap = _current_gap_id(state)  # type: ignore[arg-type]
    if current_gap is None or state.get("pending_interview_confirmation") is not None:
        return False
    if (
        _gate_entry(state, current_gap) is not None  # type: ignore[arg-type]
        or _conflict_entry(state, current_gap) is not None  # type: ignore[arg-type]
        or _confirmation_entry(state, current_gap) is not None  # type: ignore[arg-type]
    ):
        return False
    return True


def _no_figure_allowed(state: dict | None) -> bool:
    """#856 RULING M-5a — whether the turn now on screen is a gap question,
    the only turn the "Dazu habe ich keine Kennzahl" switch is offered on."""
    if not _interview_question(state):
        return False
    state = state or {}
    current_gap = _current_gap_id(state)  # type: ignore[arg-type]
    cluster = (state.get("gap_clusters_by_id") or {}).get(current_gap) or {}
    return not (
        is_bullet_replace_cluster(cluster) or is_size_bullet_cluster(cluster)
        or is_leadership_kind_cluster(cluster)
    )


async def send_message(
    session_id: uuid.UUID,
    message: str,
    db: AsyncSession,
    provider: LLMProvider,
    *,
    user_id: uuid.UUID | None = None,
    outcome: str | None = None,
    merged_text: str | None = None,
    no_figure: bool = False,
    door: str = "interview",
    closed_answer: str | None = None,
    question: str | None = None,
) -> SessionMessageResponse:
    """One interview turn. Every response carries the session's
    ``questions_asked`` (RULING 787:L7 — gap elicitation only), so the header
    count reads the backend's number instead of counting turns client-side,
    which would count a confirmation turn as a question.

    ADR-099 cl. 11 — ``outcome``/``merged_text`` answer a profile-review
    dispute structurally; the response names the next dispute
    (``current_conflict``) and whether its one follow-up is spent.

    #856 RULING M-5a — ``no_figure`` marks this answer to a gap question as
    "Dazu habe ich keine Kennzahl" (:class:`NoFigureNotOffered` on any other
    turn); the response says what was noted (``no_figure_recorded``) and every
    response says whether the switch belongs under the next question
    (``no_figure_allowed``). ``door`` = ``agent`` on the MCP door.

    ADR-089 am. 2026-12-26 — ``closed_answer`` (``does_not_apply`` | ``skip``)
    answers the question on screen without a text
    (:mod:`applire.services.interview.closed_answers`); ``question`` is the
    question the caller answers, refused when it is no longer on screen."""
    uid = resolve_user_id(user_id, site="session.send_message")
    closed: tuple[str, list[str]] | None = None
    if closed_answer is not None:
        if message.strip() or outcome is not None or no_figure:
            raise closed_answers.ClosedAnswerTakesNoText()
        before = await owned_row(db, InterviewSession, session_id, uid)
        if before is not None and before.status != "complete":
            closed = (closed_answer, closed_answers.require(
                before.state, closed_answer,
                gap_question=_no_figure_allowed(before.state),
                any_question=_interview_question(before.state), question=question,
            ))
    if no_figure:
        before = await owned_row(db, InterviewSession, session_id, uid)
        if before is not None and before.status != "complete" and not _no_figure_allowed(before.state):
            raise NoFigureNotOffered()
    token = _NO_FIGURE_RECEIPT.set({"door": door} if no_figure else None)
    switch_token = no_figure_items.SWITCH_TURN.set(no_figure)
    saved_token = _SAVED_TO.set(None)
    closed_token = _CLOSED_NO.set(None)
    typed_token = _TYPED_NO.set(False)
    try:
        response = await _send_message_turn(
            session_id, message, db, provider, user_id=user_id,
            outcome=outcome, merged_text=merged_text, closed=closed,
        )
        receipt = _NO_FIGURE_RECEIPT.get()
        saved_to = _SAVED_TO.get()
        closed_no = _CLOSED_NO.get()
        typed_no = _TYPED_NO.get()
    finally:
        no_figure_items.SWITCH_TURN.reset(switch_token)
        _NO_FIGURE_RECEIPT.reset(token)
        _SAVED_TO.reset(saved_token)
        _CLOSED_NO.reset(closed_token)
        _TYPED_NO.reset(typed_token)
    if closed_no is not None:
        response.closed_answer_recorded = ClosedAnswerRecorded(
            answer=closed_answers.DOES_NOT_APPLY, concepts=closed_no
        )
    # TF-9 — the receipt of an answer to a question about a position: where it
    # was saved, read from the committed changes.
    response.saved_to = [QuestionPosition(**p) for p in saved_to] if saved_to else None
    if no_figure:
        receipt = dict(receipt or {})
        response.no_figure_recorded = NoFigureRecorded(
            recorded=bool(receipt.get("works")),
            works=list(receipt.get("works") or []),
            reason=None if receipt.get("works") else str(receipt.get("reason") or "no_work_in_answer"),
        )
    record = await owned_row(db, InterviewSession, session_id, uid)
    if record is not None and dict(record.state or {}).get("entry") != "profile_review":
        # ADR-111 — an answer can name a thesis in a foreign language. Never in the
        # profile review: its "Rückgängig" is bound to the write it just made.
        from applire.services.profile.language_hint import raise_after_write

        if await raise_after_write(db, provider, uid):
            record = await owned_row(db, InterviewSession, session_id, uid)
    if record is not None:
        response.no_figure_allowed = (not response.complete) and _no_figure_allowed(record.state)
        _with_closed_answers(response, record)
        if response.questions_asked is None:
            response.questions_asked = record.questions_asked
        state = dict(record.state or {})
        _with_choice_presentation(response, state)
        _with_question_position(response, state)
        if state.get("entry") == "profile_review" and not response.complete:
            response.current_conflict = _current_conflict(state)
            response.follow_up_used = _follow_up_used(state)
        if typed_no:
            profile = await _load_profile(state["profile_id"], db)
            response.closed_no_open, response.closed_no_requirements = (
                await closed_answer_undo.open_receipt(db, record, profile.profile_json)
            )
        if response.complete:
            try:
                await closed_answer_undo.note_end_row(db, record)
            except Exception as _exc:
                # The interview is complete; without the note a later take-back
                # leaves the grading to the next read.
                logger.warning(
                    "Noting the end row failed for session %s (%s)", session_id, type(_exc).__name__
                )
    return response


async def _send_message_turn(
    session_id: uuid.UUID,
    message: str,
    db: AsyncSession,
    provider: LLMProvider,
    *,
    user_id: uuid.UUID | None = None,
    outcome: str | None = None,
    merged_text: str | None = None,
    closed: tuple[str, list[str]] | None = None,
) -> SessionMessageResponse:
    # Load the caller's session (foreign id = missing id, S-10)
    uid = resolve_user_id(user_id, site="session.send_message")
    record = await owned_row(db, InterviewSession, session_id, uid)
    if record is None:
        raise LookupError(f"Session {session_id} not found")
    if record.status == "complete":
        raise ValueError("Session is already complete")

    # Resolve conversation language once for this turn (ADR-038, amended 2026-08-01)
    lang = await get_conversation_language(
        db, job_id=record.job_analysis_id, user_id=record.user_id
    )

    # ADR-089 am. 2026-12-26 — a closed answer has no text of the person's; the
    # transcript keeps the button's label and what it was about.
    if closed is not None:
        message = closed_answers.transcript_text(*closed, lang)

    # WP-Q4 (g), ADR-064 amended 2026-11-15 — an offered BRIDGE opening sent
    # unchanged states nothing the candidate said: refuse it before anything is
    # appended, reconciled or committed (a fact: equality with an offered text).
    # MD-Q7 F9 — an offered opening is Applire's text, never the person's
    # (this question's or a kept earlier one's): it is cut before reconcile,
    # and an opening followed by nothing substantial (empty, a bare
    # "ja"/"yes"/"ok") is asked to be completed, never saved.
    offers = (record.state or {}).get("offered_choice_terms")
    reconcile_answer, had_opening = strip_offered_opening(message, offers)
    if answer_is_offered_opening(message, offers) or (
        had_opening and is_bare_completion(reconcile_answer)
    ):
        raise AnswerIsOfferedOpening()

    state: InterviewState = dict(record.state)
    # ADR-099 cl. 11 — a button answer carries no text; the transcript keeps
    # what was chosen.
    state["messages"].append(
        {"role": "user", "content": message or (merged_text or outcome or "")}
    )
    # Ruling M-1b: the waiting follow-up's label belongs to the question this
    # message answers; a new partial-coverage follow-up sets it again.
    state.pop("follow_up_concepts", None)

    # --- Done-signal check (pre-LLM, deterministic) ---
    if outcome is None and closed is None and is_termination_signal(message):
        return await _complete_session(record, state, db, "user_ended", provider)

    current_idx = state["current_gap_index"]
    current_gap = state["critical_gaps"][current_idx]
    current_question = state["current_question"]

    # --- Ruling K-1: a gap the candidate left open (e.g. on the gaps page while
    # this interview was paused) is never asked from here on — the plan skips
    # it like a Skip would. The gap on screen now is answered as usual: its
    # answer is recorded, and the advance decision below asks nothing further
    # on it. ---
    if record.job_analysis_id is not None:
        left_open_ids = await _left_open_cluster_ids(
            record.job_analysis_id, db, user_id=record.user_id
        )
        skipped_now = list(state.get("skipped_gaps", []))
        newly = sorted(
            g for g in left_open_ids
            if g != current_gap and g in state["critical_gaps"] and g not in skipped_now
        )
        if newly:
            state["skipped_gaps"] = skipped_now + newly

    # --- ADR-089 am. 2026-12-26: a skip leaves the topic. It returns before the
    # reconcile, the ledger seam and the per-gap record: nothing is written and
    # nothing is charged. ---
    if closed is not None and closed[0] == closed_answers.SKIP:
        closed_answers.leave_topic(state, current_gap)
        record.questions_asked = state["questions_asked"]
        response = await _ask_or_complete_at(record, state, db, provider, current_idx + 1, lang)
        response.closed_answer_recorded = ClosedAnswerRecorded(answer=closed_answers.SKIP)
        return response

    # --- US163: a deferred Tier-1 gate is resolved deterministically (no LLM),
    # never run through the gap response parser / profile updater. ---
    gate_entry = _gate_entry(state, current_gap)
    if gate_entry is not None:
        return await _handle_gate_answer(
            record, state, db, provider, current_idx, gate_entry, message
        )

    # --- US165: a pending Tier-2 conflict is resolved deterministically (no LLM),
    # through the ADR-013 merge — never the gap response parser / profile updater. ---
    conflict_entry = _conflict_entry(state, current_gap)
    if conflict_entry is not None:
        return await _handle_conflict_answer(
            record, state, db, provider, current_idx, conflict_entry, message,
            outcome=outcome, merged_text=merged_text,
        )
    if outcome is not None:
        # A structured dispute answer while the current item is no dispute.
        raise OutcomeNotOffered()

    # --- E037 PQ #4: a pending import-time confirmation (N-option ambiguity) is
    # resolved deterministically (no LLM) — the user picks one of the engine's
    # options; never run through the gap response parser / profile updater. ---
    confirmation_entry = _confirmation_entry(state, current_gap)
    if confirmation_entry is not None:
        return await _handle_confirmation_answer(
            record, state, db, provider, current_idx, confirmation_entry, message
        )

    # --- #187: a reconciler-emitted interview-turn confirmation (skill dedupe,
    # entity near-dupe) surfaced on a PREVIOUS turn is resolved deterministically
    # here — NEVER re-run through the reconciler, whose stateless guard would
    # re-emit the identical confirmation and loop forever. Mirrors the
    # deterministic import-time confirmation path above. ---
    pending_conf = state.get("pending_interview_confirmation")
    if pending_conf is not None:
        return await _handle_interview_confirmation_answer(
            record, state, db, provider, current_idx, pending_conf, message, lang
        )

    skipped_set = closed_answer_undo.not_asked(state)
    addressed_set = set(state.get("addressed_gaps", []))
    clusters_by_id = state.get("gap_clusters_by_id") or {}
    current_cluster = clusters_by_id.get(current_gap, {"label": current_gap})
    cluster_label = current_cluster.get("label", current_gap)

    # --- MD-Q5 (1): the leadership-kind ask has fixed options. The answer is
    # written through the Q1 writer (`profile/leadership_kind`) in this turn's
    # transaction (commit_ops flushes, never commits): an option stores its kind
    # and needs no reconcile; an own-words answer marks the role asked and is
    # ALSO reconciled like any answer; nothing is ever read from the text. ---
    kind_option = _kind_option(current_cluster, message)
    # Q8-6 — the size follow-up's exact closed answer; anything else is
    # reconciled like any answer and the record stays open.
    size_decision = size_bullet_decision(current_cluster, message)
    # WP-V — the replace question's exact closed answer; anything else is
    # reconciled like any answer and both bullets stay.
    replace_decision = bullet_replace_decision(current_cluster, message)
    # NF-10 (adv/vault re-probe 2) — ONE rule for the three closed questions: a
    # reply that does not decide is read without Applire's question text (F-1)
    # and the question comes back once (`queue_closed_reask`, below).
    closed_reask_turn = (
        (is_bullet_replace_cluster(current_cluster) and replace_decision is None)
        or (is_size_bullet_cluster(current_cluster) and size_decision is None)
        or (is_leadership_kind_cluster(current_cluster) and kind_option is None)
    )

    # --- #853 shape 2: this message answers the no-example follow-up (one-shot,
    # popped here like the ADR-064 probe markers): it is reconciled ABOUT that
    # item, and it never raises a second follow-up. ---
    no_example_reply_item = no_example_follow_up.take_pending(state, current_gap)

    # --- Reconcile this answer into the profile (US182a / ADR-046) ---
    profile_record = await _load_profile(state["profile_id"], db)
    # ADR-063 (#480 PR 2) — the bridge is the interview's intake adapter and
    # writes through `commit_ops` itself, including the trail, the completeness
    # recompute and both clocks this function used to set by hand. It FLUSHES
    # and never commits, so the vault write and the `session.state` writes below
    # stay ONE unit — and this function's own `db.commit()` is load-bearing:
    # dropping it is a silent no-write.
    new_nos: list[str] = []
    try:
        turn = (
            _kind_option_turn(profile_record)
            if kind_option not in (None, "own_words") or size_decision is not None
            or replace_decision is not None else None
        )
        if closed is not None:
            turn = await closed_answers.record_no(
                db, profile_record, closed[1], statement=message, question=current_question,
                gap=cluster_label, session_id=record.id,
            )
            _CLOSED_NO.set(list(turn.denied_concepts))
            await closed_answer_undo.remember(
                db, record, state, gap=current_gap, concepts=turn.denied_concepts,
                question=current_question,
            )
            new_nos = list(turn.denied_concepts)
        turn = turn or await reconcile_interview_turn(
            db,
            profile_record=profile_record,
            gap=cluster_label,
            # F-1 (adv/vault): the replace question carries Applire's two
            # bullet texts; an answer that is not one of its chips is read
            # WITHOUT them, so nothing the model writes or asks can take
            # Applire's proposal for the person's words (a model-made "Soll
            # der neue Punkt … ersetzen?" with the proposal as ``incoming``).
            # NF-10: the same for the size follow-up (its question asks to
            # change a number — Luna raised its own keyless "von 38 auf 45?")
            # and for a question-shaped reply to the kind ask.
            question="" if closed_reask_turn else current_question,
            # MD-Q7 F9 — the offered opening is Applire's text, not the
            # person's: the reconciler reads only what they wrote after it
            # (the opening still reaches it as an offered choice, below).
            answer=reconcile_answer,
            provider=provider,
            session_id=str(record.id),
            lang=lang,
            # G-3 (ADR-064 amended 2026-11-04) — the choices Applire offered
            # that this answer contains, with what each names WITHOUT claiming
            # (recorded by `question_generator_with_profile`): a clicked "…,
            # aber zu X steht in meinem Profil noch nichts" is never recorded
            # as the candidate's no on X.
            offered_choices=offered_choices_in_answer(
                message, state.get("offered_choice_terms")
            ),
            # MD-Q13 N5: only the opening cut as the answer's PREFIX frames it.
            cut_opening=cut_opening_text(message, offers),
            # WP-V — a reworded held bullet runs the bullet-replace loop; its
            # proposals are asked right after this cluster (below).
            propose_replace=True,
            # #853 shape 2 — the follow-up's reply is about its item.
            answer_about=no_example_reply_item,
        )
    except ReconcileFailedError:
        # R2-13 (P-1, Hazelnut build 4) — the reconcile call failed after its
        # retry: the answer was NOT merged. Before build 4 the engine returned
        # an empty result here, the turn read as "the answer changed nothing",
        # and the branch below asked a follow-up — the candidate moved on
        # believing the answer was kept (founder UAT 2026-10-23). Now the turn
        # is "not saved": no follow-up is generated, nothing is committed (the
        # engine raises before `commit_ops`, and this function's single commit
        # is never reached), and the door answers `answer_not_saved` so the UI
        # keeps the text in the composer. `state["messages"]` shares its list
        # with `record.state` (a shallow copy above), so the optimistic append
        # is undone in place — a later commit on this db session (the agent
        # door reuses it) must not persist an answer the vault never saw.
        if state["messages"] and state["messages"][-1] == {"role": "user", "content": message}:
            state["messages"].pop()
        logger.warning("interview turn not saved: reconcile failed (session=%s)",
            record.id,
        )
        clog.debug(
            "interview turn not saved: reconcile failed (session=%s, gap=%s)",
            record.id, current_gap,
        )
        raise
    # R2-6 (4) (Hazelnut build 4) — the turn receipt decides by `changes` FIRST:
    # "nothing was recorded" only when the turn's record changed nothing. The
    # Felix crypto turn (UX re-audit 2, felix-051) committed 3× `denied_concepts`
    # AND a `no_write` item for the denial's own explanation sentence; the UI
    # rendered the `not_applied` half and asked the candidate to repeat a "no"
    # the vault already held. `turn.changes` is the committed record's change
    # list (positive content + denials + demotions + re-floors): when it holds
    # anything, the answer WAS recorded, and every response site below carries
    # no receipt. The persisted `not_applied` item itself is the committer's.
    if turn.changes and turn.no_write_receipt is not None:
        turn.no_write_receipt = None
    conflict_summaries = turn.conflict_summaries
    # #856 RULING M-5a — the switch: note "no figure" for the work this answer
    # names, in THIS turn's transaction (commit_ops flushes).
    nf_receipt = _NO_FIGURE_RECEIPT.get()
    if nf_receipt is not None and "works" not in nf_receipt:
        nf_receipt.update(await _record_no_figure_switch(
            db, record, profile_record, turn, message=reconcile_answer,
            question=current_question, cluster=current_cluster,
            door="gap" if nf_receipt.get("door") != "agent" and is_micro_session(record) else nf_receipt.get("door", "interview"),
        ))
    # The reconciled profile feeds the next/follow-up question generator below.
    updated_profile = turn.profile_dict
    decisions = [
        await _record_kind_answer(db, record, profile_record, current_cluster, kind_option, message)
        if kind_option is not None else None,
        await _record_size_decision(db, record, profile_record, current_cluster, size_decision)
        if size_decision is not None else None,
        await _record_replace_decision(db, record, profile_record, current_cluster)
        if replace_decision == "replace" else None,
    ]
    if any(d is not None for d in decisions):
        updated_profile = profile_record.profile_json
    # NF-1 (adv/vault re-probe) — a closed answer that wrote the vault says so:
    # `changes_applied` and `profile_updated_at` read the committer's own
    # change list, never the chip's empty reconcile.
    if any(d is not None and d.changes for d in decisions):
        turn.decided = True
    if any(d is not None for d in decisions):
        # NF-12 — a chip's commit moved the row (its trail at least): its
        # basis is reported, written or not.
        turn.written_at = profile_record.updated_at
    # TF-9 — this answer replied to a question about one position: the
    # receipt names the work entries its committed changes were written onto
    # (another position than the one asked about shows as that position).
    if bound_position(state, current_question) is not None:
        written = written_entity_ids(turn.changes)
        for d in decisions:
            written += written_entity_ids(getattr(d, "changes", None))
        _SAVED_TO.set(positions_written(updated_profile or profile_record.profile_json, written))
    # WP-V — one closed question per proposal, right after this cluster.
    queue_bullet_replace_asks(state, turn.replace_proposals, current_idx)
    # F-1 (adv/vault) — not one of the chips: nothing was replaced; the
    # question comes back once, FIRST, with the line saying so (queued after
    # the proposals above, so it lands right after this cluster).
    if closed_reask_turn:
        queue_closed_reask(state, current_cluster, current_idx)

    # --- ADR-064: resolve a pending denial transfer-probe BEFORE any
    # early-return branch below (hard ceiling, US185 confirmation, ...) so the
    # terminal "second denial -> partial" bump always lands, even when THIS
    # turn's answer is also the one that trips the session's hard ceiling.
    # `probing_concept`/`probing_gap` are popped UNCONDITIONALLY here — a
    # transfer probe is asked at MOST ONCE per concept, ever, regardless of
    # how its answer is later classified (evidence / another denial /
    # unproductive). `probing_concept` (not None) also marks, for the
    # advance-decision below, that THIS turn is itself a probe's answer — so
    # it is never re-evaluated as a fresh probe trigger. ---
    probing_concept: str | None = None
    if state.get("probing_gap") == current_gap:
        probing_concept = state.pop("probing_concept", None)
        state.pop("probing_gap", None)
    # F1 finding-fix (2026-07-29): escalate ONLY when the concept the probe
    # was ABOUT is itself among the concepts denied on THIS turn — not merely
    # "some denial happened" (`turn.denial_recorded` is turn-wide and says
    # nothing about WHICH concept). Matched with the SAME normaliser
    # `record_denials` uses for its own dedupe (`ats_audit._norm`, M3) so a
    # spelling/hyphenation variant can't slip the match either way.
    probe_concept_reaffirmed = probing_concept is not None and any(
        ats_norm(c) == ats_norm(probing_concept) for c in turn.denied_concepts
    )
    if probe_concept_reaffirmed:
        # A second, genuine denial of the PROBED concept: escalate its
        # DURABLE denial_level to "partial" (elicitation exhausted). This is
        # the ONLY thing that changes — the original denial (`denied`, still
        # recorded) is never touched (Global Constraint 3 / ADR-059 /
        # ADR-040): no `DeniedConcept` is deleted, no status flips off
        # `denied`. The op's applier routes to `record_denials(level_only=
        # True)`, whose F1 guarantee is that the escalation can NEVER rewrite
        # `statement` — the candidate's verbatim words from the original denial
        # stay immutable; the level is bookkeeping, not testimony content.
        #
        # ADR-063 (#480 PR 7): a typed `EscalateDenialLevel` act through
        # `commit_ops`. The hand-appended `EnrichmentRecord` the F5 finding-fix
        # added here is DELETED — invariant 3 makes the committer the trail's
        # only author, and two authors is how a write ends up with two records
        # or none. The receipt lands on the committer's receipt-only `denials`
        # list, never on `changes`: an escalation is the candidate ruling MORE
        # out and must not read as "gap addressed" to the gates that read
        # `bool(changes)` (#231/#352).
        #
        # This is a SECOND, ungrounded `commit_ops` call for the turn, beside
        # the grounded one `reconcile_interview_turn` already made (ruling 4:
        # bookkeeping is never testimony, so `TurnGrounding` stays
        # candidate-text-only). Both only flush; this function's own
        # `db.commit()` further down persists them together, so the turn is
        # still one transaction.
        from applire.services.profile.commit import CommitProvenance, commit_ops
        from applire.services.profile.reconcile.ops import EscalateDenialLevel

        await commit_ops(
            db,
            [EscalateDenialLevel(concept=probing_concept)],
            CommitProvenance(
                source="interview",
                intake="denial_probe_escalation",
                session_id=str(record.id),
                actor="candidate",
            ),
            record=profile_record,
            grounding=None,
            snapshot=None,
        )
        updated_profile = profile_record.profile_json

    # Increment questions_asked
    questions_asked = state.get("questions_asked", 1) + 1
    state["questions_asked"] = questions_asked
    record.questions_asked = questions_asked

    # Deterministic gap-progress (US182a): a profile mutation means the answer
    # addressed the gap. "declined" is already handled upstream by
    # is_termination_signal, so an answer that changes nothing -> follow up once.
    addressed = turn.addressed
    # #259 sufficiency criterion (b): an explicit denial (#231) is a TERMINAL
    # answer — never re-asked. F8 (interview_bridge.py) deliberately keeps
    # `addressed` False on a denial-only turn (a denial must never read as a
    # CONFIRMED strength / trigger the ledger UPGRADE below), but that turn
    # still resolves the gap for advance purposes — it just falls into a
    # separate OR branch instead of widening `addressed` itself, so the F8
    # ledger-upgrade guard is untouched by this.
    denial_recorded = turn.denial_recorded

    # --- #352 / ADR-059 clause 3: the ledger polarity seam. A recorded denial reverses the
    # matching requirement on the persisted row. It raises nothing (R2-5, issue 859).
    #
    # ADR-089 clause 2: the seam runs BEFORE the hard-ceiling check now. Before
    # it, the ceiling returned first — so a Gap-Click turn (hard_ceiling=1)
    # never reached the seam at all, and neither did the turn that tripped a
    # full interview's budget. The per-gap record below classifies the
    # cluster's members against the ledger as this seam leaves it, so every
    # answered turn must pass through it first.
    #
    # Placed BEFORE the ADR-064 transfer probe, which `return`s: a denial that
    # triggers a probe must still reverse on its own turn, not a turn later.
    # A no-op for guided/Mode-B (no ledger) and for clusters whose concepts
    # don't normalize-match any ledger entry. The same turn's single commit
    # persists it. ---
    if denial_recorded and closed is None:
        # RULING F-3: what a typed no closes is shown and can be taken back too.
        new_nos = [
            str(c.new_value) for c in turn.changes
            if c.section == "metadata" and c.field == "denied_concepts" and c.action == "added"
        ]
        await closed_answer_undo.remember(
            db, record, state, gap=current_gap, concepts=new_nos,
            question=current_question, typed=True,
        )
        _TYPED_NO.set(bool(new_nos))
    if addressed or denial_recorded:
        await _record_denials_on_ledger(state, current_gap, message, db, new_nos=new_nos)
    # ADR-089 cl. 2 / ADR-100 cl. 9 amended 2026-12-26 (R2-5): what the answer shows is
    # judged BEFORE the per-gap record reads the ledger, so `open_concepts` follows the
    # answer. `no_write_already_known` (#763): an earlier turn wrote the text; it was judged
    # then against every requirement, and is judged now only if that call had failed.
    judged: dict[str, str] = {}
    # RULING F-3: a click says only what it names. Nothing is judged after it.
    if closed is None and (
        addressed
        or denial_recorded
        or getattr(turn, "no_write_receipt", None) == "no_write_already_known"
    ):
        judged = await _judge_turn(
            state, db, provider, current_gap=current_gap, updated_profile=updated_profile,
            session_id=str(record.id), denial_recorded=denial_recorded, new_nos=new_nos,
        )

    # --- ADR-089 clauses 2/3: the per-gap record. Classify the cluster's open
    # members as facts against the ledger the seam just wrote, and charge the
    # answered turn to the cluster's cross-session budget — flushed, persisted
    # by this turn's one commit. `None` for a turn that answered no recorded
    # cluster (MODE B, a legacy session): those keep the pre-ADR-089 path. ---
    recorded_cluster, open_members = await _record_cluster_turn(
        record, state, db, current_gap=current_gap, answer=message,
        updated_profile=updated_profile,
        # MD-Q5 (2): a limit stated in answer to a scope question knows which
        # bar it answers — the scope cluster keeps the ids this turn recorded.
        recorded_limits=(
            list(turn.denied_concepts or [])
            if is_scope_cluster((state.get("gap_clusters_by_id") or {}).get(current_gap))
            else None
        ),
        # WP-Q6 (b) (ADR-075 amended 2026-11-15): the answer to a scope question
        # is the person's statement on THAT bar — stored against it whatever the
        # reconcile extracted (wave-1a delivery: "Die dauerhafte Spanne von 120
        # wäre für mich der nächste Schritt" → ``"denials": []``). The text the
        # reconciler read: the offered opening cut, never Applire's words.
        scope_answer=(
            reconcile_answer
            if is_scope_cluster((state.get("gap_clusters_by_id") or {}).get(current_gap))
            else None
        ),
        charge=no_example_reply_item is None,
        judged=judged,
    )
    if new_nos:
        # RULING RP-1: the other topics' records follow in the same turn, before the
        # next question is chosen.
        await closed_answer_undo.settle_topics(
            db, state, gap=current_gap, profile_json=updated_profile)
    cluster_coverage = _coverage_of(recorded_cluster)
    # Ruling K-1 — the candidate left this gap open while its question was on
    # screen (another window, the gaps page mid-interview): the answer is
    # recorded above, and nothing further is asked on it — no probe, no
    # follow-up, no retry; the session advances.
    left_open_now = recorded_cluster is not None and gap_coverage.is_left_open(recorded_cluster)
    # ADR-069 cl. 3 / ADR-089 amended 2026-11-14 (WP-Q2 a): a scope cluster's one
    # fact-built question is asked once. Its budget is 1 (gap_coverage.remaining_budget),
    # which already closes the partial-coverage and the deferred follow-up; the
    # no-change retry and the "more specific" follow-up count against the GLOBAL
    # per-gap figure, so they are closed here, and the turn always advances.
    scope_turn = is_fact_built_cluster((state.get("gap_clusters_by_id") or {}).get(current_gap))
    # L5 (MD-Q3): the kind ask was answered — record the roles it covered, so no
    # later session of this person asks them again (read by `_kind_asked_keys`).
    kind_cluster = (state.get("gap_clusters_by_id") or {}).get(current_gap)
    if is_leadership_kind_cluster(kind_cluster):
        state[KIND_ASKED_STATE_KEY] = list(dict.fromkeys([
            *(state.get(KIND_ASKED_STATE_KEY) or []),
            *(kind_entry_key(e) for e in kind_cluster.get("entries") or [] if isinstance(e, dict)),
        ]))

    # --- RULING I-5: the refused-denial topic bookkeeping (``refusal_reask``).
    # Counted on every turn that reaches here, so a refusal on a turn the gap's
    # own follow-up answers is known as the second one. ---
    reask_cluster = (state.get("gap_clusters_by_id") or {}).get(current_gap)
    asks_here = refusal_reask.count_turn(state, current_gap)
    reask_turn = refusal_reask.is_reask_turn(state, current_gap, current_idx)
    first_refusal = refusal_reask.note_refusal(
        state, current_gap, list(getattr(turn, "refused_denials", None) or []),
        state.get("gap_clusters_by_id") or {},
    )

    # --- Hard ceiling check ---
    if questions_asked >= state["hard_ceiling"]:
        state["addressed_gaps"] = state.get("addressed_gaps", []) + [current_gap]
        # A session that hits its ceiling completes here, BEFORE the US185
        # confirmation-surfacing branch below — so carry any reconciler ambiguity
        # into the completion response instead of silently dropping it.
        #
        # #669 residual (2026-09-17 close-out) — `lang` (resolved once above,
        # for this whole turn) was omitted here, so `_to_confirmation_prompts`
        # silently fell back to its `"en"` default regardless of the session's
        # actual language. Pass it through, same as `_ask_confirmation`'s call.
        return await _complete_session(
            record, state, db, "max_questions_reached", provider, profile_record,
            pending_confirmations=_to_confirmation_prompts(turn.pending_confirmations, lang)
            if turn.pending_confirmations
            else None,
            conflict_summaries=conflict_summaries or None,
            changes_applied=_turn_wrote(turn),
            profile_updated_at=getattr(turn, "written_at", None),  # NF-1
            denial_recorded=turn.denial_recorded,
            no_write_receipt=turn.no_write_receipt,  # #763
            cluster_coverage=cluster_coverage,
        )

    # #187 — consume the one-shot resolving flag BEFORE the re-ask check below.
    # The primary resolution path is the deterministic handler above; this flag is
    # the ordering backstop that guarantees a re-emitted identical confirmation can
    # never re-loop (the flag was previously popped AFTER the re-ask, so the
    # advance logic was unreachable whenever the reconciler re-emitted a
    # confirmation — the loop).
    resolving_confirmation = state.pop("resolving_confirmation", False)

    # --- #853 shape 2 (ruled) + B4 (delivery re-probe 2026-11-29): "Zu X kann
    # ich kein konkretes Beispiel nennen" stored no denial
    # (``ReconcileResult.no_example``); the interview owes ONE follow-up about
    # X, once per item and session, never on the follow-up's own reply turn,
    # never for a gap the person left open. It is a question of its own: the
    # gap's budget neither gates it nor pays for it, and a turn a confirmation
    # takes parks it for right after the confirmation (below). Read here,
    # before the confirmation branch, so that turn does not lose it. ---
    no_example_item = (
        no_example_follow_up.next_item(state, [
            # #856 (Lead I's note): a missing FIGURE is never asked about as
            # "have you worked with it?" — it is the no-figure statement.
            n for n in getattr(turn, "no_example", None) or []
            if not no_figure_items.is_missing_figure_item(n)
        ])
        if no_example_reply_item is None
        and not left_open_now
        and not scope_turn
        and not reask_turn
        else None
    )
    # B4: a turn whose only content for this gap was "no example" does not
    # mark the gap addressed when the interview moves on.
    no_example_only = (
        bool(getattr(turn, "no_example", None)) and not addressed and not denial_recorded
    )

    # --- US185: an unresolved ambiguity becomes a targeted confirmation question.
    # The reconciler never guesses entity identity (synonym role, project-vs-
    # position, DE<->EN employer); it asks. Surface that before advancing —
    # unless this turn is itself resolving a prior confirmation (#187). ---
    if turn.pending_confirmations and not resolving_confirmation:
        # 783:179 — the confirmation is asked FIRST, but the follow-up this
        # answer earned is owed after it: park the facts the follow-up gate
        # read on this turn; `_handle_interview_confirmation_answer` asks it
        # once the confirmation (and its queue) is resolved.
        if recorded_cluster is not None and addressed and open_members and not left_open_now:
            state["deferred_follow_up"] = {
                "gap": current_gap,
                "open_members": list(open_members),
                "recorded_denials": [str(d) for d in (turn.denied_concepts or []) if d],
            }
        # B4 — the no-example follow-up this answer owes is asked right after
        # the confirmation; it takes precedence over the deferred follow-up.
        if no_example_item is not None:
            no_example_follow_up.owe(state, current_gap, no_example_item)
        return _with_coverage(
            await _ask_confirmation(record, state, db, turn, current_gap, current_idx),
            cluster_coverage,
        )

    # --- Advance decision ---
    # The per-gap counter, read AFTER the record: `_record_cluster_turn` keeps
    # it equal to the cluster's cross-session `outcome.asked` (ADR-089 clause
    # 1), so every `questions_for_gap < per_gap` gate below spends the shared
    # budget, not a per-session one.
    questions_for_gap = state.get("questions_per_gap", {}).get(current_gap, 1)

    # --- #853 shape 2: the owed no-example follow-up (read above). Precedence
    # over the ADR-064 probe and the coverage follow-ups: it is the question
    # this answer leaves open about X itself. ---
    if no_example_item is not None:
        return _with_coverage(
            await _ask_no_example_follow_up(
                record, state, db, current_gap, current_idx, no_example_item, turn, lang,
            ),
            cluster_coverage,
        )

    # --- ADR-064: the denial transfer probe. A DIRECT-level denial of a
    # JD-critical concept gets exactly ONE follow-up aimed at the broader
    # skill area instead of advancing immediately — but only on a genuine
    # denial-only turn (`not addressed`; a turn that also produced real
    # profile content elsewhere keeps advancing exactly as today), never on
    # the probe's OWN answer turn (`probing_concept is None` — that turn was
    # already resolved above, before the hard-ceiling check), never past the
    # per-gap retry budget, and never when a US185 confirmation is already
    # owed. `_select_denial_probe_concept` is the ONE deterministic (pure
    # Python) trigger; only the follow-up's WORDING is the model's (Task 3).
    # ADR-089 clause 2 precedence: probe > partial coverage > no change. ---
    if (
        _DENIAL_TRANSFER_PROBE_ENABLED
        and not addressed
        and denial_recorded
        and probing_concept is None
        and not resolving_confirmation
        and not left_open_now
        and not reask_turn
        and questions_for_gap < INTERVIEW_MAX_QUESTIONS_PER_GAP
    ):
        probe_concept = await _select_denial_probe_concept(
            state, turn, updated_profile, db, current_gap
        )
        if probe_concept is not None:
            return _with_coverage(
                await _ask_denial_probe(
                    record, state, db, provider, current_gap, current_idx,
                    probe_concept, updated_profile, turn, questions_for_gap, lang,
                    profile_record,
                ),
                cluster_coverage,
            )

    # --- ADR-089 clause 2 (an exception under ADR-058 clause 4, bounded): the
    # partial-coverage follow-up. The answer changed the vault (`addressed`),
    # yet members of the cluster are still OPEN on the record and this answer
    # did not name them (ruling B-4) — a requirement the answer left out — and
    # the cluster has budget left: ask ONE follow-up aimed at exactly those
    # members. Whether to ask is these facts; how to phrase it is the model's.
    # A turn with no record (MODE B, legacy) never gets here. ---
    if (
        recorded_cluster is not None
        and addressed
        and open_members
        and not resolving_confirmation
        and not left_open_now
        and not reask_turn
        and gap_coverage.remaining_budget(recorded_cluster, INTERVIEW_MAX_QUESTIONS_PER_GAP) > 0
    ):
        follow_up = await _ask_partial_coverage_follow_up(
            record, state, db, provider, current_gap, current_idx, open_members,
            updated_profile, turn, questions_for_gap, lang, cluster_coverage,
        )
        if follow_up is not None:
            return follow_up
        # Ruling M-1: the drafting model judged every literally-open member
        # covered by this answer in other words — no follow-up, nothing spent;
        # the addressed turn advances below like any other.

    # --- Ruling M-1c: the no-change retry on a recorded cluster judges, in its
    # own drafting call, whether the answer covered the open members in other
    # words (it restated the profile, so the vault did not change). Nothing
    # left → no retry, nothing spent: the turn advances like an addressed one.
    retry_judged_covered = False
    if (
        not addressed
        and not denial_recorded
        and not resolving_confirmation
        and not left_open_now
        and not scope_turn
        and not reask_turn
        # B4: the follow-up's reply settles its item; "a more specific
        # example" after "no example" is never asked.
        and no_example_reply_item is None
        and questions_for_gap < INTERVIEW_MAX_QUESTIONS_PER_GAP
        and recorded_cluster is not None
        and cluster_coverage is not None
        and cluster_coverage.open_concepts
    ):
        retry = await _ask_no_change_retry(
            record, state, db, provider, current_gap, current_idx,
            list(cluster_coverage.open_concepts), updated_profile, turn,
            questions_for_gap, lang, cluster_coverage, conflict_summaries,
        )
        if retry is not None:
            return retry
        retry_judged_covered = True

    if (
        addressed
        or denial_recorded
        or resolving_confirmation
        or questions_for_gap >= INTERVIEW_MAX_QUESTIONS_PER_GAP
        or retry_judged_covered
        or left_open_now
        or scope_turn
        or reask_turn
        or no_example_reply_item is not None
    ):
        # Advance to next gap
        if not no_example_only:
            state["addressed_gaps"] = state.get("addressed_gaps", []) + [current_gap]
        await _replan_leadership_kind(state, updated_profile, db, record.user_id, current_idx)
        # Q8-6 — a corrected size left bullets naming the old number: ask
        # about each right away (queued right after this cluster).
        queue_size_bullet_asks(state, updated_profile, current_idx)
        # F-1: the replace re-ask stays the very next question.
        keep_reask_next(state, current_idx)
        # RULING I-5: leaving a gap whose denial this turn refused queues its
        # ONE re-ask at the end of the session's queue.
        if refusal_reask.should_queue(
            state, current_gap,
            first_refusal=first_refusal,
            budget_left=(
                gap_coverage.remaining_budget(recorded_cluster, INTERVIEW_MAX_QUESTIONS_PER_GAP)
                if recorded_cluster is not None
                else max(0, INTERVIEW_MAX_QUESTIONS_PER_GAP - questions_for_gap)
            ),
            asks_here=asks_here,
            reask_turn=reask_turn,
            excluded=left_open_now or scope_turn or bool((reask_cluster or {}).get("kind")),
        ):
            refusal_reask.queue(state, current_gap, state.get("current_question"))
        skipped_set_updated = closed_answer_undo.not_asked(state)
        next_index = _next_valid_index(
            state["critical_gaps"], current_idx + 1, skipped_set_updated
        )
        state["current_gap_index"] = next_index
        gaps_remaining = _count_remaining(
            state["critical_gaps"], next_index, skipped_set_updated
        )

        # Gap exhaustion check — #259: named sufficiency predicate (every gap
        # from here on is addressed, denied, or triaged as a true gap/skipped).
        # Same arithmetic _count_remaining already computed above; naming it
        # makes "termination = sufficiency OR budget OR user-done" an explicit,
        # independently testable seam rather than an implicit `<= 0` check.
        if is_interview_sufficient(state["critical_gaps"], next_index, skipped_set_updated):
            # #380: the terminal turn's denial must reach the caller ON this
            # response (ADR-059 — the flag is the honest status, and the
            # captured 2026-08-15 instance completed exactly here). The
            # hard-ceiling twin above already threads it.
            #
            # ADR-089 — a micro-session now completes HERE (its ceiling no
            # longer ends it on the first answer), so the single-turn caller's
            # `changes_applied` (resolve_gap's addressed/no_change split) and
            # the reconciler's pending conflicts travel on this completion too.
            return await _complete_session(
                record, state, db, "gaps_resolved", provider, profile_record,
                conflict_summaries=conflict_summaries or None,
                changes_applied=_turn_wrote(turn),
                profile_updated_at=getattr(turn, "written_at", None),  # NF-1
                denial_recorded=turn.denial_recorded,
                no_write_receipt=turn.no_write_receipt,  # #763
                cluster_coverage=cluster_coverage,
            )

        # Generate next question
        next_gap = state["critical_gaps"][next_index]
        next_category = (state.get("gap_categories") or {}).get(next_gap)
        job_context: dict | None = None
        if state.get("mode") == "guided":
            job_context = await _load_job_context(state["job_id"], db, user_id=record.user_id)

        next_q_data = await _cluster_question(
            state,
            updated_profile,
            provider,
            db,
            user_id=record.user_id,
            session_id=str(record.id),
            gap_category=next_category,
            job_context=job_context,
            lang=lang,
        )
        next_question = next_q_data["question"]
        next_choices = next_q_data["choices"]
        state["current_question"] = next_question
        state["current_choices"] = next_choices
        state["messages"].append({"role": "assistant", "content": next_question})
        record.state = state
        record.updated_at = datetime.now(timezone.utc)
        # ONE commit per turn (#179): the reconciler's profile write (~line 1164)
        # and this transcript write share the turn's transaction. Never commit
        # between them — an early commit would persist the profile while a failed
        # question call rolls the transcript back (a real partial commit).
        await db.commit()

        return SessionMessageResponse(
            complete=False,
            question=next_question,
            gaps_remaining=gaps_remaining,
            pending_conflicts=conflict_summaries if conflict_summaries else None,
            choices=next_choices,
            current_gap_id=_current_gap_id(state),
            addressed_gap_ids=list(state.get("addressed_gaps", [])),
            # #380: every response built from a reconciled turn carries the
            # turn's fact — False is "no denial this turn", None is reserved
            # for responses with no reconciled turn behind them.
            denial_recorded=turn.denial_recorded,
            no_write_receipt=turn.no_write_receipt,  # #763
            # ADR-089 — the same holds for `changes_applied` now that a turn
            # may be followed by a follow-up rather than a completion: the
            # agent door's addressed/partly_covered/no_change split reads it.
            changes_applied=_turn_wrote(turn),
            profile_updated_at=getattr(turn, "written_at", None),  # NF-1
            cluster_coverage=cluster_coverage,
        )

    else:
        # Follow-up: stay on current gap
        qpg = dict(state.get("questions_per_gap", {}))
        qpg[current_gap] = questions_for_gap + 1
        state["questions_per_gap"] = qpg

        # #301: the hint is prompt text the follow-up prompt tells the model to
        # LEAD with, so it must carry the gap's label, never its internal id
        # (`cluster-data-modeling` was read as ML clustering — see
        # interview_graph.gap_display_label for the run-7 evidence).
        follow_up_hint = (
            "ask for a more specific or concrete example related to "
            f"{gap_display_label(state, current_gap)}"
        )
        gap_category = (state.get("gap_categories") or {}).get(current_gap)

        follow_up_data = await question_generator_with_profile(
            state,
            updated_profile,
            provider,
            gap_category=gap_category,
            follow_up_hint=follow_up_hint,
            lang=lang,
        )
        follow_up_question = follow_up_data["question"]
        state["current_question"] = follow_up_question
        state["current_choices"] = None
        state["messages"].append({"role": "assistant", "content": follow_up_question})
        record.state = state
        record.updated_at = datetime.now(timezone.utc)
        await db.commit()

        gaps_remaining = _count_remaining(
            state["critical_gaps"],
            current_idx,
            closed_answer_undo.not_asked(state),
        )

        return SessionMessageResponse(
            complete=False,
            question=follow_up_question,
            gaps_remaining=gaps_remaining,
            pending_conflicts=conflict_summaries if conflict_summaries else None,
            choices=None,
            current_gap_id=_current_gap_id(state),
            addressed_gap_ids=list(state.get("addressed_gaps", [])),
            denial_recorded=turn.denial_recorded,  # #380
            no_write_receipt=turn.no_write_receipt,  # #763
            changes_applied=_turn_wrote(turn),  # ADR-089
            profile_updated_at=getattr(turn, "written_at", None),  # NF-1
            cluster_coverage=cluster_coverage,
        )


async def _judged_draft(
    draft, focus: list[str], current_gap: str
) -> tuple[dict, list[str], str]:
    """Rulings M-1/M-1c — draft a follow-up whose drafting call also judges
    which of ``focus`` the answer covered in other words.

    ``draft(focus)`` returns the generator's dict; its ``follow_up_remaining``
    (absent → the whole focus, the behaviour before the ruling) is what is
    left to ask. A self-contradicting reply — requirements left, no question —
    is drafted once more for exactly what is left (adversarial pass,
    2026-09-26), never silently dropped. Returns ``(q_data, remaining,
    question)``; an empty ``question`` means ask nothing.
    """
    q_data = await draft(focus)
    remaining = list(q_data.get("follow_up_remaining", focus))
    question = str(q_data.get("question") or "").strip()
    if remaining and not question:
        logger.warning("Follow-up: the draft left %d open but wrote no question — retrying once",
            len(remaining),
        )
        clog.debug(
            "Follow-up on %s: the draft left %s open but wrote no question — retrying once",
            current_gap, remaining,
        )
        q_data = await draft(remaining)
        remaining = list(q_data.get("follow_up_remaining", remaining))
        question = str(q_data.get("question") or "").strip()
    if not remaining:
        logger.info("Follow-up not asked: the answer covered the open items in other words")
        clog.debug(
            "Follow-up on %s not asked: the answer covered %s in other words",
            current_gap, q_data.get("covered_by_answer") or focus,
        )
        return q_data, [], ""
    if not question:
        logger.warning("Follow-up not asked: no question drafted for %d open item(s)", len(remaining))
        clog.debug("Follow-up on %s not asked: no question drafted for %s", current_gap, remaining)
    return q_data, remaining, question


async def _ask_no_change_retry(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    current_gap: str,
    current_idx: int,
    retry_focus: list[str],
    updated_profile: dict,
    turn,
    questions_for_gap: int,
    lang: str,
    cluster_coverage: ClusterCoverage | None,
    conflict_summaries: list,
) -> SessionMessageResponse | None:
    """Ruling M-1c (ADR-089 amended 2026-09-26) — the "be more specific"
    retry after an answer that changed nothing in the vault, on a cluster
    with a per-gap record. ``retry_focus`` is the record's OPEN members (all
    of them: an answer that restated the profile, or named a requirement
    without substance, changed nothing — the literal B-4 filter does not
    apply here). The retry's drafting call judges which of them the answer
    covered in other words; when nothing is left, returns ``None`` with the
    state untouched (no question, no budget slot) and the caller advances —
    the re-analysis decides coverage, the record stays strict. Otherwise asks
    the retry, labelled with what is left (ruling M-1b).
    """
    gap_category = (state.get("gap_categories") or {}).get(current_gap)
    # #301: the hint carries the gap's label, never its internal id.
    follow_up_hint = (
        "ask for a more specific or concrete example related to "
        f"{gap_display_label(state, current_gap)}"
    )

    async def _draft(focus: list[str]) -> dict:
        return await question_generator_with_profile(
            state,
            updated_profile,
            provider,
            gap_category=gap_category,
            follow_up_hint=follow_up_hint,
            lang=lang,
            retry_focus=list(focus),
        )

    _q_data, remaining, question = await _judged_draft(_draft, list(retry_focus), current_gap)
    if not question:
        return None

    qpg = dict(state.get("questions_per_gap", {}))
    qpg[current_gap] = questions_for_gap + 1
    state["questions_per_gap"] = qpg
    state["current_question"] = question
    state["current_choices"] = None
    state["follow_up_concepts"] = remaining
    state["messages"].append({"role": "assistant", "content": question})
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()  # ONE commit per turn (#179)

    return SessionMessageResponse(
        complete=False,
        question=question,
        gaps_remaining=_count_remaining(
            state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
        ),
        pending_conflicts=conflict_summaries if conflict_summaries else None,
        choices=None,
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
        denial_recorded=turn.denial_recorded,  # #380
        no_write_receipt=turn.no_write_receipt,  # #763
        changes_applied=_turn_wrote(turn),  # ADR-089
        profile_updated_at=getattr(turn, "written_at", None),  # NF-1
        cluster_coverage=cluster_coverage,
        follow_up_concepts=remaining,
    )


async def _ask_partial_coverage_follow_up(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    provider: LLMProvider,
    current_gap: str,
    current_idx: int,
    open_members: list[str],
    updated_profile: dict,
    turn,
    questions_for_gap: int,
    lang: str,
    cluster_coverage: ClusterCoverage | None,
) -> SessionMessageResponse | None:
    """ADR-089 clause 2 — the ONE follow-up a partially covering answer earns.

    Spends the cluster's next budget slot exactly like the no-change retry
    (``questions_per_gap`` + 1; the answer to it is charged on the record by
    its own turn). The question is drafted by the MODE A generator with the
    cluster narrowed to its open members and a follow-up focus naming them
    (``follow_up_focus``) — so the choices keep the #110/ADR-062 grounding
    guard and the ADR-064 coverage rules, and the US265 nudge stays off (the
    cluster's opening question already had it).

    Ruling M-1 (ADR-089 amended 2026-09-25): ``open_members`` is the LITERAL
    focus — the candidates. The same drafting call judges which of them the
    answer covered in other words (``covered_by_answer``, the model's
    judgement per ADR-062) and asks only about the rest. When nothing is left,
    returns ``None`` with the session state as it found it: no question, no
    budget slot spent, the cluster's members untouched — the caller advances.
    The judgement never reaches the per-gap record; coverage stays strict.

    Ruling A1-R8-1 = B (D-30, Hazelnut build 5): a no closes the topic. When
    the turn recorded any no, the cluster earns no partial-coverage follow-up —
    returns ``None`` before any budget is spent, and the caller advances. The
    fact is the turn's own recorded denials, never a reading of the answer:
    the drafting call could not be brought to read a no in narrower words
    ("coding assistants") as an answer to the posting's wider term, 0 of 39
    replays, so the candidate was asked the same limit twice and the summary
    listed it twice. The founder accepts that an unrelated open member of the
    same cluster loses its one follow-up.
    """
    if any(str(d).strip() for d in (getattr(turn, "denied_concepts", None) or []) if d):
        logger.info("Follow-up not asked: the answer recorded a no, which closes the topic (A1-R8-1)")
        clog.debug(
            "Follow-up on %s not asked: the answer recorded a no, which closes the topic (A1-R8-1)",
            current_gap,
        )
        return None
    qpg_before = dict(state.get("questions_per_gap", {}))
    clusters_before = state.get("gap_clusters_by_id")
    qpg = dict(qpg_before)
    qpg[current_gap] = questions_for_gap + 1
    state["questions_per_gap"] = qpg
    gap_category = (state.get("gap_categories") or {}).get(current_gap)
    # The follow-up is ABOUT the open members: the session's copy of the
    # cluster narrows to them, so the question's "Constituent gaps", the #188
    # seam and the probe selection of the follow-up's own answer all read the
    # same set the record lists as open.
    clusters_by_id = dict(state.get("gap_clusters_by_id") or {})
    if isinstance(clusters_by_id.get(current_gap), dict):
        clusters_by_id[current_gap] = {**clusters_by_id[current_gap], "gaps": list(open_members)}
        state["gap_clusters_by_id"] = clusters_by_id

    async def _draft(focus: list[str]) -> dict:
        return await _cluster_question(
            state,
            updated_profile,
            provider,
            db,
            user_id=record.user_id,
            session_id=str(record.id),
            gap_category=gap_category,
            lang=lang,
            follow_up_focus=list(focus),
        )

    q_data, remaining, question = await _judged_draft(_draft, list(open_members), current_gap)
    if not question:
        state["questions_per_gap"] = qpg_before
        state["gap_clusters_by_id"] = clusters_before
        return None
    if remaining != list(open_members):
        # The follow-up is ABOUT what is left, so the session's copy narrows
        # to it (the #188 seam and probe selection of its answer read it).
        clusters_by_id = dict(state.get("gap_clusters_by_id") or {})
        if isinstance(clusters_by_id.get(current_gap), dict):
            clusters_by_id[current_gap] = {**clusters_by_id[current_gap], "gaps": remaining}
            state["gap_clusters_by_id"] = clusters_by_id
    choices = q_data.get("choices")
    state["current_question"] = question
    state["current_choices"] = choices
    state["follow_up_concepts"] = remaining
    state["messages"].append({"role": "assistant", "content": question})
    record.state = state
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()  # ONE commit per turn (#179)

    gaps_remaining = _count_remaining(
        state["critical_gaps"], current_idx, closed_answer_undo.not_asked(state)
    )
    return SessionMessageResponse(
        complete=False,
        question=question,
        gaps_remaining=gaps_remaining,
        pending_conflicts=turn.conflict_summaries if turn.conflict_summaries else None,
        choices=choices,
        current_gap_id=_current_gap_id(state),
        addressed_gap_ids=list(state.get("addressed_gaps", [])),
        denial_recorded=turn.denial_recorded,
        no_write_receipt=turn.no_write_receipt,  # #763
        changes_applied=_turn_wrote(turn),
        profile_updated_at=getattr(turn, "written_at", None),  # NF-1
        cluster_coverage=cluster_coverage,
        follow_up_concepts=remaining,
    )


# ---------------------------------------------------------------------------
# GET /api/session/{session_id}
# ---------------------------------------------------------------------------


async def get_session_state(
    session_id: uuid.UUID,
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> SessionStateResponse:
    uid = resolve_user_id(user_id, site="session.get_session_state")
    record = await owned_row(db, InterviewSession, session_id, uid)
    if record is None:
        raise LookupError(f"Session {session_id} not found")

    state: InterviewState = dict(record.state)
    profile_record = await _load_profile(state["profile_id"], db)
    profile_data = MasterProfileData.model_validate(profile_record.profile_json)
    completeness = profile_data.calculate_completeness()

    current_question: str | None = None
    gaps_remaining = 0
    status_str: str = record.status

    if record.status == "active":
        current_question = state.get("current_question") or None
        idx = state.get("current_gap_index", 0)
        skipped = closed_answer_undo.not_asked(state)
        gaps_remaining = _count_remaining(
            state.get("critical_gaps", []),
            idx,
            skipped,
        )

    # Treat expired sessions (past expires_at) as "expired" status. Coerce a
    # naive timestamp (some backends/drivers drop tzinfo) to UTC before comparing.
    expires_at = record.expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if (
        expires_at is not None
        and datetime.now(timezone.utc) > expires_at
        and record.status != "complete"
    ):
        status_str = "expired"

    closed_no_open, closed_no_requirements = await closed_answer_undo.open_receipt(
        db, record, profile_record.profile_json
    )
    return SessionStateResponse(
        session_id=record.id,
        job_id=record.job_analysis_id,
        mode=record.mode,
        status=status_str,
        questions_asked=record.questions_asked,
        hard_ceiling=record.hard_ceiling,
        current_question=current_question,
        current_position=_position_model(bound_position(state, current_question)),
        gaps_remaining=gaps_remaining,
        closed_no_open=closed_no_open,
        closed_no_requirements=closed_no_requirements,
        completeness_score=completeness,
        created_at=record.created_at,
        updated_at=record.updated_at,
        expires_at=record.expires_at,
    )


# ---------------------------------------------------------------------------
# Completion helper
# ---------------------------------------------------------------------------


async def _complete_session(
    record: InterviewSession,
    state: InterviewState,
    db: AsyncSession,
    reason: str,
    provider: LLMProvider,
    profile_record: MasterProfile | None = None,
    pending_confirmations: list | None = None,
    conflict_summaries: list | None = None,
    changes_applied: bool | None = None,
    denial_recorded: bool | None = None,
    cluster_coverage: ClusterCoverage | None = None,
    no_write_receipt: str | None = None,
    profile_updated_at: datetime | None = None,
) -> SessionMessageResponse:
    record.state = state
    record.status = "complete"
    record.updated_at = datetime.now(timezone.utc)
    await db.commit()

    # Capture scalars off `record` BEFORE any further commit/rollback below —
    # a rollback (e.g. the IntegrityError branch inside analyze_gaps' idempotency
    # race handling) unconditionally expires ORM state regardless of
    # expire_on_commit, and a later lazy-load on an expired attribute inside an
    # async session raises (sync IO in an async context). Mirrors the
    # capture-ids-before-commit lesson from #122/#207.
    session_id = record.id
    job_analysis_id = record.job_analysis_id
    record_user_id = record.user_id
    fallback_questions_asked = record.questions_asked

    # Also read off profile_record's completeness NOW, before analyze_gaps runs
    # below — same expiry hazard as `record` above.
    # issue #245 — this must never propagate: `record.status` is ALREADY
    # committed 'complete' above, so a scoring failure here must not turn an
    # already-successful completion into a 500 that strands the frontend on
    # the last question with no way to learn the session actually finished
    # (the DB says complete; the response the caller sees must agree). Same
    # best-effort contract as advance_flow_on_interview_complete/analyze_gaps
    # immediately below — mirrors their try/except, not new behaviour.
    completeness = 0.0
    if profile_record is None and state.get("profile_id"):
        # 789:L47 (M3) — the done-signal path completes before the turn loads
        # the profile; without this read "Ich bin fertig" reported 0.0 ("0 %").
        try:
            profile_record = await _load_profile(state["profile_id"], db)
        except Exception:
            logger.warning("Profile load for completeness failed (session %s)", session_id)
    if profile_record is not None:
        try:
            profile_data = MasterProfileData.model_validate(profile_record.profile_json)
            completeness = profile_data.calculate_completeness()
        except Exception as _exc:
            logger.warning(
                "Completeness scoring failed on interview completion for session %s; "
                "reporting 0.0 (recoverable — profile health view recomputes it) (%s)",
                record.id, type(_exc).__name__,
            )
            clog.debug(
                "Completeness scoring failed on interview completion for session %s; "
                "reporting 0.0 (recoverable — profile health view recomputes it)",
                record.id,
                exc_info=True,
            )

    # Issue #68: completing the interview must move the flow off the 'interview'
    # step, else resuming from the dashboard re-opens it with a fresh session.
    # Lazy import to avoid a session<->flow import cycle (mirrors the lazy-import
    # pattern in flow.orchestrator.advance_flow). Best-effort: the interview is
    # already committed complete above; advancing the flow is a recoverable
    # convenience (the Generate-CV button re-advances idempotently), so a failure
    # here must not break the completion response.
    from applire.services.flow.orchestrator import advance_flow_on_interview_complete
    try:
        await advance_flow_on_interview_complete(session_id, db)
    except Exception as _exc:
        logger.warning(
            "Flow advance after interview completion failed for session %s; "
            "flow left on 'interview' step (recoverable via Generate CV) (%s)",
            session_id, type(_exc).__name__,
        )
        clog.debug(
            "Flow advance after interview completion failed for session %s; "
            "flow left on 'interview' step (recoverable via Generate CV)",
            session_id,
            exc_info=True,
        )

    # #240: an interview that closed gap clusters must refresh the match score
    # that reaches the gaps page / CV workspace — without this, FlowSession.
    # gap_analysis_id stays pointed at the pre-interview row forever (analyze_gaps
    # only repoints the flow on ITS OWN recompute paths — /gaps/refresh,
    # gap-click — never on interview completion, which advanced the flow's step
    # but never touched the gap-analysis FK). Runs for every completion reason
    # (gaps_resolved, user_ended, max_questions_reached — the targeted
    # micro-session resolve_gap rides) so every way an interview ends refreshes
    # the score.
    #
    # ADR-089 clause 5 — the recompute is ANSWER-DRIVEN: `answer_scope` names
    # what this session touched (the clusters it worked, and every answer it
    # received — a self-correction outside the answered cluster must still be
    # able to lower that requirement). Outside the touched set a downward move
    # is replaced by the previous row unless it is a denial; the denial floor
    # and the vault floor then run on the merged ledger, so a new denial always
    # lowers the score (ruling B-1's purpose, kept). Replaces the whole-slice
    # `clamp_to_previous` (retired with `published_score_slice`). Idempotent
    # per (job, profile-fingerprint) — if the profile didn't change this turn,
    # analyze_gaps cheaply reuses the existing row instead of re-running the LLM.
    # Best-effort: the interview is already committed complete above; a failure
    # here must not break the completion response — the next /gaps/refresh or
    # gap-click recomputes it.
    answer_scope = _answer_scope(state)
    if job_analysis_id is not None:
        try:
            await analyze_gaps(
                job_analysis_id, db, provider,
                answer_scope=answer_scope, user_id=record_user_id,
            )
        except Exception as _exc:
            logger.warning(
                "Post-interview gap recompute failed for session %s (job %s); "
                "match score left on the pre-interview analysis (recoverable "
                "via gaps/refresh) (%s)",
                session_id,
                job_analysis_id, type(_exc).__name__,
            )
            clog.debug(
                "Post-interview gap recompute failed for session %s (job %s); "
                "match score left on the pre-interview analysis (recoverable "
                "via gaps/refresh)",
                session_id,
                job_analysis_id,
                exc_info=True,
            )

    # ADR-089 — the coverage this turn wrote, re-read after the recompute: the
    # carried cluster (same id, clause 4) is re-split against the NEW ledger,
    # and that row is what the gaps page and `analyze_gaps` show next. Kept as
    # the turn wrote it when the recompute did not carry the cluster.
    if cluster_coverage is not None and job_analysis_id is not None:
        try:
            refreshed = _coverage_of(
                *await _latest_cluster_with_ledger(
                    job_analysis_id, cluster_coverage.cluster_id, db,
                    user_id=record_user_id,
                )
            )
            if refreshed is not None:
                cluster_coverage = refreshed
        except Exception as _exc:
            logger.warning(
                "Reading the recomputed cluster record failed for session %s; "
                "reporting the turn's own record (%s)",
                session_id, type(_exc).__name__,
            )
            clog.debug(
                "Reading the recomputed cluster record failed for session %s; "
                "reporting the turn's own record",
                session_id,
                exc_info=True,
            )

    addressed = state.get("addressed_gaps", [])
    all_gaps = state.get("critical_gaps", [])
    idx = state.get("current_gap_index", 0)
    skipped = closed_answer_undo.not_asked(state)
    addressed_set = set(addressed)
    unresolved = (
        [g for g in all_gaps[idx:] if g not in skipped and g not in addressed_set]
        if reason != "gaps_resolved"
        else []
    )

    return SessionMessageResponse(
        complete=True,
        reason=reason,
        # u29: the end screen labels this "Questions answered"; the live counter is
        # one past the answered questions once the last answer has moved it.
        questions_asked=max(0, answered_question_count(
            state.get("questions_asked", fallback_questions_asked)
        ) - int(state.get(closed_answers.SKIPPED_COUNT_KEY) or 0)),
        gaps_resolved=len(addressed),
        gaps_unresolved=unresolved,
        completeness_score=completeness,
        # A turn that reconciled just before completing (the ceiling-hit path,
        # e.g. a targeted micro-session) may carry an ambiguity the reconciler
        # refused to guess — surface it on completion rather than dropping it,
        # since the confirmation-surfacing branch is skipped by an early return.
        pending_confirmations=pending_confirmations or None,
        pending_conflicts=conflict_summaries or None,
        changes_applied=changes_applied,
        # NF-1 — the basis of the turn's own write (None when it wrote nothing).
        profile_updated_at=profile_updated_at,
        denial_recorded=denial_recorded,
        cluster_coverage=cluster_coverage,
        # #763 — the terminal turn's no-write receipt rides the completion too
        # (the ceiling-hit and gaps-resolved completions are reconciled turns).
        no_write_receipt=no_write_receipt,
    )


def _answer_scope(state: InterviewState) -> AnswerScope:
    """ADR-089 clause 5 — what this session may treat as touched.

    ``cluster_ids`` — the clusters the session WORKED (an answered turn is on
    the record: ``cluster_turns``), in order. Only those are touched (ruling
    M-2): an answer's mere mention of another requirement is not.
    """
    worked: list[str] = []
    for turn in state.get("cluster_turns") or []:
        cid = (turn or {}).get("cluster_id") if isinstance(turn, dict) else None
        if cid and cid not in worked:
            worked.append(str(cid))
    return AnswerScope(cluster_ids=tuple(worked))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _auto_detect_mode(profile_record: MasterProfile | None) -> str:
    if profile_record is None:
        return "guided"
    profile_data = MasterProfileData.model_validate(profile_record.profile_json)
    score = profile_data.calculate_completeness()
    return "targeted" if score >= MODE_B_COMPLETENESS_THRESHOLD else "guided"


def _estimated_questions(mode: str, hard_ceiling: int | None = None) -> int:
    """The soft "about this many questions" midpoint shown before a session has
    a real budget to report.

    ADR-080 (#646): the upper end of the range is this SESSION's derived budget
    when the caller has one, not the operator cap. Since ADR-080 the cap
    defaults to 30 and no longer describes any particular interview, so
    midpointing against it would tell a 3-cluster candidate to expect ~16
    questions for an interview that will ask at most 6. Callers with a budget
    in hand pass it; `_resumed_response` and any caller without one fall back to
    the cap, which is the pre-ADR-080 behaviour and only ever a fallback (the
    frontend prefers `hard_ceiling` over this value — issue #245).
    """
    if mode == "guided":
        upper = hard_ceiling if hard_ceiling else settings.interview_max_questions_guided
        return (INTERVIEW_TARGET_MIN_GUIDED + upper) // 2
    upper = hard_ceiling if hard_ceiling else settings.interview_max_questions_targeted
    return (INTERVIEW_TARGET_MIN_TARGETED + upper) // 2


def _build_state(
    *,
    mode: str,
    job_id: uuid.UUID | None,
    gap_analysis_id: uuid.UUID | None,
    profile_id: uuid.UUID,
    critical_gaps: list[str],
    gap_categories: dict,
    gap_clusters_by_id: dict,
    current_question: str,
    hard_ceiling: int,
    micro_session: bool = False,
) -> InterviewState:
    return {
        "mode": mode,
        "job_id": str(job_id) if job_id else None,
        "gap_analysis_id": str(gap_analysis_id) if gap_analysis_id else None,
        "profile_id": str(profile_id),
        "critical_gaps": critical_gaps,
        "gap_categories": gap_categories,
        "gap_clusters_by_id": gap_clusters_by_id,
        "addressed_gaps": [],
        "current_gap_index": 0,
        "current_question": current_question,
        "current_choices": None,
        "messages": [],
        "questions_asked": 0,
        "hard_ceiling": hard_ceiling,
        "questions_per_gap": {},
        "skipped_gaps": [],
        "full_gaps": [],
        "na_gaps": [],
        # #627 — the authoritative "is this a Gap-Click micro-session" marker
        # every NEW session now stamps explicitly (defaults False for every
        # MODE A/B full session; _create_micro_session passes True). See
        # is_micro_session() — hard_ceiling alone is operator-overridable,
        # and mode alone can't distinguish a micro-session from a full MODE A
        # targeted interview (both persist mode="targeted").
        "micro_session": micro_session,
    }


def _make_session_record(
    *,
    job_id: uuid.UUID,
    gap_analysis_id: uuid.UUID | None,
    profile_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    mode: str,
    status: str,
    state: InterviewState,
    hard_ceiling: int,
    questions_asked: int = 0,
) -> InterviewSession:
    now = datetime.now(timezone.utc)
    return InterviewSession(
        job_analysis_id=job_id,
        gap_analysis_id=gap_analysis_id,
        profile_id=profile_id,
        user_id=user_id,
        mode=mode,
        status=status,
        state=state,
        hard_ceiling=hard_ceiling,
        questions_asked=questions_asked,
        expires_at=now + timedelta(days=_SESSION_TTL_DAYS),
    )


async def _get_active_session(
    job_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> InterviewSession | None:
    user_id = resolve_user_id(user_id, site="session._get_active_session")
    # Newest-first + first(): pre-migration databases may still hold
    # duplicate active sessions; never raise MultipleResultsFound here.
    result = await db.execute(
        select(InterviewSession)
        .where(
            InterviewSession.job_analysis_id == job_id,
            InterviewSession.user_id == user_id,
            InterviewSession.status == "active",
            InterviewSession.deleted_at.is_(None),
        )
        .order_by(InterviewSession.created_at.desc())
    )
    return result.scalars().first()


async def _load_profile(profile_id: str, db: AsyncSession) -> MasterProfile:
    result = await db.execute(
        select(MasterProfile).where(MasterProfile.id == uuid.UUID(profile_id))
    )
    record = result.scalar_one_or_none()
    if record is None:
        raise LookupError(f"Profile {profile_id} not found")
    return record


async def _posting_role_title(
    db: AsyncSession, job: JobAnalysis, user_id: uuid.UUID | None = None
) -> str:
    """The owner's label for the posting (ADR-092 cl. 5f — application wins)."""
    user_id = resolve_user_id(user_id, site="session._posting_role_title")
    from applire.services.application import get_application_for_job
    from applire.services.posting_labels import effective_posting_labels

    application = await get_application_for_job(job.id, user_id, db)
    return effective_posting_labels(job, application)[0] or ""


async def _load_job_context(
    job_id: str | None, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> dict:
    user_id = resolve_user_id(user_id, site="session._load_job_context")
    if not job_id:
        return {}
    result = await db.execute(
        select(JobAnalysis).where(JobAnalysis.id == uuid.UUID(job_id))
    )
    job = result.scalar_one_or_none()
    if job is None:
        return {}
    return {
        "role_title": await _posting_role_title(db, job, user_id),
        "seniority_level": job.seniority_level or "",
    }


def _next_valid_index(
    critical_gaps: list[str],
    from_index: int,
    skipped_gaps: set[str],
) -> int:
    """Return the first index >= from_index whose gap is not in skipped_gaps.

    Returns len(critical_gaps) if all remaining gaps are skipped (signals exhaustion).
    """
    idx = from_index
    while idx < len(critical_gaps) and critical_gaps[idx] in skipped_gaps:
        idx += 1
    return idx


def _count_remaining(
    critical_gaps: list[str],
    from_index: int,
    skipped_gaps: set[str],
) -> int:
    """Count non-skipped gaps from from_index onwards (inclusive)."""
    return sum(
        1 for g in critical_gaps[from_index:]
        if g not in skipped_gaps
    )


def _current_gap_id(state: InterviewState) -> str | None:
    """The critical_gaps entry the session is currently asking about, if any.

    issue #241 item 1 — the honest anchor for the frontend split-screen cluster
    tracker. In MODE A this entry IS the gap-cluster id (gap_detector() builds
    critical_gaps straight from gap_analysis.gap_clusters[].id), so the value
    returned here can be matched 1:1 against the ids in GET /api/job/{id}/gaps.
    Returns None when the index is out of range (defensive — should not happen
    on a non-complete turn).
    """
    gaps = state.get("critical_gaps") or []
    idx = state.get("current_gap_index", 0)
    if 0 <= idx < len(gaps):
        return gaps[idx]
    return None

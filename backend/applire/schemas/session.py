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
from datetime import datetime
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, Field, StringConstraints

from applire.schemas.profile import MergeChoice


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------


class SessionCreateRequest(BaseModel):
    job_id: uuid.UUID
    # None = auto-detect based on profile completeness_score vs MODE_B_COMPLETENESS_THRESHOLD
    mode: Literal["targeted", "guided", "profile_enrich"] | None = None
    # #627 — authoritative whenever set, regardless of `mode`: scopes to a
    # 1-question micro-session for Gap-Click mode (create_session routes on
    # target_gap alone; the resulting session is always mode="targeted").
    target_gap: str | None = None
    # ADR-099 cl. 11 / "Jetzt beantworten" (Hazelnut build 5, WP-A1 for WP-C):
    # the concepts of ``GapAnalysisResponse.unasked_requirements[]`` the
    # candidate chose to answer now. Asks exactly those, in this order, as one
    # micro-session; a concept that is not an unasked requirement of this job's
    # analysis → 422 ``unknown_requirement``. Wins over ``mode``/``target_gap``.
    # SEC-1: bounded (≤ 50 concepts, each 1–200 chars) — a body cannot turn
    # the membership check into an unbounded loop or echo.
    requirement_concepts: (
        list[Annotated[str, StringConstraints(min_length=1, max_length=200)]] | None
    ) = Field(default=None, max_length=50)


class ProfileReviewRequest(BaseModel):
    """U-2 (Hazelnut build 5) — ``issue_id`` = the clicked hub item's
    ``HealthIssue.id`` (``conflict:<id>`` / ``confirmation:<id>``): that item
    is asked FIRST. Empty body = the old behaviour (resume or walk all)."""

    issue_id: str | None = Field(default=None, max_length=300)  # SEC-2


#: ADR-099 cl. 11 — the structured answers to a dispute. ``merge_confirm``
#: carries ``merged_text`` (the proposal as confirmed or edited).
ConflictOutcome = Literal["keep_current", "take_new", "keep_both", "merge_confirm", "same_two_languages"]


ClosedAnswer = Literal["does_not_apply", "skip"]


class SessionMessageRequest(BaseModel):
    # Required unless ``outcome`` is given (a button answer carries no text).
    message: str = ""
    outcome: ConflictOutcome | None = None
    merged_text: str | None = Field(default=None, max_length=2000)  # SEC-2
    # #856 RULING M-5a (ADR-095: additive, optional) — the "Dazu habe ich keine
    # Kennzahl" switch under a gap question; refused on any other turn.
    no_figure: bool = False
    # ADR-089 am. 2026-12-26 (additive, optional) — "Trifft nicht zu" /
    # "Überspringen" as an action of their own; ``message`` stays empty.
    # ``question`` = the question being answered; a mismatch is refused (409), so
    # a repeated click never answers the next question.
    closed_answer: ClosedAnswer | None = None
    question: str | None = Field(default=None, max_length=8000)


class TakeBackNoRequest(BaseModel):
    concept: str = Field(min_length=1, max_length=500)


class TakeBackNoResponse(BaseModel):
    """ADR-089 am. 2026-12-26 — one clicked "does not apply" taken back.
    ``remaining`` = the requirements of that click still recorded;
    ``asked_again`` = its question comes back later in this interview."""

    concept: str
    remaining: list[str] = Field(default_factory=list)
    asked_again: bool = False
    profile_updated_at: datetime | None = None


class MergeProposalRequest(BaseModel):
    conflict_id: str = Field(min_length=1, max_length=200)  # SEC-2
    # ADR-099 am. 2026-11-02 (M-1c): the pick on a value question.
    choice: MergeChoice | None = None


class OtherFactsRequest(BaseModel):
    """TF-6 — the person's answer to the offer of their reply's other facts.
    Carries no text: the facts come only from the server-held offer."""

    accept: bool


class OtherFactsResponse(BaseModel):
    """TF-6 — what the confirm door did. ``accepted`` false = the offer was
    dropped, nothing written. On ``accepted`` true the receipt of the interview
    door the facts went through: ``written`` = the new values as the profile
    holds them, ``denied_concepts`` = what the statement ruled out,
    ``no_write_receipt`` = the #763 "nothing was recorded" reason,
    ``open_questions`` = disputes/questions the statement raised that wait in
    the profile, ``profile_updated_at`` = the row's basis after the write
    (``None`` when it did not move)."""

    accepted: bool
    changes_applied: bool = False
    written: list[str] = Field(default_factory=list)
    denied_concepts: list[str] = Field(default_factory=list)
    no_write_receipt: Literal[
        "no_write", "no_write_already_known", "no_write_question_only"
    ] | None = None
    open_questions: int = 0
    profile_updated_at: datetime | None = None


class CurrentConflict(BaseModel):
    """ADR-099 cl. 11 — the dispute the profile review is asking about now,
    so the reader renders its outcome buttons (``outcomes``) instead of the
    two legacy ``choices``."""

    conflict_id: str
    shape: Literal["list", "scalar"]
    outcomes: list[str]
    entity_label: str | None = None
    section: str | None = None
    field: str | None = None
    existing_value_display: str | None = None
    incoming_value_display: str | None = None
    incoming_source: str | None = None
    #: ADR-110 (#889, additive) — the language each side is written in, on a name
    #: dispute; null when it could not be told.
    existing_language: Literal["de", "en"] | None = None
    incoming_language: Literal["de", "en"] | None = None


class SavedNames(BaseModel):
    """ADR-110 (#889) — one name in two languages, as stored after
    ``same_two_languages``; ``POST /api/profile/names/swap`` takes the three keys."""

    section: str
    entry_id: str
    field: str
    de: str
    en: str
    #: A wording of this answer or an earlier one that stands under neither language;
    #: ``other_kept``: the entry holds it as a further name.
    other: str | None = None
    other_kept: bool = False


class ReviewItem(BaseModel):
    """ADR-111 (#895) — profile review only: the code-built question asked now when it
    has a form of its own. ``language_level``: ``option_keys`` pair with ``choices``."""

    kind: Literal["language_level"]
    entry_label: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    option_keys: list[str] = Field(default_factory=list)


class InterpretedAnswer(BaseModel):
    """ADR-099 cl. 11 — what the last answer was read as. ``outcome`` is the
    outcome written (``keep_current`` / ``take_new`` / ``keep_both`` /
    ``merge``) or ``manual`` (the candidate's own words written as the value:
    a typed corrected value — RULING A1-1; a confirmed merge sentence is
    always ``merge`` since ADR-099 am. 2026-11-02, M-1e). ``corrected_value`` = the value
    written for a typed correction. ``follow_up`` = the ONE follow-up asked
    instead (nothing written). ``verifier`` = for a merge only."""

    outcome: Literal[
        "keep_current", "take_new", "keep_both", "merge", "manual", "same_two_languages"
    ] | None = None
    #: ADR-110 — set with ``same_two_languages`` only.
    saved_names: SavedNames | None = None
    corrected_value: str | None = None
    follow_up: str | None = None
    verifier: Literal["passed", "failed"] | None = None
    #: ADV-8 — the dispute was already gone when the answer arrived (answered
    #: in another tab, or resolved elsewhere): NOTHING was written, so
    #: ``outcome`` and ``verifier`` stay null and the UI offers no Undo. The
    #: UI reads THIS field to say "already answered".
    already_answered: bool = False
    #: TF-6 (ADR-099 cl. 11 am. 2026-12-23) — the reply's OTHER career facts
    #: (another position, a date, an exam …), each copied verbatim from the
    #: reply and checked to be written there. Non-empty only after a dispute
    #: the reply resolved; nothing is saved until the person confirms through
    #: ``POST /api/session/{id}/other-facts`` (the server holds the offer).
    other_facts: list[str] = Field(default_factory=list)


class QuestionPosition(BaseModel):
    """TF-9 (founder ruling 2026-12-23) — the work entry a
    question is about, or an answer was saved to; set by code from the vault
    (``services/interview/question_position.py``), never by the model. The web
    client renders it as a fixed line above the question ("Zu deiner Stelle:
    {role} bei {company} ({period})"); an agent shows it the same way."""

    entry_id: str | None = None
    role: str = ""
    company: str = ""
    start_date: str | None = None
    end_date: str | None = None
    is_current: bool | None = None


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class SessionCreateResponse(BaseModel):
    session_id: uuid.UUID
    # #856 RULING M-5a (ADR-095: additive) — the first question is a gap
    # question: the "no figure" switch belongs under it.
    no_figure_allowed: bool | None = None
    # ADR-089 am. 2026-12-26 (additive) — see SessionMessageResponse.
    closed_answers: list[ClosedAnswer] | None = None
    closed_answer_concepts: list[str] | None = None
    # The requirements of the last clicked "does not apply" that can still be
    # taken back, so the receipt is there again after a reload.
    closed_no_open: list[str] = Field(default_factory=list)
    # RULING F-3 — per no of ``closed_no_open`` the requirements it closed, where
    # they are more or other than its own name.
    closed_no_requirements: dict[str, list[str]] = Field(default_factory=dict)
    # #856 delivery finding 9 (ADR-095: additive) — a session resumed while it
    # waits on a confirmation carries that confirmation, so a reload shows the
    # confirmation card again instead of its options as editable answer ideas.
    pending_confirmations: list["ConfirmationPrompt"] | None = None
    mode: Literal["targeted", "guided"]
    first_question: str
    estimated_questions: int  # soft target mid-point for the resolved mode
    # issue #245 (NEW-4) — the actual configured hard_ceiling (InterviewSession.
    # hard_ceiling), read-only. `estimated_questions` is a soft midpoint
    # ((target_min + hard_ceiling) // 2, e.g. 7 for MODE A) that a real session
    # can legitimately overshoot by a wide margin (a founder-acceptance run hit
    # the real ceiling of 12 — 70% over the "~7" copy). The frontend now shows
    # an honest upper bound derived from this field instead of the midpoint.
    hard_ceiling: int = 0
    # Legacy fields kept for backwards compatibility
    question: str  # same as first_question
    gaps_total: int
    gaps_remaining: int
    choices: list[str] | None = None
    # UAT-2b/2c (ADR-064 amended 2026-11-08; ADR-095: additive, optional) —
    # ``choice_asks`` is index-aligned with ``choices``: each answer idea's
    # button label (a question to the person); null where a choice has none —
    # the client then shows its ``text``, and a click always inserts ``text``.
    # ``choice_unmentioned`` = the constituent concepts the profile has no
    # word-for-word mention of (the producer's literal check), named once in
    # the lead-in above the chips; ``[]`` = plain lead-in, null = no lead-in data.
    choice_asks: list[str | None] | None = None
    choice_unmentioned: list[str] | None = None
    # TF-9 (additive, optional) — the position the first question is about;
    # null when it is not about one position.
    position: QuestionPosition | None = None
    resumed: bool = False  # True only when resuming an in-progress session the
    # user has already answered at least one question in (drives the "welcome
    # back" banner). A freshly created/idempotently-returned session is False.
    # issue #241 (F9/F10/F16 item 1) — the interview split-screen cluster
    # tracker was inferring the "active" cluster from gaps_remaining via array
    # arithmetic, which desyncs from the real critical_gaps/gap_clusters order
    # (follow-up questions on the same gap, skipped gaps, gate/conflict entries
    # interleaved ahead of real clusters). These are the actual server-side
    # anchors: current_gap_id is the critical_gaps entry (== the gap-cluster id
    # for a real MODE A cluster) the session is currently asking about, if any;
    # addressed_gap_ids are the entries already resolved. Both are read-only —
    # they mirror InterviewState fields that already existed, nothing new is
    # computed. A value that doesn't match a real cluster id (a gate:/conflict:/
    # confirmation: pseudo-entry, or a MODE B section name) is honestly not a
    # cluster the frontend tracker knows about; it should not be force-mapped.
    current_gap_id: str | None = None
    addressed_gap_ids: list[str] = []
    # #259 run-4 finding 9 — the server-tracked question count (InterviewSession.
    # questions_asked). Defaults to 1 (a freshly created session's first
    # question), matching every create-path's actual starting value; a RESUMED
    # session reports the record's real count so the frontend counter doesn't
    # reset to "1 of up to N" on a page refresh despite real server-side
    # progress (SessionStateResponse already exposed this — this closes the
    # same gap on the create/resume response the frontend actually calls).
    questions_asked: int = 1
    # Ruling M-1b — a RESUMED micro-session waiting on a partial-coverage
    # follow-up reports what that follow-up asks about (see
    # SessionMessageResponse.follow_up_concepts). None otherwise.
    follow_up_concepts: list[str] | None = None
    # R2-8 (7) (Hazelnut build 4) — profile review only: the vault section of
    # the conflict/confirmation item this question is about (None otherwise).
    review_section: str | None = None
    review_item: ReviewItem | None = None  # ADR-111
    # ADR-099 cl. 11 — profile review only: the dispute asked now (None when the
    # current item is a confirmation or there is none).
    current_conflict: CurrentConflict | None = None
    follow_up_used: bool = False


class ConflictSummary(BaseModel):
    """A detected merge conflict surfaced during the interview (19.10).

    #604 — the three fields below were added so the live interview's
    ``ConflictCard`` can say WHICH entry a dispute belongs to, the way the
    Health hub's card has since #626. They are additive and optional: every
    pre-existing consumer (the MCP ``pending_conflicts`` payload, the PQ
    specs' mocks) keeps working unchanged, and a conflict with no resolvable
    entity — a profile-level dispute, or a stale id whose entry was edited
    away — legitimately carries ``entity_label=None`` and renders the general
    heading. See ``services/profile/entity_label.py``.
    """
    conflict_id: str  # stable identifier: "{field}:{old_value}" hash
    field: str
    old_value: str
    new_value: str
    entity_label: str | None = None
    section: str | None = None
    # The INCOMING side's provenance only — same asymmetry `HealthIssue`
    # documents: the existing side's source is not recoverable from a
    # `Conflict`.
    source: str | None = None


class ConfirmationPrompt(BaseModel):
    """An ambiguity the reconciler could not resolve on its own (US185, ADR-046).

    The engine never guesses entity identity; when it is unsure (synonym role,
    project-vs-position, DE↔EN employer) it asks. ``options`` drive the answer
    buttons; ``context`` carries the two entities being compared so the UI can
    show what is being merged."""
    question: str
    options: list[str] = []
    context: dict = {}
    # #669 / ADR-063 amended 2026-09-05 — the stable key of each option,
    # positionally paired with `options`. `options` is rendered in the reader's
    # language at the projection; these are what the answer is MATCHED on, and
    # they are what the agent door (ADR-058 parity) needs so a third-party agent
    # is not parsing localized prose to decide a vault write. Empty for a
    # confirmation the model emitted or one persisted before this change — both
    # resolve through the back-compat English matcher.
    option_keys: list[str] = []


class ClusterCoverage(BaseModel):
    """ADR-089 clause 3/7 — what THIS turn left on the per-gap record.

    Present on every turn that answered a gap cluster (a MODE A cluster whose
    record the turn wrote), ``None`` otherwise (gates, conflicts, confirmations
    being answered, MODE B sections). Every value is a FACT read off the
    persisted cluster entry (``services/gap_coverage.py``): ``coverage`` is the
    derived status, ``open_concepts`` is the cluster's ``gaps`` (its open
    members only), ``budget_remaining`` is ``gap_coverage.remaining_budget`` —
    the same helper and the same meaning as the per-cluster
    ``budget_remaining`` on the analysis response (ruling C-2), so the two
    readers can never disagree.
    """

    cluster_id: str
    coverage: Literal["open", "partly_covered", "covered", "declined"]
    open_concepts: list[str] = []
    budget_remaining: int = 0


class NoFigureRecorded(BaseModel):
    """#856 RULING M-5a — what the switch noted: the work lines (``works``), or
    nothing and why (``reason``: ``no_work_in_answer``)."""

    recorded: bool
    works: list[str] = Field(default_factory=list)
    reason: str | None = None


class ClosedAnswerRecorded(BaseModel):
    """ADR-089 am. 2026-12-26 — what this turn's closed answer did. ``concepts``
    = the requirements recorded as "does not apply"; empty for a skip, and for an
    item the profile holds (then the turn asks about it first)."""

    answer: ClosedAnswer
    concepts: list[str] = Field(default_factory=list)


class SessionMessageResponse(BaseModel):
    #: ADV-8 — the profile's ``updated_at`` right after a dispute answer
    #: wrote (a merge, or any outcome): the basis the drawer's Undo sends as
    #: ``expected_updated_at``. NF-1 / NF-12 (Sorbet): on any turn whose
    #: commit moved the row — a write, a closed answer, a denial, a parked
    #: dispute. ``None`` when the row did not move.
    profile_updated_at: datetime | None = None
    complete: bool
    question: str | None = None
    gaps_remaining: int | None = None
    choices: list[str] | None = None
    # UAT-2b/2c (ADR-064 amended 2026-11-08; ADR-095: additive, optional) —
    # ``choice_asks`` is index-aligned with ``choices``: each answer idea's
    # button label (a question to the person); null where a choice has none —
    # the client then shows its ``text``, and a click always inserts ``text``.
    # ``choice_unmentioned`` = the constituent concepts the profile has no
    # word-for-word mention of (the producer's literal check), named once in
    # the lead-in above the chips; ``[]`` = plain lead-in, null = no lead-in data.
    choice_asks: list[str | None] | None = None
    choice_unmentioned: list[str] | None = None
    # TF-9 (additive, optional) — the position the next ``question`` is about
    # (null when it is not about one position), and, on a turn that answered a
    # question about a position, the work entries this answer was saved to
    # (read from the committed changes; null when nothing was saved on one).
    position: QuestionPosition | None = None
    saved_to: list[QuestionPosition] | None = None
    # Populated when complete=True
    reason: Literal["gaps_resolved", "user_ended", "max_questions_reached"] | None = None
    # RULING 787:L7 — set on EVERY turn since Hazelnut b3 (not only on
    # completion): the gap questions asked so far; a confirmation turn does
    # not count.
    questions_asked: int | None = None
    gaps_resolved: int | None = None
    gaps_unresolved: list[str] | None = None
    completeness_score: float | None = None
    # Whether the reconciler actually wrote a change on the final turn (vs a
    # no-op decline). Set on the ceiling-hit completion (targeted micro-session)
    # so a single-turn caller (resolve_gap) can tell "applied" from "no change".
    changes_applied: bool | None = None
    # #231 — the final turn recorded a NEW/refreshed explicit denial (even
    # when `changes_applied` is False). Lets a single-turn caller
    # (resolve_gap) distinguish "candidate explicitly said no, recorded to
    # the vault" from a genuine no-op turn.
    denial_recorded: bool | None = None
    # #763 (SF-LLM.7) — the turn stated something and wrote nothing: the same
    # receipt the Health hub shows (`witness.compute_no_write`), carried to the
    # interview so the candidate reads it under their answer. The value is the
    # receipt's reason and selects one of three copies (the model's own
    # `empty_reason`, ruling M5.1.4). None = no receipt (the turn wrote, or the
    # answer only denied / asked / said nothing of substance), and on every
    # response with no reconciled turn behind it.
    no_write_receipt: Literal[
        "no_write", "no_write_already_known", "no_write_question_only"
    ] | None = None
    # Populated when ProfileUpdater detects a merge conflict (19.10)
    pending_conflicts: list[ConflictSummary] | None = None
    # Populated when the reconciler flags an ambiguity it will not guess (US185)
    pending_confirmations: list[ConfirmationPrompt] | None = None
    # issue #241 item 1 — see SessionCreateResponse for the honesty rationale.
    # current_gap_id: the critical_gaps entry this turn's question belongs to
    # (unchanged on a follow-up/re-ask, advanced on a resolved gap). None only
    # when there is no current gap (should not occur on a non-complete turn).
    current_gap_id: str | None = None
    addressed_gap_ids: list[str] | None = None
    # R2-8 (7) — see SessionCreateResponse.review_section.
    review_section: str | None = None
    review_item: ReviewItem | None = None  # ADR-111
    # ADR-099 cl. 11 — see SessionCreateResponse.current_conflict; and what the
    # answer just given was read as (profile review dispute turns only).
    current_conflict: CurrentConflict | None = None
    follow_up_used: bool = False
    interpreted: InterpretedAnswer | None = None
    # ADR-089 — the per-gap record this turn wrote (see ClusterCoverage). On a
    # follow-up turn `complete` is False and `question`/`choices` carry the
    # follow-up exactly like any other next question.
    cluster_coverage: ClusterCoverage | None = None
    # Ruling M-1b — on a partial-coverage follow-up (ADR-089 clause 2), the
    # requirements the follow-up asks about: the literal candidates minus what
    # the drafting model judged the answer covered in other words (ruling M-1).
    # The follow-up label names THESE; `cluster_coverage.open_concepts` stays
    # the strict record. None on every other turn.
    follow_up_concepts: list[str] | None = None
    # #856 RULING M-5a (ADR-095: additive, optional) — whether the next question
    # is a gap question (the switch belongs under it), and, on a turn sent with
    # ``no_figure``, what was noted.
    no_figure_allowed: bool | None = None
    no_figure_recorded: NoFigureRecorded | None = None
    # ADR-089 am. 2026-12-26 (additive, optional) — the closed answers the next
    # question offers, what "does not apply" would record for it, and what this
    # turn's closed answer did.
    closed_answers: list[ClosedAnswer] | None = None
    closed_answer_concepts: list[str] | None = None
    closed_answer_recorded: ClosedAnswerRecorded | None = None
    # RULING F-3 (additive) — a typed no that closed requirements in this turn:
    # the same receipt as after a click, each can be taken back.
    closed_no_open: list[str] = Field(default_factory=list)
    closed_no_requirements: dict[str, list[str]] = Field(default_factory=dict)


class SessionStateResponse(BaseModel):
    """Returned by GET /api/session/{id} — used for agent recovery and pause/resume."""

    session_id: uuid.UUID
    job_id: uuid.UUID | None  # None for a standalone profile-review session (US165)
    mode: Literal["targeted", "guided"]
    status: Literal["active", "complete", "expired"]
    questions_asked: int
    hard_ceiling: int
    current_question: str | None  # None if session is complete
    # TF-9 — the position ``current_question`` is about (agent recovery).
    current_position: QuestionPosition | None = None
    gaps_remaining: int
    # ADR-089 am. 2026-12-26 (additive) — see SessionCreateResponse; also when complete.
    closed_no_open: list[str] = Field(default_factory=list)
    closed_no_requirements: dict[str, list[str]] = Field(default_factory=dict)
    completeness_score: float
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None


# ---------------------------------------------------------------------------
# Internal state stored in JSONB — not exposed via API
# ---------------------------------------------------------------------------


class InterviewState(TypedDict):
    mode: str  # "targeted" | "guided" | "profile_enrich"
    job_id: str | None
    gap_analysis_id: str | None  # None for MODE B until lazy analysis
    profile_id: str
    # MODE A: ordered gap strings (C-first, then B)
    # MODE B: ordered section names to build
    critical_gaps: list[str]
    gap_categories: dict  # {gap_str: "B" | "C"} — empty dict for MODE B
    gap_clusters_by_id: dict
    addressed_gaps: list[str]
    current_gap_index: int
    current_question: str
    current_choices: list | None
    messages: list[dict]  # {"role": "assistant"|"user", "content": "..."}
    questions_asked: int
    hard_ceiling: int
    # Sprint 15 additions (optional — missing keys default to {} / [] / [])
    questions_per_gap: dict   # gap_str → questions asked so far for this gap
    skipped_gaps: list[str]   # gaps resolved transitively via cross-gap answer
    full_gaps: list[str]      # full gap list from analysis; set for micro-sessions only
    na_gaps: list[str]        # gaps dismissed as N/A by the user (Mode C)
    # US163: descriptors for any deferred Tier-1 gate prepended to critical_gaps,
    # keyed by "gate:<upload_id>" — present only when a parked gate was injected.
    gate_clusters: dict
    # US165: descriptors for the open Tier-2 conflicts a standalone profile-review
    # session walks, keyed by "conflict:<conflict_id>". Present only for that entry.
    conflict_clusters: dict
    # #627 — the authoritative "is this a Gap-Click micro-session" marker
    # (services.session.is_micro_session). Every session _build_state creates
    # now stamps this explicitly (False for MODE A/B, True for a micro-
    # session); missing only on a row persisted before this field existed, in
    # which case is_micro_session() falls back to hard_ceiling == 1.
    micro_session: bool
    # ADR-089 clause 6 — one entry per ANSWERED cluster turn:
    # {"cluster_id": str, "q": int, "a": int}, the indexes of the question and
    # its answer in `messages`. Indexes, never text: the transcript already
    # lives in `messages` (this row's retention), and a later session reads a
    # prior exchange from HERE through `outcome.session_ids`, so no answer text
    # is ever copied onto a row with a longer lifetime. Missing on a row
    # persisted before ADR-089 (it then contributes no prior exchange).
    cluster_turns: list[dict]
    # Ruling M-1b — the members the WAITING partial-coverage follow-up asks
    # about (after ruling M-1's split), so a resumed micro-session can label it
    # the way the turn that asked it did. Cleared at the start of every
    # answered turn; absent on every other kind of question.
    follow_up_concepts: list[str]
    # G-3 (ADR-064 amended 2026-11-04) — the choices this session delivered,
    # keyed by their text: {"level": str | None, "names_without_claiming":
    # [str]} — the generator's own declaration, kept so the turn that answers
    # can tell the reconciler which concepts a selected choice named WITHOUT
    # claiming (`choice_grounding.record_offered_choices`; bounded, newest
    # last). Missing on a row persisted before this field existed.
    offered_choice_terms: dict


SessionCreateResponse.model_rebuild()

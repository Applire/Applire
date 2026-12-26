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

"""Application schemas — Iteration 17"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from applire.models.application import UserStatus, WorkflowStatus


class DuplicateOfHint(BaseModel):
    """Read model for the duplicate-JD hint (E039/US220, journey Branch F).

    Rides on the analyze response when the freshly analyzed JD matches one of
    the USER'S existing applications. analyzed_at is the application's
    created_at — the shared job_analyses row's timestamp may belong to another
    user's first analysis, which must never leak into this hint.
    """

    application_id: uuid.UUID
    job_analysis_id: uuid.UUID
    company_name: str | None = None
    role_title: str | None = None
    analyzed_at: datetime
    matched_on: Literal["job", "source_url", "text"]


class StaleCVGained(BaseModel):
    """One line of the explained delta: how many enrichment changes a profile
    section gained since the CV was generated (E039/US221)."""

    section: str
    count: int


class StaleCVInfo(BaseModel):
    """Read model for the stale-CV indicator (E039/US221, journey Branch H).

    Present when the application's newest READY generated CV predates the
    newest Master-Profile enrichment record and the user hasn't dismissed the
    hint since. `gained` is the explained delta — per-section change counts
    aggregated from enrichment records newer than the CV — so the re-tailor
    nudge can say WHAT the profile gained (Branch H: "the re-tailor must
    explain what changed, or the new version erodes trust").
    latest_cv_template lets one-click re-tailor keep the version's template.
    """

    latest_cv_id: uuid.UUID
    latest_cv_created_at: datetime
    latest_cv_template: str
    profile_enriched_at: datetime
    gained: list[StaleCVGained]
    # Ruling B3-12 (founder 2026-10-23): WHY the hint fires. "new_limit" when a
    # denial (metadata.denied_concepts, action "added") was recorded after the
    # newest ready CV — it wins over "profile_grew" because it names a risk:
    # the CV may claim what the candidate has since ruled out. Additive.
    reason: Literal["profile_grew", "new_limit"] = "profile_grew"
    # E042/US236 (ADR-051 amendment §4): the pinned/newest ready CV's
    # persisted target page count, so a one-click re-tailor can forward the
    # same target. None on legacy/pre-E042 rows.
    target_pages: int | None = None


class CreateApplicationRequest(BaseModel):
    job_analysis_id: uuid.UUID
    start_workflow: bool = False
    # User overrides for denormalized fields; falls back to LLM-extracted values
    company_name: str | None = None
    role_title: str | None = None
    notes: str | None = None
    deadline: datetime | None = None
    source_url: str | None = None


FactPinEntryType = Literal[
    "work",
    "project",
    "volunteer",
    "signature_story",
    "skill",
    "certification",
    "education",
    "language",
    "publication",
]


class FactPin(BaseModel):
    """ADR-077 clause 1 — a verbatim vault quote with a vault address.

    Carries no free text of its own: `quote` must resolve (normalized
    containment, fail-closed) inside the referenced entry's content fields at
    write time. `stale` is a recomputed measurement (clause 7): the quote no
    longer resolves — the pin is excluded from generation and surfaced, never
    auto-deleted.
    """

    pin_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    entry_type: FactPinEntryType
    entry_id: str
    quote: str
    targets: list[Literal["cv", "letter"]] = Field(
        default_factory=lambda: ["cv", "letter"]
    )
    stale: bool = False


class AddFactPinRequest(BaseModel):
    """POST /api/applications/{id}/pins — additive, never a list replace."""

    entry_type: FactPinEntryType
    entry_id: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    targets: list[Literal["cv", "letter"]] = Field(
        default_factory=lambda: ["cv", "letter"], min_length=1
    )

    @field_validator("targets", mode="after")
    @classmethod
    def _dedupe_targets(cls, v: list) -> list:
        # 2026-08-25 adversarial finding: ["cv","cv"] was stored verbatim.
        return list(dict.fromkeys(v))


class PatchApplicationRequest(BaseModel):
    """Only user-managed fields. workflow_status is rejected at the service layer."""
    user_status: UserStatus | None = None
    company_name: str | None = None
    role_title: str | None = None
    notes: str | None = None
    applied_at: datetime | None = None
    deadline: datetime | None = None
    source_url: str | None = None
    # Submitted pins (E039/US219): value = pin (validated against the artifact),
    # explicit null = unpin. Same present-in-body clear semantics as the dossier fields.
    submitted_cv_id: uuid.UUID | None = None
    submitted_cover_letter_id: uuid.UUID | None = None
    # Stale-CV nudge dismissal (E039/US221): True stamps stale_cv_dismissed_at.
    # There is no un-dismiss — the hint re-arms by itself on the next enrichment.
    dismiss_stale_cv: bool | None = None
    # E054 / ADR-038 amendment 2026-08-23 clause 5: the user's document-language
    # choice. CLEARABLE — explicit null returns the application to automatic
    # detection. DE/EN only (clause 8).
    language_override: Literal["de", "en"] | None = None

    @model_validator(mode="after")
    def at_least_one_field(self) -> "PatchApplicationRequest":
        # Explicit nulls are legitimate clear requests (e.g. {"deadline": null}),
        # so "provided" means present in the body — not non-None (E039/US217).
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        return self


class ApplicationResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    job_analysis_id: uuid.UUID
    workflow_status: WorkflowStatus
    user_status: UserStatus
    company_name: str | None
    role_title: str | None
    notes: str | None
    applied_at: datetime | None
    deadline: datetime | None
    source_url: str | None
    submitted_cv_id: uuid.UUID | None = None
    submitted_cover_letter_id: uuid.UUID | None = None
    # E054: the user's document-language choice; None = automatic detection.
    language_override: str | None = None
    # E056/ADR-077: fact pins in insertion order (NULL column reads as []).
    pinned_facts: list[FactPin] = Field(default_factory=list)

    @field_validator("pinned_facts", mode="before")
    @classmethod
    def _null_column_reads_as_empty(cls, v: object) -> object:
        return v if isinstance(v, list) else []
    # Read model: the pinned CV's creation timestamp — the stable "version"
    # identity for the sent badge (an ordinal would renumber when retention
    # purges older unpinned CVs). Enriched by the service layer, not a column.
    submitted_cv_created_at: datetime | None = None
    # Read model: stale-CV indicator (E039/US221) — set by the service layer
    # when the newest ready CV predates the newest profile enrichment and the
    # user hasn't dismissed the nudge since. None = nothing to re-tailor.
    stale_cv: StaleCVInfo | None = None
    stale_cv_dismissed_at: datetime | None = None
    flow_session_id: uuid.UUID | None
    flow_current_step: str | None = None
    # E12-788:L21 (founder 2026-10-22) — read model, enriched by the service
    # from the artifacts that exist for this posting (never stored):
    # `workflow_status` above is SERVED as the higher of the flow step's status
    # and what the artifacts prove; `cover_letter_ready` says a letter is ready
    # too; `workflow_running` says Applire is working on it right now (a CV,
    # letter or gap analysis is being produced) — false means the next move is
    # the user's.
    cover_letter_ready: bool = False
    workflow_running: bool = False
    #: ADR-109: where the comparison with the posting stands, while nothing later
    #: exists. ``waiting``: files are read first, or one waits for an answer.
    #: ``no_profile``: there is no profile and no file that could become one, so
    #: nothing waits and nothing failed; a CV or the questions come first.
    comparison: Literal["waiting", "running", "ready", "failed", "no_profile"] | None = None
    #: Why it failed (``failed`` only): the code of the refusal or of the error.
    comparison_error: str | None = None
    #: ADR-035 amended 2026-12-26 (#891): the stored score of the current comparison,
    #: 0 to 1, the number the gap view shows. ``None``: there is no comparison, one
    #: waits or runs, or the posting has no requirement that counts.
    match_score: float | None = None
    #: The profile or the posting changed after that comparison (the gap view's
    #: ``inputs_changed``).
    match_inputs_changed: bool = False
    created_at: datetime
    updated_at: datetime
    expires_at: datetime

    model_config = {"from_attributes": True}


class ApplicationListResponse(BaseModel):
    items: list[ApplicationResponse]
    total: int

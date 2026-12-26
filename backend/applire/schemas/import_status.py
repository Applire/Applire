# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a person or an agent sees of an import (ADR-109 cl. 8)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ImportFileStatus(BaseModel):
    import_id: uuid.UUID
    filename: str
    #: ``question``: held before the profile was changed, waits for the person.
    state: Literal["waiting", "reading", "question", "read", "failed"]
    #: ``failed``: why. ``question``: why the last try to take it over failed.
    error_code: str | None = None
    retried: bool = False
    #: ``question`` only: why it is held, the two names, and the id
    #: ``resolve_held_merge`` takes.
    gate: str | None = None
    account_name: str | None = None
    cv_name: str | None = None
    staged_id: uuid.UUID | None = None
    created_at: datetime


class ComparisonStatus(BaseModel):
    job_id: uuid.UUID
    flow_id: uuid.UUID | None = None
    role_title: str | None = None
    company_name: str | None = None
    #: ``no_profile``: no file is left to wait for, the person has to give a CV or
    #: answer the questions first.
    state: Literal["waiting", "running", "ready", "failed", "no_profile"]
    error_code: str | None = None
    #: ``ready`` only: the numbers of the gap view.
    requirements_total: int | None = None
    requirements_covered: int | None = None
    requirements_open: int | None = None


class WaitingPosting(BaseModel):
    """A posting of a person without a profile, before comparison and questions."""

    application_id: uuid.UUID
    job_id: uuid.UUID
    #: ``None``: noted, not started.
    flow_id: uuid.UUID | None = None
    role_title: str | None = None


class ImportStatusResponse(BaseModel):
    files: list[ImportFileStatus] = Field(default_factory=list)
    read: int = 0
    total: int = 0
    #: A file waits or is read: profile changes are refused until it is done.
    active: bool = False
    #: A file failed or waits for an answer.
    needs_answer: bool = False
    comparisons: list[ComparisonStatus] = Field(default_factory=list)
    #: Open contradictions these files brought into the profile.
    conflicts: int = 0
    #: One of them is an end date (the card may name that example).
    conflicts_on_end_date: bool = False
    #: Positions without dates the read files brought in (the gap view says so).
    undated_positions: int = 0
    #: Only while there is no profile: the postings that need one, newest first.
    waiting_postings: list[WaitingPosting] = Field(default_factory=list)
    #: The step of the guided start; ``None`` = not in it.
    guided_step: Literal["files", "job", "job_without_cv", "reading"] | None = None


class HeldFileAnswerRequest(BaseModel):
    action: Literal["merge", "discard"]


class GuidedStartChoiceRequest(BaseModel):
    choice: Literal["profile_only", "without_cv", "with_cv"]

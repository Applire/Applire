# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The certificates of one CV as both doors show them (ADR-112, #894)."""
from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class CertificateInCV(BaseModel):
    #: The certificate's id in the profile; None = typed by the person, or not told apart.
    certificate_id: str | None = None
    name: str
    date: str | None = None
    #: The name the profile stores, when this CV prints another recorded wording.
    profile_name: str | None = None
    #: asked = the posting asks for it (its words were found there); fits = it supports
    #: this application; newest = filled up. None = not judged.
    reason: Literal["asked", "fits", "newest"] | None = None
    pinned: bool = False
    #: Pinned before this CV was made: taking it back also changes later versions.
    pinned_before: bool = False
    can_undo: bool = False
    #: The document language no wording is recorded for, when the name is in the other one.
    missing_wording: Literal["en"] | None = None
    #: The profile's expiry date (YYYY, YYYY-MM or YYYY-MM-DD) once it has passed.
    expired: str | None = None
    #: It is still in this CV, but was deleted from the profile since.
    deleted_from_profile: bool = False


class CertificateLeftOut(BaseModel):
    certificate_id: str
    name: str
    date: str | None = None
    #: length = cut to fit the page target; by_you = taken off this CV by the person.
    why: Literal["length", "by_you"] | None = None
    expired: str | None = None


class CVCertificatesResponse(BaseModel):
    cv_id: uuid.UUID
    document_language: str
    #: chosen = judged, some left out; all = judged, none left out; not_judged = the
    #: judgement failed, all are in; unknown = a CV without a judgement.
    state: Literal["chosen", "all", "not_judged", "unknown"]
    shown: int
    total: int
    in_cv: list[CertificateInCV] = Field(default_factory=list)
    left_out: list[CertificateLeftOut] = Field(default_factory=list)


class CertificateActionRequest(BaseModel):
    #: True = print it and pin it for this application; False = take that back.
    included: bool


class CertificateNameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)

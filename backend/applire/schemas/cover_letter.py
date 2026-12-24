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
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from applire.constants import LETTER_INPUT_MAX_CHARS
from applire.models.cover_letter import CoverLetterStatus
from applire.schemas.review_degradation import DegradedReviewStep

CLTemplate = Literal[
    "classic_german",
    "modern_swiss",
    "executive",
    "tech_developer",
    "creative_sidebar",
    "academic",
    "compact_pro",
]

CLTone = Literal["formal", "professional", "conversational"]

# US249 (E044, ADR-054): the public, versioned cover-letter content contract.
# ``letter_data`` was an untyped dict shaped by the writer prompt; the agent
# door (render_document) needs a typed contract that validates every shape the
# system produces today WITHOUT a data migration — hence all fields carry
# defaults (legacy rows contain {"name": ...}-only sections from
# _backfill_sender_name). ``extra="forbid"`` throughout: an agent typo must
# surface as a field-path validation error, never a silently dropped section.
# The letter SUBJECT is deliberately absent — it is computed at render time
# from job.role_title and is not content data. Bump the version on any
# breaking field change; the JSON Schema ships via the MCP resource
# ``schema://cover-letter`` (US251).
LETTER_SCHEMA_VERSION = "cover-letter/1"


class LetterHeader(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = ""
    address: str = ""
    phone: Optional[str] = None
    email: Optional[str] = None


class LetterRecipient(BaseModel):
    model_config = {"extra": "forbid"}

    name: Optional[str] = None
    title: Optional[str] = None
    company: Optional[str] = None
    address: Optional[str] = None
    # System chrome on the pipeline path (_inject_letter_date). Agent door:
    # caller-supplied value kept verbatim; injected only when None (US249).
    date: Optional[str] = None


class LetterBody(BaseModel):
    model_config = {"extra": "forbid"}

    paragraphs: list[str] = Field(min_length=1)


class LetterSignature(BaseModel):
    model_config = {"extra": "forbid"}

    # System chrome like recipient.date (_normalize_signature_closing).
    closing: Optional[str] = None
    name: str = ""


class LetterData(BaseModel):
    model_config = {"extra": "forbid"}

    header: LetterHeader = Field(default_factory=LetterHeader)
    recipient: LetterRecipient = Field(default_factory=LetterRecipient)
    body: LetterBody
    signature: LetterSignature = Field(default_factory=LetterSignature)


class CoverLetterGenerateRequest(BaseModel):
    job_id: uuid.UUID
    # MD3-4: free-text caps from ONE constant (constants.LETTER_INPUT_MAX_CHARS);
    # over-cap → 422 whose ``loc`` names the field (REST) / invalid_input (MCP).
    recipient_name: Optional[str] = Field(None, max_length=LETTER_INPUT_MAX_CHARS["recipient_name"])
    recipient_company: Optional[str] = Field(None, max_length=LETTER_INPUT_MAX_CHARS["recipient_company"])
    salary: Optional[str] = Field(None, max_length=LETTER_INPUT_MAX_CHARS["salary"])
    availability: Optional[str] = Field(None, max_length=LETTER_INPUT_MAX_CHARS["availability"])
    motivation: Optional[str] = Field(None, max_length=LETTER_INPUT_MAX_CHARS["motivation"])
    tone: CLTone = "formal"
    # B3-11 + MD3-5: the notice period typed for THIS letter is also written to
    # profile.availability (source ``letter_form``) when it differs from the
    # stored one. REST default true (the form sends it explicitly from its
    # "Auch im Profil speichern" checkbox); the MCP tool defaults to false — an
    # agent never starts writing the profile silently (ADR-095 additive).
    save_availability_to_profile: bool = True


class CoverLetterGenerateResponse(BaseModel):
    cover_letter_id: uuid.UUID
    status: CoverLetterStatus
    html_url: str
    pdf_url: str
    expires_at: datetime
    #: ADR-063 am. 2026-12-23 (additive): ``import_in_progress`` when the notice
    #: period should also have gone to the profile and an import was running. The
    #: letter is written; the profile keeps its value.
    availability_not_saved: Optional[str] = None


class CoverLetterStatusResponse(BaseModel):
    cover_letter_id: uuid.UUID
    status: CoverLetterStatus
    #: RULING H-5 (additive): the letter's posting and template — the letter page
    #: opens a letter named in its URL (My Documents) only when it belongs to the
    #: flow's posting, and renders it in its own template.
    job_id: Optional[uuid.UUID] = None
    template: Optional[str] = None
    html_url: Optional[str] = None
    pdf_url: Optional[str] = None
    error_message: Optional[str] = None
    #: 788:134 (Hazelnut build 7, WP-O, MD7-5; additive): the stable failure code
    #: when ``status == failed`` — ``llm_timeout`` / ``provider_unavailable`` /
    #: ``llm_truncated`` (the provider's side: send the same request again) or
    #: ``generation_failed``. The CV status door's twin (ADR-047 §4). ``None``
    #: on every other status. The UI localises from it; ``error_message`` is its
    #: English sentence, never the provider's raw text.
    error_code: Optional[str] = None
    expires_at: datetime
    letter_data: Optional[dict] = None  # populated only when status == ready
    # 787 L-1 (Hazelnut build 3): the user's own generation inputs as stored
    # (recipient, salary, availability, motivation, tone) — the preview says when
    # the letter names no notice period / no reason of change, and the regenerate
    # form starts from them. None when the row stores none (agent-authored letters).
    pre_gen_inputs: Optional[dict] = None
    # NOTE C-4 (ADR-090 run): the saved section overrides ({"body": "..."}) —
    # `letter_data` stays RAW, so the editor needs these to start from the
    # effective body (else "Let me edit it" after a take-out writes the removed
    # wording back). Populated only when status == ready; `{}` = none saved.
    section_overrides: Optional[dict] = None
    # E044/US252 (ADR-054): 'pipeline' | 'agent' — drives the origin badge.
    origin: str = "pipeline"
    # ADR-060 Pass B (#322): the outcome critic's cross-document coherence
    # advisory, riding the SAME status poll both doors already use — no new
    # MCP tool needed (ADR-056 §4 tool-surface budget), and it means a BYOI
    # agent sees the advisory the moment it polls for readiness, same as a
    # human. Null until computed; see OutcomeCriticReport.reason for why.
    critic_report: Optional[dict] = None
    # ADR-081 cl. 9 amended 2026-10-22 (#786): the review steps of the writing loop
    # that did not run. None = not recorded (pre-0084 row, agent render); [] = every
    # review step answered. Same value on REST and the MCP status tool (ADR-066).
    review_degradation: Optional[list[DegradedReviewStep]] = None
    # E054/US289 (ADR-038 amendment clause 3b): the language pinned at
    # generation time — badge source (FMEA JF-F-G2.2). Stored value as-is;
    # legacy NULL rows stay None.
    document_language: Optional[str] = None
    # ADR-107 (DL-1): the undecided open points of a ready letter, else None — see
    # schemas.cv.CVStatusResponse.open_points.
    open_points: Optional[int] = None
    # F-4b (founder ruling, 2026-09-11): the stored per-document override
    # (None = use the kind default) and the resolved effective state — see
    # schemas.cv.CVStatusResponse's twin fields for the fuller rationale.
    signature_override: Optional[bool] = None
    signature_effective: bool = False
    # F-4b (deviation from the brief's exact two-field list, flagged): whether
    # ANY signature image is on file at all — see
    # schemas.cv.CVStatusResponse.signature_available's twin comment / the
    # F-4b report for the full reasoning.
    signature_available: bool = False
    # #820 cue (ADR-075 amended 2026-11-07; founder ruling F-2; ADR-095 additive): the
    # profile's CONTENT changed after this letter was generated (any source:
    # interview, import, manual edit, agent door) — the letter view offers to
    # recreate it. Same value on REST and the MCP status tool.
    profile_updated_since: bool = False
    # 789:249 (WP-L, build 7): True when no motivation was typed and the writer
    # derived one (RULING G-2); None for a row that recorded nothing (legacy, agent).
    motivation_derived: Optional[bool] = None

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def _classified_failure(self) -> "CoverLetterStatusResponse":
        """A failed letter answers with its code and that code's sentence (788:134).

        The catch site stores the classified sentence
        (``services.generation_errors.letter_failure_message``); a row from before
        this build holds the provider's raw text and reads as ``generation_failed``
        — on REST and on the MCP status tool alike, since both build this model.
        """
        from applire.services.generation_errors import letter_error_code, letter_error_sentence

        if self.status == CoverLetterStatus.failed:
            code = letter_error_code(self.error_message)
            self.error_code = code
            self.error_message = letter_error_sentence(code)
        else:
            self.error_code = None
        return self


class CoverLetterSignatureOverrideRequest(BaseModel):
    """PATCH /api/cover-letter/{cl_id}/signature body (F-4b). ``null`` clears
    the override back to the kind default — the third state, not "false"."""
    signature_override: Optional[bool] = None


class CoverLetterSignatureOverrideResponse(BaseModel):
    """The stored value plus the resolved effective state — letter-side twin
    of ``schemas.cv.CVSignatureOverrideResponse``."""
    cover_letter_id: uuid.UUID
    signature_override: Optional[bool] = None
    signature_effective: bool = False


class SectionOverridePatch(BaseModel):
    # #641 (section allowlist): narrowed from the original
    # Literal["header", "recipient", "body", "signature"] — only "body" is
    # actually restructured into something a template renders (see
    # services.cover_letter.SUPPORTED_SECTION_OVERRIDES and
    # _apply_section_overrides). The other three were accepted here and then
    # silently dropped at render time. FastAPI's own validation now answers
    # 422 for them at the door.
    section: Literal["body"]
    content: str


class SectionOverridePatchResponse(BaseModel):
    cover_letter_id: uuid.UUID
    section: str
    status: str = "saved"


class CoverLetterSummaryResponse(BaseModel):
    cover_letter_id: uuid.UUID
    status: CoverLetterStatus
    template: str
    html_url: Optional[str] = None
    pdf_url: Optional[str] = None
    expires_at: datetime

    model_config = {"from_attributes": True}

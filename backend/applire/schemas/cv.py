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
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_serializer, model_validator

from applire.constants import MAX_TARGET_PAGES
from applire.models.cv import CVGenerationStatus
from applire.schemas.profile import FieldChange
from applire.schemas.review_degradation import DegradedReviewStep

# E044 (ADR-054): version tag of the public tailored-CV content contract served
# via the MCP resource schema://cv. Bump on any breaking field change.
CV_SCHEMA_VERSION = "cv/1"

CVTemplate = Literal[
    "classic_german",
    "modern_swiss",
    "executive",
    "tech_developer",
    "creative_sidebar",
    "academic",
    "compact_pro",
]


class CVGenerateRequest(BaseModel):
    job_id: uuid.UUID
    template: CVTemplate = "classic_german"
    # E042/US236 (ADR-051 §1): optional per-generation page-count override.
    # None = fall back to the user's UserSettings.target_cv_pages, then the
    # region standard (resolve_target_pages()). #379: upper-bounded — an
    # unbounded override fed straight into the per-role bullet-budget math
    # and produced inert "max 1002 bullet(s)" ceilings.
    target_pages: int | None = Field(default=None, ge=1, le=MAX_TARGET_PAGES)


class CVProfileDiffResponse(BaseModel):
    """US147 / ADR-040 — deterministic divergences of a generated CV from the Master
    Profile, for the pre-download review surface. `grounded` is True when nothing diverges."""
    items: list[FieldChange] = []
    grounded: bool = True


class CVGenerateResponse(BaseModel):
    """Returned immediately by POST /api/cv/generate (async path)."""
    cv_id: uuid.UUID
    status: CVGenerationStatus
    html_url: str  # stable URL — usable once status='ready'
    pdf_url: str
    expires_at: datetime


class CVStatusResponse(BaseModel):
    """Returned by GET /api/cv/{cv_id}/status."""
    cv_id: uuid.UUID
    status: CVGenerationStatus
    html_url: Optional[str] = None
    pdf_url: Optional[str] = None
    # Stable machine code for a failed generation (ADR-047 §4 / PQ F6). The frontend maps
    # it to a localized human message + retry; the raw LLM exception text is never sent.
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    expires_at: datetime
    template: Optional[str] = None      # E041/US232: version identity in the dossier documents zone
    created_at: Optional[datetime] = None
    # E042/US236 (ADR-051 §1, whole-branch review Finding 2): the target page
    # count this CV was rendered at (None = region standard / no override).
    # Lets the header re-tailor button forward the newest READY CV's target
    # even on non-stale applications, where stale_cv is absent.
    target_pages: Optional[int] = None
    # E044/US252 (ADR-054): 'pipeline' | 'agent' — agent-rendered documents are
    # never presented as Applire-authored (origin badge in the UI).
    origin: str = "pipeline"
    # ADR-060 third amendment (E049 49.6): the outcome critic's Pass A verdict
    # rides the status response as data — same door-parity shape as the letter
    # status carrying its critic_report (ADR-060 clause 6). None = not yet
    # computed or pre-two-mount row.
    critic_report: Optional[dict] = None
    # ADR-081 cl. 9 amended 2026-10-22 (#786): the review steps of the writing loop
    # that did not run. None = not recorded (pre-0084 row, agent render); [] = every
    # review step answered. Same value on REST and the MCP status tool (ADR-066).
    review_degradation: Optional[list[DegradedReviewStep]] = None
    # E054/US289 (ADR-038 amendment clause 3b): the language PINNED at
    # generation time — the UI badges each document with it (FMEA JF-F-G2.2).
    # Surfaced as stored; a legacy NULL row stays None rather than gaining a
    # freshly-resolved claim the generation run never stamped.
    document_language: Optional[str] = None
    # ADR-107 (DL-1): the undecided open points of a ready CV (the card's count), else
    # None — information beside the links, never a refusal. The MCP status tool
    # replaces it with its ``open_points`` envelope (the points' texts).
    open_points: Optional[int] = None
    # F-4b (founder ruling, 2026-09-11): the stored per-document override
    # (None = use the kind default) and the resolved effective state, so the
    # frontend's three-state control can render without a second round trip
    # or re-deriving the precedence itself.
    signature_override: Optional[bool] = None
    signature_effective: bool = False
    # F-4b (deviation from the brief's exact two-field list, flagged): whether
    # ANY signature image is on file at all, independent of the toggle/override
    # — see services.signature.resolve_signature_available's own docstring for
    # why signature_effective alone cannot tell "nothing uploaded" apart from
    # "uploaded but toggled off", which the control needs to decide whether to
    # render itself or a disabled hint.
    signature_available: bool = False
    # #786 L-3 (founder ruling 2026-10-22): the x+1 decision — the CV is longer
    # than its target, the page ladder names what would have to go, and the
    # person keeps the extra page or cuts. None = the CV fits its target.
    page_overflow: Optional["CVPageOverflow"] = None

    model_config = {"from_attributes": True}


class CVPageOverflowCut(BaseModel):
    """One kind of cut the ladder proposes, with the items it removes (named, so
    "Kürzen" says exactly what went)."""
    kind: Literal[
        "duplicate_project", "off_job_skills", "repeated_industry",
        "oldest_certification", "education_bullets", "oldest_education", "old_role_bullets",
    ]
    items: list[str] = Field(default_factory=list)


class ShortenableRole(BaseModel):
    """R-1: one role the person may shorten to title, company and dates. ``index`` is
    the position in the CV's ``work_history``; ``dates`` as the CV renders them;
    ``bullets`` how many would be removed (nested project bullets included, pinned
    ones excluded). The frontend composes the label from title and company."""
    index: int
    title: str
    company: str
    dates: str
    bullets: int


class CVPageOverflow(BaseModel):
    """The x+1 decision on one CV (#786 L-3). ``choice`` null = not yet asked
    back; ``cut_available`` = "Kürzen" can be applied to the CV as it stands (no
    content change or section edit since the proposal); ``uncut_available`` = the
    cut can be undone, also after a later edit (MD3-3: the cut items go back into
    the current CV). ``actual`` = the page count as the CV stands now (refreshed by
    every switch); ``full_pages`` = the count with nothing cut (A-3b, additive)."""
    target: int
    actual: int
    full_pages: Optional[int] = None
    proposed: list[CVPageOverflowCut] = Field(default_factory=list)
    choice: Optional[Literal["keep", "cut"]] = None
    cut_available: bool = False
    uncut_available: bool = False
    # ADR-099 cl. 7 (UAT-2 fix round, additive): False = the ladder cannot reach
    # ``target`` and "kürzen" proposes the closest reachable length ``cut_pages``;
    # ``cut_pages`` None = nothing can be cut (only "behalten" decides). None on
    # proposals stored before the fields.
    reaches_target: Optional[bool] = None
    cut_pages: Optional[int] = None
    # D-23 (Hazelnut build 5, additive): what the automatic target + 1 page
    # ladder already removed before the card was shown — the card names it
    # (ADR-099: an automatic cut is never silent). [] when nothing was cut.
    auto_cuts: list[CVPageOverflowCut] = Field(default_factory=list)
    # R-1 (review-cards UAT-3, additive): the non-current roles the person may
    # shorten to title/company/dates when the ladder cannot reach the target.
    # [] otherwise (target reachable, a cut applied, or section edits on the CV).
    shortenable_roles: list[ShortenableRole] = Field(default_factory=list)


MAX_SHORTEN_ROLES = 30


def _check_roles(roles: list[int]) -> list[int]:
    if not roles:
        raise ValueError("roles must not be empty")
    if len(roles) > MAX_SHORTEN_ROLES:
        raise ValueError(f"at most {MAX_SHORTEN_ROLES} roles")
    if len(set(roles)) != len(roles):
        raise ValueError("roles must not repeat")
    return roles


class CVPageOverflowChoiceRequest(BaseModel):
    """POST /api/cv/{cv_id}/page-overflow body. ``roles`` (R-1) is only valid with
    ``choice="cut"``: the person's own pick of roles to shorten, instead of the
    stored proposal."""
    choice: Literal["keep", "cut"]
    roles: Optional[list[int]] = None

    @model_validator(mode="after")
    def _roles_only_with_cut(self):
        if self.roles is not None:
            if self.choice != "cut":
                raise ValueError("roles is only valid with choice=cut")
            _check_roles(self.roles)
        return self


class CVPageOverflowPreviewRequest(BaseModel):
    """POST /api/cv/{cv_id}/page-overflow/preview body."""
    roles: list[int]

    @field_validator("roles")
    @classmethod
    def _valid_roles(cls, v: list[int]) -> list[int]:
        return _check_roles(v)


class CVPageOverflowPreview(BaseModel):
    """The page count the CV would have with those roles shortened."""
    pages: int


CVStatusResponse.model_rebuild()


class CVSignatureOverrideRequest(BaseModel):
    """PATCH /api/cv/{cv_id}/signature body (F-4b). ``null`` clears the
    override back to the kind default — the third state, not "false"."""
    signature_override: Optional[bool] = None


class CVSignatureOverrideResponse(BaseModel):
    """The stored value plus the resolved effective state, so the frontend
    can repaint its three-state control from this response alone."""
    cv_id: uuid.UUID
    signature_override: Optional[bool] = None
    signature_effective: bool = False


def _coerce_none_str(cls, v):
    """Coerce None to empty string for CV tailoring string fields."""
    return v if v is not None else ""


def _drop_blank_bullets(cls, v):
    """A bullet without text prints as a gap in the document (delivery run 2026-12-26:
    the writer model returned one). Nothing the person said is lost with it."""
    return [b for b in v if not (b is None or (isinstance(b, str) and not b.strip()))] if isinstance(v, list) else v


class TailoredProjectEntry(BaseModel):
    """A tailored project (US187). Rendered under its parent position in the CV
    when nested on a TailoredWorkEntry, or in a standalone section when it has no
    associated work/volunteer parent. Name + bullets at minimum — the heading and
    description carry the project; bullets carry tailored responsibilities/achievements."""
    name: str = ""
    bullets: list[str] = []

    _coerce_fields = field_validator("name", mode="before")(_coerce_none_str)
    _no_blank_bullets = field_validator("bullets", mode="before")(_drop_blank_bullets)


class TailoredWorkEntry(BaseModel):
    # Stable key carried from the source WorkEntry.id so the deterministic
    # project-nesting step (services/cv._nest_projects, US187) can match a tailored
    # entry back to its source. Empty for legacy records / mock fixtures — nesting
    # then matches on company+role instead.
    id: str = ""
    company: str = ""
    role: str = ""
    start_date: str = ""
    end_date: str | None = None
    bullets: list[str] = []
    # Projects associated with this position (US187 / ADR-044). Populated by the
    # deterministic post-tailoring nesting step, never by the LLM directly.
    projects: list[TailoredProjectEntry] = []
    # #328 (ADR-062 clause 1 — a fact, not prose): quantified role facts carried
    # verbatim from the vault WorkEntry by services.cv._apply_role_facts, AFTER
    # the LLM tailoring step(s) — the writer's schema never mentions these
    # fields, so it can never mint or invent them. Rendered as deterministic
    # document furniture (a per-role sub-header line), never composed into a
    # sentence. None means "not stated" — 0 is a valid team_size.
    team_size: int | None = None
    budget_managed: str | None = None
    industry_context: str | None = None
    # Ruling Q-2 (Sorbet WP-Q1): the kind of leadership the team_size counts, as
    # the vault entry's OWN text names it (services.profile.role_facts.
    # leadership_kind) — "disciplinary" / "functional" / None (neither or both:
    # the line prints the neutral count). Written by _apply_role_facts only.
    leadership_kind: Literal["disciplinary", "functional"] | None = None
    # D-14 (Hazelnut build 5, ADR-062 clause 1 — a date fact): the vault's
    # is_current, carried by assemble_tailored_cv. None = unstated (legacy
    # tailored_data); False with no end_date renders the start date alone,
    # never "– Present" (templates.filters.period).
    is_current: bool | None = None

    _coerce_fields = field_validator("company", "role", "start_date", mode="before")(_coerce_none_str)
    _coerce_id = field_validator("id", mode="before")(_coerce_none_str)
    _no_blank_bullets = field_validator("bullets", mode="before")(_drop_blank_bullets)


class TailoredEducationEntry(BaseModel):
    institution: str = ""
    degree: str = ""
    field: str = ""
    start_date: str = ""
    end_date: str | None = None
    #: ADR-111 (#895) — what the writer chose to print about this degree, from the
    #: entry's own bullets, thesis and courses. Empty on every CV made before it.
    bullets: list[str] = []

    _coerce_fields = field_validator("institution", "degree", "field", "start_date", mode="before")(_coerce_none_str)
    _no_blank_bullets = field_validator("bullets", mode="before")(_drop_blank_bullets)


class TailoredLanguage(BaseModel):
    language: str = ""
    level: str = ""

    _coerce_fields = field_validator("language", "level", mode="before")(_coerce_none_str)


class TailoredCertification(BaseModel):
    """A certification carried verbatim from the Master Profile (PQ F7 / ADR-040).

    Certifications are FACTUAL data, like contact info — copied deterministically
    into ``tailored_data.certifications`` by ``services.cv._apply_certifications``
    AFTER the LLM step(s), never routed through an LLM JSON schema. Dates are kept
    as strings (rendered, not computed on) so the profile's ISO date is passed
    through unmodified rather than re-parsed.
    """
    name: str = ""
    issuing_organization: str = ""
    date_obtained: str = ""
    expiry_date: str = ""
    #: ADR-112 (#894): the certificate's id in the profile, and its name there when the
    #: CV prints another recorded wording. Never printed; omitted while unset, so a CV
    #: made before them dumps as it did.
    id: str | None = None
    profile_name: str | None = None

    @model_serializer(mode="wrap")
    def _omit_unset_source(self, handler: Any) -> Any:
        data = handler(self)
        if isinstance(data, dict):
            for key in ("id", "profile_name"):
                if not data.get(key):
                    data.pop(key, None)
        return data

    _coerce_fields = field_validator(
        "name", "issuing_organization", "date_obtained", "expiry_date", mode="before"
    )(_coerce_none_str)


class TailoredContact(BaseModel):
    name: str = ""
    email: str | None = None
    phone: str | None = None
    location: str = ""
    linkedin: str | None = None
    photo_url: str | None = None  # ADR-021; file path resolved to base64 URI at render time

    _coerce_fields = field_validator("name", "location", mode="before")(_coerce_none_str)


class TailoredCVData(BaseModel):
    contact: TailoredContact
    summary: str = ""
    work_history: list[TailoredWorkEntry] = []
    skills: list[str] = []
    education: list[TailoredEducationEntry] = []
    languages: list[TailoredLanguage] = []
    # Standalone projects — those with no associated work/volunteer parent (US187).
    # Projects parented to a position are nested on the relevant TailoredWorkEntry.
    projects: list[TailoredProjectEntry] = []
    # Copied verbatim from the Master Profile by services.cv._apply_certifications,
    # never LLM-generated (PQ F7 / ADR-040 truthfulness).
    certifications: list[TailoredCertification] = []
    show_photo: bool = True  # country-aware photo rendering hook (ADR-021); True for all DACH jobs

    # The LLM occasionally returns an explicit null summary; degrade to an
    # empty section instead of failing the whole CV generation.
    _coerce_fields = field_validator("summary", mode="before")(_coerce_none_str)


class GeneratedCVResponse(BaseModel):
    id: uuid.UUID
    job_analysis_id: uuid.UUID
    profile_id: uuid.UUID
    created_at: datetime
    expires_at: datetime

    model_config = {"from_attributes": True}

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
from datetime import datetime, timedelta, timezone
from enum import Enum

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

_JSON = JSONB().with_variant(JSON(), "sqlite")

from applire.db.session import Base
from applire.constants import GENERATED_DOCUMENTS_TTL_DAYS as _TTL_DAYS


class CVGenerationStatus(str, Enum):
    """Lifecycle of an async CV generation job."""
    pending = "pending"       # Record created, background task not yet started
    generating = "generating" # Background task picked it up
    ready = "ready"           # PDF rendered, html/pdf endpoints are live
    failed = "failed"         # Rendering error; see error_message
    expired = "expired"       # Past expires_at; Retention Worker will clean up


def _expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=_TTL_DAYS)


class GeneratedCV(Base):
    __tablename__ = "generated_cvs"
    __owned__ = True  # ADR-092 cl. 3 — the statement guard's owned set

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_analysis_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("job_analyses.id"), nullable=False, index=True
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("master_profiles.id"), nullable=False
    )
    # The owner (ADR-092 cl. 1, migration 0075): a copy of the profile's owner,
    # checked against it at insert (ownership.py's chain listener, SF-OWN.9).
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", name="fk_generated_cvs_user_id_users"), nullable=False, index=True
    )
    tailored_data: Mapped[dict] = mapped_column(_JSON, nullable=False)
    template: Mapped[str] = mapped_column(default="classic_german", nullable=False)
    # Async generation lifecycle (default 'ready' for pre-iter17 rows)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=CVGenerationStatus.ready.value
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ADR-047 §4 / PQ F6: stable machine code for a failed generation (e.g. 'llm_truncated').
    # error_message keeps the raw exception text for ops; this code is what the API surfaces
    # and the frontend localizes — the raw text is never shown to the user.
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    content_snapshot: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    section_overrides: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # E054 / ADR-038 amendment 2026-08-23 clause 3b: the language this document
    # was generated in, pinned at generation. Read/render/edit paths use THIS,
    # never a fresh resolve — the override is mutable and a per-read resolve
    # would repaint chrome around unchanged prose. NULL (pre-migration rows)
    # falls back to resolve_document_language at read time.
    document_language: Mapped[str | None] = mapped_column(String(5), nullable=True)
    # ADR-039: persisted ATS audit report; NULL = not audited (engine error or pre-Chocolate row)
    ats_report: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # ADR-079 clause 8 (E057/US296, #637): persisted ATS audit report for the
    # .docx EXPORT — a separate column from ats_report (never overwrites it),
    # because the PDF and the .docx are two artefacts, not one rendered twice
    # (ADR-079 clause 2), and their audits can legitimately diverge. The
    # .docx BYTES themselves are never persisted (ADR-079 clause 8: rendered
    # on demand exactly like the PDF); only the report needs storage. NULL =
    # not yet audited (engine error, or a pre-E057 row). Written in the same
    # commit as ats_report/truthfulness_report/critic_report
    # (_update_ats_report, services/cv.py) — never gates delivery.
    docx_ats_report: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # ADR-052 (E043/US246): persisted truthfulness self-audit; NULL = not audited
    # (oracle error or pre-Tiramisu row). Written in the same commit as the
    # artifact/report so re-generation replaces it atomically. Never gates delivery.
    truthfulness_report: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # ADR-060 (third amendment, 2026-07-31): the outcome critic's Pass A
    # verdict — the ASSEMBLED CV judged alone for single-document coherence
    # before presentation. NULL = not yet computed (pre-two-mount row, or the
    # pass did not run; OutcomeCriticReport.reason says why). Written in the
    # same commit as ats_report/truthfulness_report. Never gates delivery.
    critic_report: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # ADR-090 clause 6 (migration 0069): the user's review decisions on THIS
    # document — {"walked_at": ts|null, "decisions": [{finding_key, label, action,
    # at, undo}]}. A decision only LABELS a finding the live report no longer
    # lists; every count derives from the report (services/review_state.py).
    # NULL = no decision yet. A regeneration is a new row and starts empty.
    review_state: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # ADR-081 cl. 9 amended 2026-10-22 (migration 0084, #786): the review steps of
    # the writing loop that did not run — [{check, stage, reason, attempt, count}]
    # (services/review_degradation.py). NULL = not recorded (pre-0084 row, agent
    # render); [] = recorded, every review step answered. Written in the ready-commit.
    review_degradation: Mapped[list | None] = mapped_column(_JSON, nullable=True)
    # Sorbet MD-G9 (migration 0094): what the persisted reports describe and whether
    # the last audit ran (services/audit_state.py). NULL = not recorded.
    audit_state: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    color_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cv_color_profiles.id"), nullable=True
    )
    # E042/US236 (ADR-051 §1): target page count resolved via resolve_target_pages()
    # at CV-row creation time and persisted here. NULL = legacy/pre-E042 row —
    # consumers resolve NULL through resolve_target_pages(None, current_setting)
    # at use time (Task 1.3).
    target_pages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # #786 L-3 (founder ruling 2026-10-22, migration 0085): the x+1 decision. Set at
    # generation when the delivered CV is longer than ``target_pages`` and the page
    # ladder can still reach the target: the cuts that would do it, the data after
    # them, and the person's choice ("keep" | "cut" | null). Remembered per CV; a
    # regeneration is a new row and asks again only if needed. NULL = no overflow.
    page_overflow: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # ADR-112 (#894, migration 0100): which certificates were chosen for the posting and
    # why, and what the person added on this CV (services/certificate_choice.py). NULL =
    # a CV made before it, or by an agent: every certificate it holds is printed.
    certificate_choice: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # E044/US250 (ADR-054): 'pipeline' = built-in LLM writer, 'agent' = content
    # authored by the caller via render_document — never presented as Applire-authored.
    origin: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pipeline", server_default="pipeline"
    )
    # F-4b (founder ruling, 2026-09-11), migration 0066: per-document signature
    # override, ahead of the kind-level default on user_settings
    # (signature_in_cv). NULL = use the kind default; true/false = with/without,
    # regardless of the kind default. Read at both render seams of THIS kind
    # (get_cv_html, _prepare_cv_docx_render) via
    # services.signature._signature_path_if_enabled's override parameter.
    signature_override: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_expires_at,
        nullable=False,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

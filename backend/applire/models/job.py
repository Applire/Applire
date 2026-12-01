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
from datetime import datetime, timezone

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, JSON, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

_JSON = JSONB().with_variant(JSON(), "sqlite")
# VECTOR(1024) on PostgreSQL; TEXT (always NULL) on SQLite — see migration 0016.
_VECTOR_1024 = Vector(1024).with_variant(sa.Text(), "sqlite")

from applire.db.session import Base


class JobAnalysis(Base):
    __tablename__ = "job_analyses"
    # The shared, immutable posting cache (S-17, ADR-092 cl. 5): NOT owned.
    __table_args__ = (
        sa.CheckConstraint(
            "raw_text_origin IN ('scraped','supplied')",
            name="ck_job_analyses_raw_text_origin",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    raw_text_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    # Where ``raw_text`` came from (ADR-092 cl. 5d, MD-10; migration 0074):
    # ``scraped`` — fetched from ``source_url``, safe to share by URL;
    # ``supplied`` — pasted/handed in by a person (may carry their notes), so it is
    # never matched by URL for another user. Default ``supplied``: the private side.
    raw_text_origin: Mapped[str] = mapped_column(
        String(16), nullable=False, default="supplied", server_default="supplied"
    )
    role_title: Mapped[str] = mapped_column(Text, nullable=False)
    required_skills: Mapped[list] = mapped_column(_JSON, nullable=False, default=list)
    nice_to_have_skills: Mapped[list] = mapped_column(_JSON, nullable=False, default=list)
    keywords: Mapped[list] = mapped_column(_JSON, nullable=False, default=list)
    # #675 line 39 / migration 0067: NULL means the posting grounds no tier —
    # the extractor's own prompt tells the model null is the correct answer
    # here, not a missing value. Nullable so "the posting stated no tier" and
    # "we lost the tier" stop being the same stored value (they used to both
    # be "").
    seniority_level: Mapped[str | None] = mapped_column(Text, nullable=True)
    company_culture_signals: Mapped[list] = mapped_column(_JSON, nullable=False, default=list)
    language_requirement: Mapped[str] = mapped_column(Text, nullable=False)
    # Founder ruling B-2 / migration 0068 (#675 line 78, founder-UAT F-6): the
    # posting's own wording of a formal EDUCATION bar ("Master's degree in
    # computer science, data science, engineering"), as ONE string, never a list
    # of skills. It used to land in `required_skills`, where every entry is a
    # concept term matched literally against the candidate's documents — a degree
    # is not a capability a bullet can evidence, so it could never move off `gap`
    # and only inflated the match denominator, the gap chips and the interview
    # agenda. NULL means "the posting states no education bar" OR "pre-migration
    # row"; the two are deliberately not distinguished, because every reader
    # treats them alike (hide the field) and nothing scores or gates on it.
    education_requirement: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Language the JD document is *written in* ('de'/'en'), detected
    # deterministically at analysis time — the routing source for document
    # outputs per ADR-038. NULL for rows that pre-date migration 0032
    # (resolved at use time via utils.language_detection.resolve_jd_language).
    jd_language: Mapped[str | None] = mapped_column(String(5), nullable=True)
    # ADR-069 — quantified scope bars the posting states (team size, budget):
    # list of {kind, value, value_max, comparator, quote, level}, model-extracted,
    # validated deterministically in services/job.py. NULL for pre-migration rows
    # and treated as [] everywhere.
    scope_requirements: Mapped[list | None] = mapped_column(_JSON, nullable=True)
    # #271 — the posting's own leadership-vs-hands-on weighting:
    # {emphasis: leadership_led|balanced|hands_on_led, quote: <verbatim JD sentence>},
    # model-extracted in the same analyze_jd call, validated deterministically in
    # services/job.py. NULL both for pre-migration rows and for postings naming no
    # people-leadership responsibility, so the selection trigger is resolved at USE
    # time (services/vault_evidence.py) — the jd_language pattern above.
    leadership_emphasis: Mapped[dict | None] = mapped_column(_JSON, nullable=True)
    # SG-20 / migration 0096: the facts the posting states about the employer, the
    # unit and the setting (list of short strings), bounded in services/job.py. NULL =
    # an analysis made before this build (never back-filled); [] = the posting says
    # nothing about the employer. Read by the statement check only (ADR-103 v5).
    job_context: Mapped[list | None] = mapped_column(_JSON, nullable=True)
    # LLM-extracted best-effort; nullable (recruiter-anonymised JDs omit company)
    company_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    # DACH occupation classification — KldB 2020 (BA-Klassifikation der Berufe 2020).
    # NULL when the LLM cannot confidently assign a code or for pre-migration rows.
    berufsbild_code: Mapped[str | None] = mapped_column(String(6), nullable=True)
    berufsbild_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("companies.id"), nullable=True
    )
    # Embedding vector for job-profile similarity scoring (migration 0016).
    # NULL until first embedding pass; always NULL on SQLite (noop provider).
    embedding: Mapped[list[float] | None] = mapped_column(_VECTOR_1024, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

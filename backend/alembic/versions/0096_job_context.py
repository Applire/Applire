# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""add job_context to job_analyses (ruling SG-20)

Revision ID: 0096
Revises: 0095
Create Date: 2026-12-01

SG-20: the job analysis extracts "job context" — short facts the posting
states about the employer, the unit and the setting — and the statement check
(ADR-103) reads it. One nullable JSONB ADD COLUMN, the 0056 shape. NULL = an
analysis made before this build: the posting row is the shared, immutable cache
(ADR-092 cl. 5), so it is never back-filled; its applications use the rule
alone. [] = the posting states nothing about the employer.
Downgrade drops the column.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0096"
down_revision: Union[str, None] = "0095"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# ADR-002 pattern: JSONB on PostgreSQL, plain JSON on SQLite test databases.
_JSON = JSONB().with_variant(JSON(), "sqlite")


def upgrade() -> None:
    op.add_column(
        "job_analyses",
        sa.Column("job_context", _JSON, nullable=True),
    )


def downgrade() -> None:
    op.drop_column("job_analyses", "job_context")

# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Guided start and the server-side comparison queue (ADR-109).

* ``cv_import_jobs.settled_at``: the person is done with this file.
* ``gap_analysis_jobs.automatic`` / ``attempts`` / ``finished_at``: who asked,
  how often a process started it, when it ended.
* ``user_settings.guided_start``: the step of the guided start.

Existing rows: nothing settled, nothing automatic, nobody in the guided start.
Downgrade drops the columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0097"
down_revision: Union[str, None] = "0096"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cv_import_jobs", sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "gap_analysis_jobs",
        sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "gap_analysis_jobs",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "gap_analysis_jobs", sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("user_settings", sa.Column("guided_start", sa.String(24), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("user_settings") as batch:
        batch.drop_column("guided_start")
    with op.batch_alter_table("gap_analysis_jobs") as batch:
        batch.drop_column("finished_at")
        batch.drop_column("attempts")
        batch.drop_column("automatic")
    with op.batch_alter_table("cv_import_jobs") as batch:
        batch.drop_column("settled_at")

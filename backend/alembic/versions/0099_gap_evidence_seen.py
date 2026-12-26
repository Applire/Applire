# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""gap_analyses.evidence_seen: which profile entries a comparison has read
(ADR-048 amended 2026-12-25, issue 859).

A JSON list of short hashes, one per profile entry. An entry whose hash is not in the list
is new since the comparison; only new entries may raise an open requirement before the next
comparison, and one text is judged once. NULL means the row predates this migration: it is
unknown what the comparison read, so nothing is raised from it. Downgrade drops the column.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0099"
down_revision: Union[str, None] = "0097"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "gap_analyses",
        sa.Column("evidence_seen", postgresql.JSONB().with_variant(sa.JSON(), "sqlite"), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("gap_analyses") as batch_op:
        batch_op.drop_column("evidence_seen")

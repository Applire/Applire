# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""generated_cvs.certificate_choice: which certificates were chosen for the posting
and why (ADR-112, issue 894).

A JSON object, see ``services/certificate_choice.py``. NULL means the CV predates this
migration or was written by an agent: it renders as before and the panel shows no reasons.
Downgrade drops the column.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0100"
down_revision: Union[str, None] = "0099"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "generated_cvs",
        sa.Column("certificate_choice", postgresql.JSONB().with_variant(sa.JSON(), "sqlite"), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("generated_cvs") as batch_op:
        batch_op.drop_column("certificate_choice")

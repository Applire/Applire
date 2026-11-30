# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""An import says when its merge was tried twice (RULING SG-9).

Column ``cv_import_jobs.retried`` (boolean, NOT NULL, default false): an import
whose merge timed out, was tried once more automatically and failed again says
so on its poll. Downgrade drops it.

Chain: 0094 (document audit state) -> 0095.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0095"
down_revision: Union[str, None] = "0094"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "cv_import_jobs",
        sa.Column("retried", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    with op.batch_alter_table("cv_import_jobs") as batch:
        batch.drop_column("retried")

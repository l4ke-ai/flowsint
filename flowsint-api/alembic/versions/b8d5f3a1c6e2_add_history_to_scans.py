"""Remember which nodes a scan was launched on and how much it found

Revision ID: b8d5f3a1c6e2
Revises: a7c4e2f9d1b3
Create Date: 2026-12-26 22:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8d5f3a1c6e2"
down_revision: Union[str, None] = "a7c4e2f9d1b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("scans", sa.Column("node_ids", sa.JSON(), nullable=True))
    op.add_column("scans", sa.Column("results_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("scans", "results_count")
    op.drop_column("scans", "node_ids")

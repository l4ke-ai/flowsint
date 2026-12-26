"""add name to scans

Revision ID: a7c4e2f9d1b3
Revises: e5f1c2d3b4a6
Create Date: 2026-12-26 13:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c4e2f9d1b3"
down_revision: Union[str, None] = "e5f1c2d3b4a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("scans", sa.Column("name", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("scans", "name")

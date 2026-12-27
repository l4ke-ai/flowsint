"""add the status CANCELLED of a stopped scan

Revision ID: d2f7b6c8e1a4
Revises: c4e9a2b7d6f1
Create Date: 2026-12-27 15:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d2f7b6c8e1a4"
down_revision: Union[str, None] = "c4e9a2b7d6f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TYPE eventlevel ADD VALUE IF NOT EXISTS 'CANCELLED'")


def downgrade() -> None:
    """Downgrade schema."""
    # PostgreSQL cannot remove a value of an enum. An older version cannot read it.
    op.execute("UPDATE scans SET status = 'FAILED' WHERE status = 'CANCELLED'")

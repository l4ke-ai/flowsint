"""index the logs and scans of a sketch

71a3e5b4db2a dropped the index of the scans and did not bring it back, the logs
have never had one.

Revision ID: a7c3e1f5b902
Revises: d2f7b6c8e1a4
Create Date: 2026-12-30 14:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c3e1f5b902"
down_revision: Union[str, None] = "d2f7b6c8e1a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index(
        "idx_logs_sketch_id_created_at", "logs", ["sketch_id", "created_at"]
    )
    op.create_index("idx_logs_created_at", "logs", ["created_at"])
    op.create_index(
        "idx_scans_sketch_id_started_at", "scans", ["sketch_id", "started_at"]
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("idx_scans_sketch_id_started_at", table_name="scans")
    op.drop_index("idx_logs_created_at", table_name="logs")
    op.drop_index("idx_logs_sketch_id_created_at", table_name="logs")

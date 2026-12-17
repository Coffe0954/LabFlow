"""Метки автоматических демо-очередей, студентов и таймеров."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("queues", sa.Column("demo_capacity", sa.Integer(), nullable=True))
    op.add_column(
        "users", sa.Column("demo_fixture", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.add_column(
        "queue_entries",
        sa.Column("demo_replay", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("queue_entries", "demo_replay")
    op.drop_column("users", "demo_fixture")
    op.drop_column("queues", "demo_capacity")

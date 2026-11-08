"""Старая цена и отметка о прочтении уведомления."""

import sqlalchemy as sa
from alembic import op


revision = "20261108_0010"
down_revision = "20261108_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Добавляет цену на момент события и отметку о прочтении."""
    op.add_column(
        "notifications",
        sa.Column("previous_price_kopecks", sa.Integer(), nullable=True),
    )
    op.add_column("notifications", sa.Column("read_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    """Удаляет поля, добавленные этой миграцией."""
    op.drop_column("notifications", "read_at")
    op.drop_column("notifications", "previous_price_kopecks")

"""Stores Telegram avatar bytes on the user."""

import sqlalchemy as sa
from alembic import op


revision = "20261108_0009"
down_revision = "20261108_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    op.add_column("users", sa.Column("avatar_bytes", sa.LargeBinary(), nullable=True))
    op.add_column("users", sa.Column("avatar_content_type", sa.String(length=32), nullable=True))


def downgrade() -> None:
    """Откатывает изменения этой миграции."""
    op.drop_column("users", "avatar_content_type")
    op.drop_column("users", "avatar_bytes")

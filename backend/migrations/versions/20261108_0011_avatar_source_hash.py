"""Stores a fingerprint for the Telegram avatar source URL."""

import sqlalchemy as sa
from alembic import op


revision = "20261108_0011"
down_revision = "20261108_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    op.add_column("users", sa.Column("avatar_source_hash", sa.String(length=64), nullable=True))


def downgrade() -> None:
    """Откатывает изменения этой миграции."""
    op.drop_column("users", "avatar_source_hash")

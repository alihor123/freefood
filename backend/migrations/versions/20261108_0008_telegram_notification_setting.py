"""Сохраняет настройку Telegram уведомлений пользователя."""

import sqlalchemy as sa
from alembic import op


revision = "20261108_0008"
down_revision = "20261107_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "telegram_notifications_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "telegram_notifications_enabled")

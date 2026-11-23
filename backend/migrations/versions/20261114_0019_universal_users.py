"""Добавляет VK и общую пару платформы с внешним ID."""

import sqlalchemy as sa
from alembic import op


revision = "20261114_0019"
down_revision = "20261114_0018"
branch_labels = None
depends_on = None


def upgrade():
    # SQLite 3.25+ renames columns in place and keeps child foreign keys intact.
    """Применяет изменения этой миграции."""
    op.execute("ALTER TABLE users RENAME COLUMN telegram_id TO external_id")
    op.execute(
        "ALTER TABLE users RENAME COLUMN "
        "telegram_notifications_enabled TO notifications_enabled"
    )
    op.add_column(
        "users",
        sa.Column("platform", sa.String(16), nullable=False, server_default="telegram"),
    )
    op.drop_index("ix_users_telegram_id", table_name="users")
    op.create_index(
        "uq_users_platform_external_id",
        "users",
        ["platform", "external_id"],
        unique=True,
    )


def downgrade():
    """Откатывает изменения этой миграции."""
    connection = op.get_bind()
    vk_users = connection.execute(
        sa.text("SELECT count(*) FROM users WHERE platform != 'telegram'")
    ).scalar_one()
    if vk_users:
        raise RuntimeError("Сначала удалите профили VK перед откатом схемы")
    op.drop_index("uq_users_platform_external_id", table_name="users")
    op.drop_column("users", "platform")
    op.execute(
        "ALTER TABLE users RENAME COLUMN "
        "notifications_enabled TO telegram_notifications_enabled"
    )
    op.execute("ALTER TABLE users RENAME COLUMN external_id TO telegram_id")
    op.create_index("ix_users_telegram_id", "users", ["telegram_id"], unique=True)

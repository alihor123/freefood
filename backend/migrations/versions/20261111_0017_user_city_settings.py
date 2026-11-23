"""Сохраняет города с настроенными избранными адресами."""

import sqlalchemy as sa
from alembic import op

revision = "20261111_0017"
down_revision = "20261111_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    op.create_table(
        "user_city_settings",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("city_id", sa.Integer(), sa.ForeignKey("cities.id", ondelete="CASCADE"), primary_key=True),
    )
    # У существующих пользователей текущий город уже настроен, даже при пустом избранном.
    op.execute("INSERT INTO user_city_settings (user_id, city_id) SELECT id, city_id FROM users WHERE onboarding_completed = 1 AND city_id IS NOT NULL")


def downgrade() -> None:
    """Откатывает изменения этой миграции."""
    op.drop_table("user_city_settings")

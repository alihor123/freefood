"""Добавляет завершение onboarding и избранные точки."""

import sqlalchemy as sa
from alembic import op


revision = "20261111_0016"
down_revision = "20261110_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    op.add_column(
        "users",
        sa.Column(
            "onboarding_completed",
            sa.Boolean(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_table(
        "favorite_locations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("location_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["location_id"], ["store_locations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "location_id", name="uq_favorite_locations_user_location"
        ),
    )
    op.create_index(
        "ix_favorite_locations_user_id", "favorite_locations", ["user_id"]
    )
    op.create_index(
        "ix_favorite_locations_location_id", "favorite_locations", ["location_id"]
    )


def downgrade() -> None:
    """Откатывает изменения этой миграции."""
    op.drop_index("ix_favorite_locations_location_id", table_name="favorite_locations")
    op.drop_index("ix_favorite_locations_user_id", table_name="favorite_locations")
    op.drop_table("favorite_locations")
    op.drop_column("users", "onboarding_completed")

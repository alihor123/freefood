"""Добавляет название города, ФИАС и координаты торговой точки."""

import sqlalchemy as sa
from alembic import op


revision = "20261109_0012"
down_revision = "20261108_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    op.add_column("store_locations", sa.Column("city_name", sa.String(128)))
    op.add_column("store_locations", sa.Column("city_fias_id", sa.String(36)))
    op.add_column("store_locations", sa.Column("latitude", sa.Float()))
    op.add_column("store_locations", sa.Column("longitude", sa.Float()))
    op.execute(
        sa.text(
            "UPDATE store_locations SET city_name = 'Ханты-Мансийск' "
            "WHERE city_code = 'khanty-mansiysk'"
        )
    )


def downgrade() -> None:
    """Откатывает изменения этой миграции."""
    with op.batch_alter_table("store_locations") as batch:
        batch.drop_column("longitude")
        batch.drop_column("latitude")
        batch.drop_column("city_fias_id")
        batch.drop_column("city_name")

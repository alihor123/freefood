"""Удаляет временный признак каталожного предложения."""

import sqlalchemy as sa
from alembic import op


revision = "20261115_0020"
down_revision = "20261114_0019"
branch_labels = None
depends_on = None


def upgrade():
    """Применяет изменения этой миграции."""
    with op.batch_alter_table("product_offers") as batch:
        batch.drop_column("is_catalog")


def downgrade():
    """Откатывает изменения этой миграции."""
    with op.batch_alter_table("product_offers") as batch:
        batch.add_column(
            sa.Column("is_catalog", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    # Старые признаки нельзя восстановить, поэтому сохраняем все offers видимыми как каталог.
    op.execute("UPDATE product_offers SET is_catalog = 1")

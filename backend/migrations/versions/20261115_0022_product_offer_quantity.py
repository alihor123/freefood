"""Добавляет остаток товара для каждой точки сети."""

import sqlalchemy as sa
from alembic import op


revision = "20261115_0022"
down_revision = "20261115_0021"
branch_labels = None
depends_on = None


def upgrade():
    """Применяет изменения этой миграции."""
    op.add_column(
        "product_offers",
        sa.Column("quantity", sa.Numeric(12, 3), nullable=True),
    )


def downgrade():
    """Откатывает изменения этой миграции."""
    op.drop_column("product_offers", "quantity")

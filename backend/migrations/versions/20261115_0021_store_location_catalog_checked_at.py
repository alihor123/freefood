"""Запоминает успешную полную проверку каталога точки."""

import sqlalchemy as sa
from alembic import op


revision = "20261115_0021"
down_revision = "20261115_0020"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "store_locations",
        sa.Column("catalog_checked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_column("store_locations", "catalog_checked_at")

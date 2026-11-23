"""Убирает уточнение района из адресов, в которых известна улица."""

import sqlalchemy as sa
from alembic import op

from app.catalog.addresses import street_address


revision = "20261110_0015"
down_revision = "20261110_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    db = op.get_bind()
    rows = db.execute(
        sa.text(
            "SELECT sl.id, sl.address, c.name, c.region FROM store_locations sl "
            "JOIN cities c ON c.id = sl.city_id"
        )
    ).all()
    changes = []
    for location_id, address, city, region in rows:
        street = street_address(address, city, region)
        if street != address:
            changes.append({"id": location_id, "street": street})
    if changes:
        db.execute(
            sa.text("UPDATE store_locations SET address = :street WHERE id = :id"),
            changes,
        )


def downgrade() -> None:
    """Уличные адреса поддерживаются и предыдущей версией приложения."""

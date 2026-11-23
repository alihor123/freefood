"""Оставляет в адресах точек улицу и раскрывает названия регионов."""

import sqlalchemy as sa
from alembic import op

from app.catalog.addresses import street_address
from app.cities.regions import full_region_name


revision = "20261110_0014"
down_revision = "20261109_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    db = op.get_bind()
    addresses = db.execute(
        sa.text(
            "SELECT sl.id, sl.address, c.name, c.region FROM store_locations sl "
            "JOIN cities c ON c.id = sl.city_id"
        )
    ).all()
    changes = []
    for location_id, address, city, region in addresses:
        street = street_address(address, city, region)
        if street != address:
            changes.append({"location_id": location_id, "street": street})
    if changes:
        db.execute(
            sa.text(
                "UPDATE store_locations SET address = :street WHERE id = :location_id"
            ),
            changes,
        )

    regions = db.execute(sa.text("SELECT DISTINCT region FROM cities")).scalars().all()
    for region in regions:
        full_name = full_region_name(region)
        if full_name != region:
            db.execute(
                sa.text("UPDATE cities SET region = :full_name WHERE region = :region"),
                {"full_name": full_name, "region": region},
            )


def downgrade() -> None:
    """Полные названия и адреса без города пригодны и для прежней версии."""

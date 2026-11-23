"""Добавляет точки магазинов и цены товаров по точкам."""

import sqlalchemy as sa
from alembic import op


revision = "20261107_0007"
down_revision = "20261107_0006"
branch_labels = None
depends_on = None

# Продуктовые точки формата MM на карте Магнита в Ханты-Мансийске.
LOCATIONS = (
    ("860497", "ул. Энгельса, 1"),
    ("860471", "ул. Светлая, 67"),
    ("508957", "ул. Уральская, 7"),
    ("860493", "ул. Пионерская, 70"),
    ("730503", "ул. Доронина, 19"),
    ("867039", "ул. Чехова, 72А"),
    ("860416", "ул. Карла Маркса, 17"),
    ("867052", "ул. Комсомольская, 29"),
    ("348959", "ул. Рознина, 52"),
    ("821389", "ул. Энгельса, 43"),
    ("342470", "ул. Гагарина, 35"),
    ("720818", "ул. Обская, 27А"),
    ("860521", "ул. Гагарина, 114"),
    ("307918", "ул. Рябиновая, 18"),
    ("352796", "ул. Сутормина, 24"),
    ("860519", "ул. Ямская, 10"),
    ("793444", "ул. Объездная, 53"),
    ("179390", "ул. Свободы, 10"),
    ("332689", "ул. Свободы, 34"),
    ("621962", "ул. Объездная, 61"),
    ("261971", "ул. Бориса Лосева, 3"),
    ("614071", "ул. Георгия Величко, 13"),
    ("463398", "ул. Самаровская, 2А"),
    ("172449", "ул. Солнечная, 20"),
)


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    op.create_table(
        "store_locations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "store_id",
            sa.Integer(),
            sa.ForeignKey("stores.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("city_code", sa.String(64), nullable=False),
        sa.Column("address", sa.String(255), nullable=False),
        sa.Column("external_id", sa.String(128), nullable=False),
        sa.Column("store_type", sa.String(16), server_default="1", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.UniqueConstraint(
            "store_id", "external_id", name="uq_store_locations_external"
        ),
    )
    op.create_table(
        "product_offers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "location_id",
            sa.Integer(),
            sa.ForeignKey("store_locations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("current_price_kopecks", sa.Integer()),
        sa.Column("previous_price_kopecks", sa.Integer()),
        sa.Column("discount_percent", sa.Numeric(5, 2)),
        sa.Column("in_stock", sa.Boolean()),
        sa.Column("last_checked", sa.DateTime()),
        sa.UniqueConstraint(
            "product_id", "location_id", name="uq_product_offers_product_location"
        ),
    )
    op.create_index("ix_product_offers_location", "product_offers", ["location_id"])
    with op.batch_alter_table("products") as batch:
        batch.add_column(sa.Column("catalog_location_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_products_catalog_location",
            "store_locations",
            ["catalog_location_id"],
            ["id"],
            ondelete="SET NULL",
        )
    with op.batch_alter_table("notifications") as batch:
        batch.add_column(sa.Column("offers", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("claimed_at", sa.DateTime(), nullable=True))

    # Снимки из старого каталога относятся только к точке на Энгельса, 1.
    connection = op.get_bind()
    store = connection.execute(
        sa.text("SELECT id FROM stores WHERE code = 'magnit' LIMIT 1")
    ).first()
    if store:
        connection.execute(
            sa.text(
                "INSERT INTO store_locations (store_id, city_code, address, external_id, store_type, is_active) "
                "VALUES (:store_id, 'khanty-mansiysk', :address, :external_id, '1', 1)"
            ),
            [
                {"store_id": store.id, "address": address, "external_id": external_id}
                for external_id, address in LOCATIONS
            ],
        )
        location_id = connection.execute(
            sa.text(
                "SELECT id FROM store_locations WHERE store_id = :store_id AND external_id = '860497'"
            ),
            {"store_id": store.id},
        ).scalar_one()
        connection.execute(
            sa.text(
                "UPDATE products SET catalog_location_id = :location_id WHERE store_id = :store_id"
            ),
            {"location_id": location_id, "store_id": store.id},
        )
        connection.execute(
            sa.text(
                "INSERT INTO product_offers (product_id, location_id, current_price_kopecks, "
                "previous_price_kopecks, discount_percent, in_stock, last_checked) "
                "SELECT id, :location_id, current_price_kopecks, previous_price_kopecks, "
                "discount_percent, in_stock, last_checked FROM products WHERE store_id = :store_id"
            ),
            {"location_id": location_id, "store_id": store.id},
        )


def downgrade() -> None:
    """Откатывает изменения этой миграции."""
    op.drop_index("ix_product_offers_location", table_name="product_offers")
    op.drop_table("product_offers")
    with op.batch_alter_table("notifications") as batch:
        batch.drop_column("claimed_at")
        batch.drop_column("offers")
    with op.batch_alter_table("products") as batch:
        batch.drop_constraint("fk_products_catalog_location", type_="foreignkey")
        batch.drop_column("catalog_location_id")
    op.drop_table("store_locations")

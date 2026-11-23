"""Добавляет города, переносит Ханты-Мансийск и сохраняет каталог."""

import sqlalchemy as sa
from alembic import op


revision = "20261109_0013"
down_revision = "20261109_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применяет изменения этой миграции."""
    cities = op.create_table(
        "cities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("region", sa.String(128), nullable=False),
        sa.Column("fias_id", sa.String(36), unique=True),
        sa.Column("code", sa.String(64), unique=True),
    )
    op.bulk_insert(
        cities,
        [
            {
                "id": 1,
                "name": "Ханты-Мансийск",
                "region": "Ханты-Мансийский автономный округ — Югра",
                "fias_id": "d680d1a9-ff89-42c0-b39f-143d2ffb520a",
                "code": "khanty-mansiysk",
            },
            {
                "id": 2,
                "name": "Москва",
                "region": "Москва",
                "fias_id": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5",
                "code": "moscow",
            },
        ],
    )
    op.create_table(
        "city_catalog_states",
        sa.Column(
            "city_id", sa.Integer(), sa.ForeignKey("cities.id"), primary_key=True
        ),
        sa.Column(
            "store_id", sa.Integer(), sa.ForeignKey("stores.id"), primary_key=True
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("last_success_at", sa.DateTime()),
    )
    # Сначала добавляем ссылку, чтобы сохранить все строки и связанные записи.
    for table in ("users", "store_locations", "notifications"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("city_id", sa.Integer(), nullable=True))
            batch.create_foreign_key(f"fk_{table}_city", "cities", ["city_id"], ["id"])
        op.execute(sa.text(f"UPDATE {table} SET city_id = 1"))
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                "city_id",
                existing_type=sa.Integer(),
                nullable=False,
                server_default=sa.text("1") if table != "store_locations" else None,
            )
            if table != "notifications":
                batch.create_index(f"ix_{table}_city_id", ["city_id"])
    with op.batch_alter_table("store_locations") as batch:
        batch.drop_column("city_fias_id")
        batch.drop_column("city_name")
        batch.drop_column("city_code")
    op.add_column(
        "product_offers",
        sa.Column(
            "is_catalog", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )
    op.add_column(
        "product_offers",
        sa.Column(
            "needs_tracking_check",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )

    # Сохранённая каталожная цена становится предложением её исходной точки.
    op.execute(
        sa.text(
            """
            INSERT INTO product_offers (
                product_id, location_id, current_price_kopecks,
                previous_price_kopecks, discount_percent, in_stock, last_checked
            )
            SELECT id, catalog_location_id, current_price_kopecks,
                previous_price_kopecks, discount_percent, in_stock, last_checked
            FROM products
            WHERE catalog_location_id IS NOT NULL AND last_checked IS NOT NULL
            ON CONFLICT(product_id, location_id) DO NOTHING
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE product_offers
            SET is_catalog = 1
            WHERE EXISTS (
                SELECT 1 FROM products
                WHERE products.id = product_offers.product_id
                    AND products.catalog_location_id = product_offers.location_id
                    AND products.last_checked IS NOT NULL
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO city_catalog_states
                (city_id, store_id, status, updated_at, last_success_at)
            SELECT 1, store_id, 'ready', max(last_checked), max(last_checked)
            FROM products
            WHERE catalog_location_id IS NOT NULL AND last_checked IS NOT NULL
            GROUP BY store_id
            """
        )
    )


def downgrade() -> None:
    """Откатывает изменения этой миграции."""
    with op.batch_alter_table("product_offers") as batch:
        batch.drop_column("is_catalog")
        batch.drop_column("needs_tracking_check")
    with op.batch_alter_table("store_locations") as batch:
        batch.add_column(sa.Column("city_code", sa.String(64)))
        batch.add_column(sa.Column("city_name", sa.String(128)))
        batch.add_column(sa.Column("city_fias_id", sa.String(36)))
    op.execute(
        sa.text(
            """
            UPDATE store_locations SET
                city_code = (SELECT coalesce(code, fias_id) FROM cities WHERE id = city_id),
                city_name = (SELECT name FROM cities WHERE id = city_id),
                city_fias_id = (SELECT fias_id FROM cities WHERE id = city_id)
            """
        )
    )
    with op.batch_alter_table("store_locations") as batch:
        batch.alter_column("city_code", existing_type=sa.String(64), nullable=False)
    for table in ("notifications", "store_locations", "users"):
        with op.batch_alter_table(table) as batch:
            if table != "notifications":
                batch.drop_index(f"ix_{table}_city_id")
            batch.drop_constraint(f"fk_{table}_city", type_="foreignkey")
            batch.drop_column("city_id")
    op.drop_table("city_catalog_states")
    op.drop_table("cities")

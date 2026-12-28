"""Подключение торговых сетей и история предложений для защиты от дублей."""

import sqlalchemy as sa
from alembic import op

revision = "20261228_0024"
down_revision = "20261120_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    db = op.get_bind()
    # Новые сети появляются в приложении только после импорта и проверки точек.
    db.execute(
        sa.text("INSERT INTO stores (code, name, is_active) VALUES (:code, :name, 0) "
                "ON CONFLICT(code) DO NOTHING"),
        [
            {"code": "lenta", "name": "Лента"},
            {"code": "monetka", "name": "Монетка"},
            {"code": "pyaterochka", "name": "Пятёрочка"},
            {"code": "perekrestok", "name": "Перекрёсток"},
        ],
    )
    # Старые ID не трогаем: на них ссылаются подписки пользователей.
    db.execute(
        sa.text("INSERT INTO app_categories (code, name) VALUES (:code, :name) "
                "ON CONFLICT(code) DO NOTHING"),
        [
            {"code": "canned", "name": "Консервация"},
            {"code": "auto", "name": "Автотовары"},
            {"code": "garden", "name": "Дача и сад"},
            {"code": "sport", "name": "Спорт и отдых"},
            {"code": "stationery", "name": "Канцтовары и творчество"},
        ],
    )
    op.add_column("product_offers", sa.Column("loyalty_card", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("product_offers", sa.Column("price_unit", sa.String(16)))
    op.create_table(
        "notification_offer_states",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("location_id", sa.Integer(), sa.ForeignKey("store_locations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("price_kopecks", sa.Integer(), nullable=False),
        sa.Column("discount_percent", sa.Numeric(5, 2), nullable=False),
    )
    # Берём последнее сообщение по каждому адресу, включая ещё не отправленные.
    # Не воскрешаем удалённые адреса и закончившиеся по данным магазина акции.
    op.execute("""
        INSERT INTO notification_offer_states
            (user_id, product_id, location_id, price_kopecks, discount_percent)
        WITH history AS (
            SELECT n.user_id, n.product_id,
                   j.value ->> 'location_id' AS location_id,
                   j.value ->> 'price_kopecks' AS price,
                   CAST(j.value ->> 'discount_percent' AS NUMERIC) AS discount,
                   row_number() OVER (
                       PARTITION BY n.user_id, n.product_id, j.value ->> 'location_id'
                       ORDER BY n.created_at DESC, n.id DESC
                   ) AS position
            FROM notifications n
            JOIN json_each(n.offers) AS j
            WHERE n.product_id IS NOT NULL AND j.type = 'object'
        )
        SELECT h.user_id, h.product_id, h.location_id, h.price, h.discount
        FROM history h
        JOIN products p ON p.id = h.product_id
        JOIN store_locations l ON l.id = h.location_id AND l.store_id = p.store_id
        JOIN users u ON u.id = h.user_id
        LEFT JOIN product_offers o ON o.product_id = p.id AND o.location_id = l.id
        WHERE h.position = 1 AND h.price > 0 AND h.discount > 0
          AND EXISTS (
              SELECT 1 FROM tracking_rules r
              WHERE r.user_id = h.user_id AND r.is_active
                AND (r.product_id = p.id OR r.category_id = p.app_category_id)
                AND (o.in_stock IS NOT TRUE OR o.discount_percent IS NULL
                     OR o.discount_percent >= r.min_discount_percent)
          )
    """)


def downgrade() -> None:
    # Не удаляем справочники: к этому моменту у них уже могут быть товары и подписки.
    op.drop_table("notification_offer_states")
    op.drop_column("product_offers", "price_unit")
    op.drop_column("product_offers", "loyalty_card")

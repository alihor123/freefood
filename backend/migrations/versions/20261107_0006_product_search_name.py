"""Добавляет нормализованное название товара для поиска по-русски."""

import sqlalchemy as sa
from alembic import op


revision = "20261107_0006"
down_revision = "20261025_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Заполняет search_name существующих товаров и делает поле обязательным."""
    with op.batch_alter_table("products") as batch:
        batch.add_column(sa.Column("search_name", sa.String(255), nullable=True))

    # lower() в SQLite не работает с кириллицей, поэтому значения считает Python.
    # Правило совпадает с normalize_search_text на момент миграции.
    connection = op.get_bind()
    products = sa.table(
        "products",
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("search_name", sa.String),
    )
    for product_id, name in connection.execute(
        sa.select(products.c.id, products.c.name)
    ):
        connection.execute(
            products.update()
            .where(products.c.id == product_id)
            .values(search_name=name.casefold().replace("ё", "е"))
        )

    with op.batch_alter_table("products") as batch:
        batch.alter_column(
            "search_name", existing_type=sa.String(255), nullable=False
        )


def downgrade() -> None:
    """Откатывает изменения этой миграции."""
    with op.batch_alter_table("products") as batch:
        batch.drop_column("search_name")

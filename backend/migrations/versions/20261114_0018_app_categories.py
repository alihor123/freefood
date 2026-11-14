"""Универсальные категории приложения и перенос существующих отслеживаний."""

import sqlalchemy as sa
from alembic import op

from app.catalog.category_migration import populate_categories, remap_tracking_rules

revision = "20261114_0018"
down_revision = "20261111_0017"
branch_labels = None
depends_on = None


def upgrade():
    """Сохраняет категории сети, разносит товары и объединяет правила пользователей."""
    op.rename_table("categories", "store_categories")
    op.create_table(
        "app_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
    )
    for table in ("store_categories", "products"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("app_category_id", sa.Integer(), nullable=True))
            batch.create_foreign_key(
                f"fk_{table}_app_category",
                "app_categories",
                ["app_category_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            batch.create_index(f"ix_{table}_app_category_id", ["app_category_id"])
    connection = op.get_bind()
    targets = populate_categories(connection)
    # Старый FK указывает на категории сети. Снимаем его перед заменой ID.
    convention = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}
    foreign_keys = sa.inspect(connection).get_foreign_keys("tracking_rules")
    old_fk = next(
        item for item in foreign_keys if item["constrained_columns"] == ["category_id"]
    )
    with op.batch_alter_table("tracking_rules", naming_convention=convention) as batch:
        batch.drop_constraint(
            old_fk["name"] or "fk_tracking_rules_category_id_store_categories",
            type_="foreignkey",
        )
    remap_tracking_rules(connection, targets)
    with op.batch_alter_table("tracking_rules") as batch:
        batch.create_foreign_key(
            "fk_tracking_app_category",
            "app_categories",
            ["category_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade():
    """Пустая схема обратима; объединённые пользовательские правила требуют копии БД."""
    connection = op.get_bind()
    count = connection.execute(
        sa.text("SELECT count(*) FROM tracking_rules WHERE category_id IS NOT NULL")
    ).scalar()
    if count:
        raise RuntimeError(
            "Для отката объединённых правил восстановите резервную копию SQLite"
        )
    with op.batch_alter_table("tracking_rules") as batch:
        batch.drop_constraint("fk_tracking_app_category", type_="foreignkey")
        batch.create_foreign_key(
            "fk_tracking_rules_category_id_store_categories",
            "store_categories",
            ["category_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    for table in ("products", "store_categories"):
        with op.batch_alter_table(table) as batch:
            batch.drop_index(f"ix_{table}_app_category_id")
            batch.drop_constraint(f"fk_{table}_app_category", type_="foreignkey")
            batch.drop_column("app_category_id")
    op.drop_table("app_categories")
    op.rename_table("store_categories", "categories")

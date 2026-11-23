import sqlalchemy as sa
import sqlite3
from contextlib import closing
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from app.config import BACKEND_DIR, settings

from app.catalog.category_migration import remap_tracking_rules


def test_mixed_category_rules_expand_and_duplicates_keep_highest_threshold():
    """Проверяет перенос правил категорий и выбор большего порога при слиянии."""
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    rules = sa.Table(
        "tracking_rules",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("category_id", sa.Integer),
        sa.Column("min_discount_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
    )
    products = sa.Table(
        "products",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("app_category_id", sa.Integer),
    )
    notifications = sa.Table(
        "notifications",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("rule_id", sa.Integer),
        sa.Column("product_id", sa.Integer),
    )
    metadata.create_all(engine)

    with engine.begin() as connection:
        connection.execute(
            rules.insert(),
            [
                {
                    "id": 1,
                    "user_id": 7,
                    "category_id": 101,
                    "min_discount_percent": 10,
                    "is_active": True,
                    "created_at": "2026-01-01",
                },
                {
                    "id": 2,
                    "user_id": 7,
                    "category_id": 102,
                    "min_discount_percent": 45,
                    "is_active": False,
                    "created_at": "2026-01-02",
                },
            ],
        )
        connection.execute(products.insert(), [{"id": 1, "app_category_id": 20}])
        connection.execute(
            notifications.insert(), [{"id": 1, "rule_id": 1, "product_id": 1}]
        )

        result = remap_tracking_rules(connection, {101: {10, 20}, 102: {10}})

        mapped = connection.execute(
            sa.select(
                rules.c.category_id, rules.c.min_discount_percent, rules.c.is_active
            ).order_by(rules.c.category_id)
        ).all()
        assert mapped == [(10, 45, True), (20, 10, True)]
        notification_rule = connection.execute(
            sa.select(notifications.c.rule_id)
        ).scalar_one()
        assert (
            notification_rule
            == connection.execute(
                sa.select(rules.c.id).where(rules.c.category_id == 20)
            ).scalar_one()
        )
        assert result == {"old_rules": 2, "new_rules": 2, "merged_rules": 1}


def test_alembic_preserves_populated_sqlite_and_repeated_upgrade(tmp_path, monkeypatch):
    """Проверяет реальное перестроение таблиц, слияние правил и историю уведомлений."""
    path = tmp_path / "legacy.db"
    monkeypatch.setattr(settings, "DATABASE_NAME", str(path))
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    with patch("logging.config.fileConfig"):
        command.upgrade(config, "20261111_0017")
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute(
                "INSERT INTO users (id,telegram_id,first_name,created_at,city_id) VALUES (99,123999,'Test','2026-11-01',1)"
            )
            db.executemany(
                "INSERT INTO categories (id,store_id,external_id,name) VALUES (?,1,?,?)",
                [
                    (101, "external-a", "Шоколад и конфеты"),
                    (102, "external-b", "Торты и десерты"),
                ],
            )
            db.executemany(
                "INSERT INTO products (id,store_id,category_id,external_id,name,search_name) VALUES (?,1,?,?,?,?)",
                [
                    (501, 101, "p1", "Шоколад", "шоколад"),
                    (502, 102, "p2", "Торт", "торт"),
                ],
            )
            db.executemany(
                "INSERT INTO tracking_rules (id,user_id,category_id,min_discount_percent,is_active,created_at) VALUES (?,99,?,?,?,'2026-11-01')",
                [
                    (301, 101, 10, 1),
                    (302, 102, 45, 0),
                ],
            )
            db.execute(
                "INSERT INTO notifications (id,user_id,rule_id,product_id,product_name,store_name,discount_percent,status,created_at,read_at,city_id) VALUES (401,99,302,502,'Торт','Магнит',50,'sent','2026-11-01','2026-11-02',1)"
            )
        command.upgrade(config, "head")
        command.upgrade(config, "head")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT id FROM products ORDER BY id").fetchall() == [
            (501,),
            (502,),
        ]
        rules = db.execute(
            "SELECT id,category_id,min_discount_percent,is_active FROM tracking_rules WHERE user_id=99"
        ).fetchall()
        assert len(rules) == 1
        rule_id, category_id, threshold, active = rules[0]
        assert (threshold, active) == (45, 1)
        assert db.execute(
            "SELECT code FROM app_categories WHERE id=?", (category_id,)
        ).fetchone() == ("sweets",)
        assert db.execute(
            "SELECT rule_id,product_id,status,read_at FROM notifications WHERE id=401"
        ).fetchone() == (rule_id, 502, "sent", "2026-11-02")

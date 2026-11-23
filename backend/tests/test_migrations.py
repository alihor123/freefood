import sqlite3
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config

from app.config import BACKEND_DIR, settings


def test_device_migration_preserves_existing_data_and_matches_models(
    tmp_path, monkeypatch
):
    """Проверяет сохранение данных миграцией устройств и соответствие ORM-моделям."""
    database_path = tmp_path / "existing.db"
    monkeypatch.setattr(settings, "DATABASE_NAME", str(database_path))
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    session_id = str(uuid4())
    with patch("logging.config.fileConfig"):
        command.upgrade(config, "20261010_0001")
        with closing(sqlite3.connect(database_path)) as db, db:
            db.execute(
                "INSERT INTO users (id, telegram_id, first_name, created_at) "
                "VALUES (1, 123, 'Test', '2026-10-25 00:00:00')"
            )
            db.execute(
                "INSERT INTO auth_sessions "
                "(id, user_id, refresh_token_hash, created_at, expires_at) "
                "VALUES (?, 1, ?, '2026-10-25 00:00:00', '2026-11-01 00:00:00')",
                (session_id, "a" * 64),
            )
            before = db.execute("SELECT * FROM auth_sessions").fetchone()

        command.upgrade(config, "head")
        command.upgrade(config, "head")
        command.check(config)
        with closing(sqlite3.connect(database_path)) as db, db:
            after = db.execute("SELECT * FROM auth_sessions").fetchone()
            assert after[:-1] == before
            assert after[-1] == session_id
            assert db.execute(
                "SELECT onboarding_completed FROM users WHERE id = 1"
            ).fetchone() == (0,)
            columns = db.execute("PRAGMA table_info(auth_sessions)").fetchall()
            assert next(column for column in columns if column[1] == "device_id")[3] == 1
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
                db.execute(
                    "INSERT INTO auth_sessions "
                    "(id, user_id, device_id, refresh_token_hash, created_at, expires_at) "
                    "VALUES (?, 1, ?, ?, '2026-10-25 00:00:00', '2026-11-01 00:00:00')",
                    (str(uuid4()), session_id, "b" * 64),
                )

        command.downgrade(config, "20261010_0001")
        with closing(sqlite3.connect(database_path)) as db:
            assert db.execute("SELECT * FROM auth_sessions").fetchone() == before
        command.upgrade(config, "head")


def test_catalog_checked_marker_migration_preserves_location_data(tmp_path, monkeypatch):
    """Проверяет сохранение данных магазинов миграцией отметки каталога."""
    database_path = tmp_path / "catalog-marker.db"
    monkeypatch.setattr(settings, "DATABASE_NAME", str(database_path))
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    with patch("logging.config.fileConfig"):
        command.upgrade(config, "20261115_0020")
        with closing(sqlite3.connect(database_path)) as db, db:
            db.execute("INSERT INTO stores (id, code, name, is_active) VALUES (998, 'marker-test', 'Тест', 1)")
            db.execute("INSERT INTO cities (id, name, region) VALUES (998, 'Город', 'Регион')")
            db.execute(
                "INSERT INTO store_locations "
                "(id, store_id, city_id, address, external_id, store_type, is_active) "
                "VALUES (998, 998, 998, 'Адрес', 'point-marker-test', '1', 1)"
            )

        command.upgrade(config, "20261115_0021")
        with closing(sqlite3.connect(database_path)) as db:
            assert db.execute(
                "SELECT store_id, city_id, address, external_id, catalog_checked_at "
                "FROM store_locations WHERE id = 998"
            ).fetchone() == (998, 998, "Адрес", "point-marker-test", None)
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []

        command.upgrade(config, "head")
        with closing(sqlite3.connect(database_path)) as db:
            columns = {
                column[1]: column for column in db.execute("PRAGMA table_info(product_offers)")
            }
            assert columns["quantity"][3] == 0
            assert columns["quantity"][2].upper() == "NUMERIC(12, 3)"

        command.downgrade(config, "20261115_0021")
        with closing(sqlite3.connect(database_path)) as db:
            assert "quantity" not in {
                column[1] for column in db.execute("PRAGMA table_info(product_offers)")
            }
        command.upgrade(config, "head")
        with closing(sqlite3.connect(database_path)) as db:
            assert "quantity" in {
                column[1] for column in db.execute("PRAGMA table_info(product_offers)")
            }

        command.downgrade(config, "20261115_0020")
        command.upgrade(config, "20261115_0021")
        with closing(sqlite3.connect(database_path)) as db:
            assert db.execute(
                "SELECT address, external_id FROM store_locations WHERE id = 998"
            ).fetchone() == ("Адрес", "point-marker-test")
            assert "catalog_checked_at" in {
                column[1]
                for column in db.execute("PRAGMA table_info(store_locations)")
            }
        command.upgrade(config, "head")

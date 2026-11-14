"""Проверка и применение миграции SQLite с обязательной резервной копией.

Без --apply миграция выполняется на временной копии. Пример из backend:
python scripts/migrate_app_categories.py --database freefood.db
python scripts/migrate_app_categories.py --database freefood.db --apply
Перед применением остановите локальный бэкенд, чтобы он не записывал старые ID.
"""

import argparse
from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

BACKEND = Path(__file__).resolve().parents[1]


def snapshot(source: Path, target: Path):
    """SQLite backup учитывает записи WAL, в отличие от обычного копирования файла."""
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
        with closing(sqlite3.connect(target)) as copy, copy:
            original.backup(copy)


def migrate(path: Path):
    """Применяет Alembic к выбранной БД, затем проверяет внешние ключи и целостность."""
    env = {**os.environ, "DATABASE_NAME": str(path)}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
    )
    with closing(sqlite3.connect(path)) as db:
        if (
            db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchall()
        ):
            raise RuntimeError("Проверка целостности SQLite не прошла")
        categories = db.execute("SELECT count(*) FROM app_categories").fetchone()[0]
        rules = db.execute(
            "SELECT count(*) FROM tracking_rules WHERE category_id IS NOT NULL"
        ).fetchone()[0]
        print(f"Категорий приложения: {categories}; правил категорий: {rules}")


def main():
    """Сначала прогоняет миграцию на копии; оригинал меняет только с --apply."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    database = args.database.resolve()
    if not database.is_file():
        parser.error("Файл базы данных не найден")
    with tempfile.TemporaryDirectory(prefix="freefood-categories-") as temp:
        trial = Path(temp) / "trial.db"
        snapshot(database, trial)
        migrate(trial)
    if not args.apply:
        print(
            "Проверена временная копия. Оригинал не изменён. Для применения добавьте --apply"
        )
        return
    backup = database.with_name(
        database.name
        + ".before-categories-"
        + datetime.now().strftime("%Y%m%d-%H%M%S")
        + ".bak"
    )
    snapshot(database, backup)
    print(f"Резервная копия: {backup}")
    migrate(database)
    print(
        "Миграция применена. Повторный запуск безопасен: Alembic не повторяет выполненные миграции."
    )


if __name__ == "__main__":
    main()

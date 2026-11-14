"""Перенос данных категорий v1. Используется миграцией и её локальными проверками."""

from collections import defaultdict

import sqlalchemy as sa

from app.catalog.category_mapping import (
    UNIVERSAL_CATEGORIES,
    product_category_code,
    source_category_code,
)


def populate_categories(connection):
    """Сохраняет внешние категории и назначает каждому товару общую категорию."""
    metadata = sa.MetaData()
    app = sa.Table("app_categories", metadata, autoload_with=connection)
    source = sa.Table("store_categories", metadata, autoload_with=connection)
    products = sa.Table("products", metadata, autoload_with=connection)
    stores = sa.Table("stores", metadata, autoload_with=connection)
    # Явные ID позволяют воспроизвести один и тот же справочник в каждой БД.
    connection.execute(
        app.insert(),
        [
            {"id": index, "code": code, "name": name}
            for index, (code, name) in enumerate(UNIVERSAL_CATEGORIES, 1)
        ],
    )
    ids = dict(connection.execute(sa.select(app.c.code, app.c.id)).all())
    merchants = dict(connection.execute(sa.select(stores.c.id, stores.c.code)).all())
    categories = connection.execute(sa.select(source)).mappings().all()
    by_id = {row["id"]: row for row in categories}
    targets = defaultdict(set)
    for row in categories:
        code = source_category_code(merchants[row["store_id"]], row["name"])
        connection.execute(
            source.update()
            .where(source.c.id == row["id"])
            .values(app_category_id=ids[code])
        )
    for row in connection.execute(sa.select(products)).mappings().all():
        category = by_id.get(row["category_id"])
        name = category["name"] if category else ""
        code = product_category_code(merchants[row["store_id"]], name, row["name"])
        target = ids[code]
        connection.execute(
            products.update()
            .where(products.c.id == row["id"])
            .values(app_category_id=target)
        )
        if category:
            targets[category["id"]].add(target)
    # Для пустой категории хотя бы сохраняем её общее соответствие.
    for row in categories:
        if not targets[row["id"]]:
            targets[row["id"]].add(
                ids[source_category_code(merchants[row["store_id"]], row["name"])]
            )
    return targets


def remap_tracking_rules(connection, targets):
    """Объединяет правила по пользователю и новой категории с максимальным порогом.

    Смешанное старое правило раскрывается в категории его товаров. История
    уведомлений сохраняется и привязывается к соответствующему новому правилу.
    Вызывается после снятия старого FK и до создания нового.
    """
    metadata = sa.MetaData()
    rules = sa.Table("tracking_rules", metadata, autoload_with=connection)
    notifications = sa.Table("notifications", metadata, autoload_with=connection)
    products = sa.Table("products", metadata, autoload_with=connection)
    old = (
        connection.execute(sa.select(rules).where(rules.c.category_id.is_not(None)))
        .mappings()
        .all()
    )
    if any(not targets.get(rule["category_id"]) for rule in old):
        raise RuntimeError(
            "У отслеживания отсутствует исходная категория. Исправьте связь перед переносом"
        )
    groups = defaultdict(list)
    for rule in old:
        for target in targets[rule["category_id"]]:
            groups[rule["user_id"], target].append(rule)
        # Временное отрицательное значение исключает конфликты UNIQUE при перестановке ID.
        connection.execute(
            rules.update()
            .where(rules.c.id == rule["id"])
            .values(category_id=-rule["id"])
        )
    used = set()
    keepers = {}
    for (user_id, target), members in sorted(groups.items()):
        keeper = next((row for row in members if row["id"] not in used), None)
        values = dict(
            user_id=user_id,
            category_id=target,
            min_discount_percent=max(row["min_discount_percent"] for row in members),
            is_active=any(row["is_active"] for row in members),
        )
        if keeper:
            keeper_id = keeper["id"]
            connection.execute(
                rules.update().where(rules.c.id == keeper_id).values(**values)
            )
        else:
            values["created_at"] = min(row["created_at"] for row in members)
            keeper_id = connection.execute(
                rules.insert().values(**values)
            ).inserted_primary_key[0]
        used.add(keeper_id)
        keepers[user_id, target] = keeper_id
    product_targets = dict(
        connection.execute(sa.select(products.c.id, products.c.app_category_id)).all()
    )
    saved_events = connection.execute(
        sa.select(
            notifications.c.id, notifications.c.rule_id, notifications.c.product_id
        ).where(notifications.c.rule_id.in_([row["id"] for row in old]))
    ).all()
    for rule in old:
        possible = targets[rule["category_id"]]
        for event_id, old_rule_id, product_id in saved_events:
            if old_rule_id != rule["id"]:
                continue
            target = product_targets.get(product_id)
            if target not in possible:
                target = min(possible)
            connection.execute(
                notifications.update()
                .where(notifications.c.id == event_id)
                .values(rule_id=keepers[rule["user_id"], target])
            )
    obsolete = {row["id"] for row in old} - used
    if obsolete:
        connection.execute(rules.delete().where(rules.c.id.in_(obsolete)))
    return {
        "old_rules": len(old),
        "new_rules": len(groups),
        "merged_rules": len(obsolete),
    }

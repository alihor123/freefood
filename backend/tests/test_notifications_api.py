from decimal import Decimal
from datetime import datetime, timezone

from sqlalchemy import select

from app.auth.models import User
from app.database import AsyncSessionLocal
from app.notifications.models import Notification


def test_history_returns_only_sent_notifications_of_current_user(client, login):
    """Проверяет выдачу только отправленных уведомлений текущего пользователя."""
    assert client.get("/api/notifications").status_code == 401
    owner = login(123456789)
    login(987654321)

    async def add_notifications():
        """Создаёт отправленные и ожидающие уведомления для двух пользователей."""
        async with AsyncSessionLocal() as db:
            users = dict((await db.execute(select(User.telegram_id, User.id))).all())
            for telegram_id, status, name in (
                (123456789, "sent", "Отправленное уведомление"),
                (123456789, "pending", "Ожидающее уведомление"),
                (987654321, "sent", "Чужое уведомление"),
            ):
                db.add(
                    Notification(
                        user_id=users[telegram_id],
                        product_name=name,
                        store_name="Магнит",
                        price_kopecks=7999,
                        previous_price_kopecks=10000,
                        discount_percent=Decimal("20.50"),
                        status=status,
                    )
                )
            await db.commit()

    client.portal.call(add_notifications)
    response = client.get("/api/notifications", headers=owner)
    assert response.status_code == 200
    assert [item["product_name"] for item in response.json()] == [
        "Отправленное уведомление"
    ]
    assert response.json()[0]["product_id"] is None
    assert response.json()[0]["previous_price_kopecks"] == 10000
    assert response.json()[0]["read_at"] is None
    assert response.json()[0]["image_url"] is None
    assert response.json()[0]["category_name"] is None
    assert response.json()[0]["is_category"] is False
    assert isinstance(response.json(), list)


def test_read_notification_is_owner_scoped_and_idempotent(client, login):
    """Проверяет доступ владельца и повторное прочтение уведомления."""
    owner = login(123456789)
    login(987654321)

    async def add_notifications():
        """Создаёт отправленное, чужое и ожидающее уведомления."""
        async with AsyncSessionLocal() as db:
            users = dict((await db.execute(select(User.telegram_id, User.id))).all())
            sent = Notification(
                user_id=users[123456789],
                product_name="Уведомление",
                store_name="Магнит",
                discount_percent=Decimal("20"),
                status="sent",
            )
            foreign = Notification(
                user_id=users[987654321],
                product_name="Чужое",
                store_name="Магнит",
                discount_percent=Decimal("20"),
                status="sent",
            )
            pending = Notification(
                user_id=users[123456789],
                product_name="Не отправлено",
                store_name="Магнит",
                discount_percent=Decimal("20"),
                status="pending",
            )
            db.add_all([sent, foreign, pending])
            await db.flush()
            ids = sent.id, foreign.id, pending.id
            await db.commit()
            return ids

    sent_id, foreign_id, pending_id = client.portal.call(add_notifications)

    first = client.patch(f"/api/notifications/{sent_id}/read", headers=owner)
    second = client.patch(f"/api/notifications/{sent_id}/read", headers=owner)
    assert first.status_code == 200
    assert second.json() == first.json()
    assert first.json()["read_at"].endswith("Z") or "+00:00" in first.json()["read_at"]
    assert (
        client.patch(f"/api/notifications/{foreign_id}/read", headers=owner).status_code
        == 404
    )
    assert (
        client.patch(f"/api/notifications/{pending_id}/read", headers=owner).status_code
        == 404
    )


def test_history_cursor_pages_all_rows_with_stable_ties_and_owner_scope(client, login):
    """Проверяет постраничную историю с устойчивой сортировкой и областью владельца."""
    owner = login(123456789)
    login(987654321)

    async def add_notifications():
        """Создаёт 67 событий владельца, чужое и ожидающее уведомления."""
        async with AsyncSessionLocal() as db:
            users = dict((await db.execute(select(User.telegram_id, User.id))).all())
            created_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
            rows = [
                Notification(
                    user_id=users[123456789],
                    product_name=f"Уведомление {index}",
                    store_name="Магнит",
                    discount_percent=Decimal("20"),
                    status="sent",
                    created_at=created_at,
                )
                for index in range(67)
            ]
            foreign = Notification(
                user_id=users[987654321],
                product_name="Чужое",
                store_name="Магнит",
                discount_percent=Decimal("20"),
                status="sent",
                created_at=created_at,
            )
            pending = Notification(
                user_id=users[123456789],
                product_name="Ожидающее",
                store_name="Магнит",
                discount_percent=Decimal("20"),
                status="pending",
                created_at=created_at,
            )
            db.add_all([*rows, foreign, pending])
            await db.flush()
            foreign_id, pending_id = foreign.id, pending.id
            ids = [row.id for row in rows]
            await db.commit()
            return ids, foreign_id, pending_id

    ids, foreign_id, pending_id = client.portal.call(add_notifications)
    first = client.get("/api/notifications?limit=30", headers=owner)
    assert first.status_code == 200
    assert len(first.json()) == 30
    second = client.get(
        f"/api/notifications?limit=30&before_id={first.json()[-1]['id']}",
        headers=owner,
    )
    assert second.status_code == 200
    third = client.get(
        f"/api/notifications?before_id={second.json()[-1]['id']}", headers=owner
    )
    assert third.status_code == 200
    all_items = first.json() + second.json() + third.json()
    assert len(all_items) == 67
    assert [item["id"] for item in all_items] == sorted(ids, reverse=True)
    assert client.get(
        f"/api/notifications?before_id={foreign_id}", headers=owner
    ).status_code == 404
    assert client.get(
        f"/api/notifications?before_id={pending_id}", headers=owner
    ).status_code == 404


def test_read_all_marks_unloaded_sent_history_of_current_user(client, login):
    """Проверяет прочтение всей отправленной истории пользователя."""
    assert client.patch("/api/notifications/read-all").status_code == 401
    owner = login(123456789)
    other_user = login(987654321)
    created_at = datetime(2026, 1, 2, tzinfo=timezone.utc)

    async def add_notifications():
        """Создаёт прочитанные, непрочитанные, ожидающие и чужие записи."""
        async with AsyncSessionLocal() as db:
            users = dict((await db.execute(select(User.telegram_id, User.id))).all())
            rows = [
                Notification(
                    user_id=users[telegram_id],
                    product_name=name,
                    store_name="Магнит",
                    discount_percent=Decimal("20"),
                    status=status,
                    created_at=created_at,
                    read_at=read_at,
                )
                for telegram_id, name, status, read_at in (
                    (123456789, "Старое", "sent", None),
                    (123456789, "Уже прочитано", "sent", created_at),
                    (123456789, "Ожидающее", "pending", None),
                    (987654321, "Чужое", "sent", None),
                )
            ]
            db.add_all(rows)
            await db.commit()

    client.portal.call(add_notifications)
    first = client.get("/api/notifications?limit=1", headers=owner)
    assert first.json()[0]["read_at"] is not None
    assert first.headers["X-Has-Older-Unread"] == "1"

    response = client.patch("/api/notifications/read-all", headers=owner)
    assert response.status_code == 200
    assert client.patch("/api/notifications/read-all", headers=owner).status_code == 200
    after = client.get("/api/notifications", headers=owner)
    assert after.headers["X-Has-Older-Unread"] == "0"
    assert [item["read_at"] for item in after.json()] == [
        first.json()[0]["read_at"],
        response.json()["read_at"],
    ]
    foreign = client.get("/api/notifications", headers=other_user)
    assert foreign.json()[0]["read_at"] is None

    async def pending_read_at():
        """Возвращает время прочтения ожидающего уведомления."""
        async with AsyncSessionLocal() as db:
            return await db.scalar(
                select(Notification.read_at).where(Notification.status == "pending")
            )

    assert client.portal.call(pending_read_at) is None

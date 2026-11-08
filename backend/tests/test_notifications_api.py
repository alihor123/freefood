from decimal import Decimal

from sqlalchemy import select

from app.auth.models import User
from app.database import AsyncSessionLocal
from app.notifications.models import Notification


def test_history_returns_only_sent_notifications_of_current_user(client, login):
    assert client.get("/api/notifications").status_code == 401
    owner = login(123456789)
    login(987654321)

    async def add_notifications():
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
    owner = login(123456789)
    login(987654321)

    async def add_notifications():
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

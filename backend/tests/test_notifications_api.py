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

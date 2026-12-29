import asyncio
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.notifications.creation import _build_product_notifications
from app.notifications.models import NotificationOfferState


def _run_with_db(scenario):
    """Запускает сценарий на минимальной SQLite-базе в памяти."""
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            await connection.run_sync(NotificationOfferState.__table__.create)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as session:
            await scenario(session)
        await engine.dispose()

    asyncio.run(run())


def _inputs(discount: str = "30", price: int = 10000, in_stock: bool = True):
    product = SimpleNamespace(id=10, name="Кофе", app_category_id=4)
    location = SimpleNamespace(id=20, city_id=1, address="Точка 20")
    offer = SimpleNamespace(
        product_id=10,
        location_id=20,
        current_price_kopecks=price,
        previous_price_kopecks=15000,
        discount_percent=Decimal(discount) if discount is not None else None,
        loyalty_card=True,
        price_unit="кг",
        in_stock=in_stock,
    )
    rule = SimpleNamespace(
        id=30,
        user_id=40,
        product_id=10,
        category_id=None,
        min_discount_percent=Decimal("20"),
    )
    states = {}
    return product, location, offer, rule, states


async def _build(db, values):
    product, location, offer, rule, states = values
    return await _build_product_notifications(
        product,
        "Магнит",
        [rule],
        [(offer, location, None)],
        {40: {20}},
        states,
        db,
    )


def test_first_offer_and_price_drop_notify_but_unchanged_offer_does_not():
    async def scenario(db_session):
        values = _inputs()

        first = await _build(db_session, values)
        assert len(first) == 1
        assert first[0].offers[0]["loyalty_card"] is True
        assert first[0].offers[0]["price_unit"] == "кг"
        await db_session.commit()

        values = _inputs()
        values[4].update(
            {
                (40, 10, 20): await db_session.scalar(
                    select(NotificationOfferState).where(
                        NotificationOfferState.user_id == 40,
                        NotificationOfferState.product_id == 10,
                        NotificationOfferState.location_id == 20,
                    )
                )
            }
        )
        assert await _build(db_session, values) == []

        values = _inputs(price=9000)
        values[4].update(
            {
                (40, 10, 20): await db_session.scalar(
                    select(NotificationOfferState).where(
                        NotificationOfferState.user_id == 40,
                        NotificationOfferState.product_id == 10,
                        NotificationOfferState.location_id == 20,
                    )
                )
            }
        )
        assert len(await _build(db_session, values)) == 1

    _run_with_db(scenario)


def test_discount_drop_updates_baseline_without_notification():
    async def scenario(db_session):
        values = _inputs()
        assert len(await _build(db_session, values)) == 1
        await db_session.commit()

        state = await db_session.scalar(select(NotificationOfferState))
        values = _inputs(discount="25", price=9000)
        values[4][(40, 10, 20)] = state
        assert await _build(db_session, values) == []
        assert state.discount_percent == Decimal("25")
        assert state.price_kopecks == 9000

    _run_with_db(scenario)


def test_confirmed_in_stock_end_resets_but_out_of_stock_does_not():
    async def scenario(db_session):
        values = _inputs()
        assert len(await _build(db_session, values)) == 1
        await db_session.commit()
        state = await db_session.scalar(select(NotificationOfferState))

        values = _inputs(discount=None, in_stock=False)
        values[4][(40, 10, 20)] = state
        assert await _build(db_session, values) == []
        assert await db_session.scalar(select(NotificationOfferState)) is state

        values = _inputs(discount=None, in_stock=True)
        values[4][(40, 10, 20)] = state
        assert await _build(db_session, values) == []
        await db_session.flush()
        assert await db_session.scalar(select(NotificationOfferState)) is None

        values = _inputs(discount="30", price=8500)
        assert len(await _build(db_session, values)) == 1

    _run_with_db(scenario)

from decimal import Decimal

import pytest

from app.catalog.adapters import magnit


@pytest.fixture
def product_raw():
    return {
        "id": 71,
        "productId": "10000071",
        "name": "Товар Магнита",
        "price": 8990,
        "storeCode": "860497",
        "quantity": 8,
        "promotion": {
            "isPromotion": True,
            "discountPercent": None,
            "oldPrice": None,
        },
        "badges": [{"text": "По карте"}],
    }


def test_parse_card_price_marks_loyalty_without_inventing_discount(product_raw):
    product = magnit.parse_product(product_raw)

    assert product.current_price_kopecks == 8990
    assert product.loyalty_card is True
    assert product.previous_price_kopecks is None
    assert product.discount_percent == Decimal(0)


def test_parse_card_badge_with_regular_discount(product_raw):
    product_raw["promotion"] = {
        "isPromotion": True,
        "discountPercent": 20,
        "oldPrice": 11238,
    }

    product = magnit.parse_product(product_raw)

    assert product.loyalty_card is True
    assert product.previous_price_kopecks == 11238
    assert product.discount_percent == Decimal(20)


@pytest.mark.parametrize("text", ["По карте", " по карте ", "ОТ 2 ШТ ПО КАРТЕ", "Цена по карте"])
def test_parse_card_badge_normalizes_text(product_raw, text):
    product_raw["badges"] = [{"text": text}]

    assert magnit.parse_product(product_raw).loyalty_card is True


@pytest.mark.parametrize(
    "badges",
    [
        None,
        [],
        [{"text": "+5% с Премиум"}],
        [{"text": None}],
        [{"label": "По карте"}],
        ["По карте"],
        [None],
    ],
)
def test_parse_ignores_missing_or_unrelated_badges(product_raw, badges):
    product_raw["badges"] = badges

    assert magnit.parse_product(product_raw).loyalty_card is False


def test_parse_ignores_card_promotion_fields_without_badge(product_raw):
    product_raw.pop("badges")

    assert magnit.parse_product(product_raw).loyalty_card is False


def test_parse_point_offer_preserves_card_flag(product_raw):
    product = magnit.parse_point_offer(
        product_raw, store_code="860497", product_id="10000071"
    )

    assert product is not None
    assert product.loyalty_card is True

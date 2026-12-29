from app.catalog.category_mapping import (
    UNIVERSAL_CATEGORIES,
    classify_product_category,
    product_category_code,
    source_category_code,
)


STORES = ("lenta", "monetka", "pyaterochka", "perekrestok")


def test_new_categories_preserve_existing_ids():
    codes = [code for code, _ in UNIVERSAL_CATEGORIES]

    assert codes[26:] == ["other", "canned", "auto", "garden", "sport", "stationery"]


def test_lenta_category_names_are_classified_with_normalization():
    assert source_category_code("lenta", "  МОЛОЧНЫЕ   продукты ") == "dairy"
    assert source_category_code("lenta", "Консервация") == "canned"
    assert source_category_code("lenta", "Несуществующая категория") == "other"


def test_all_supported_stores_classify_product_names_in_mixed_categories():
    expected = {
        "Туалетная бумага": "paper_goods",
        "Консервы овощные горошек": "canned",
        "Щетка стеклоочистителя автомобильная": "auto",
        "Семена томата": "garden",
        "Гантели для фитнеса": "sport",
        "Тетрадь школьная": "stationery",
        "Йогурт клубничный": "dairy",
    }
    for store in STORES:
        for name, category in expected.items():
            assert product_category_code(store, "Акции и подборки", name) == category


def test_mixed_and_duplicate_category_names_do_not_force_other():
    names = ("Овощи, фрукты и зелень", "овощи, ФРУКТЫ и зелень", "Подборка товаров")

    assert [source_category_code("lenta", name) for name in names] == [
        "produce",
        "produce",
        "other",
    ]
    assert product_category_code("lenta", names[-1], "Яблоки Голден") == "produce"


def test_magnit_explicit_mapping_and_unknown_fallback_are_preserved():
    assert source_category_code("magnit", "Вино") == "alcohol"
    assert source_category_code("magnit", "Кофейня") == "ready_meals"
    assert source_category_code("magnit", "Неизвестно") == "other"
    assert product_category_code("magnit", "Без лишнего в составе", "Пиво светлое") == "alcohol"


def test_product_classifier_honors_fallback_for_unknown_title():
    assert classify_product_category("Совершенно неизвестная вещь", "home") == "home"
    assert product_category_code("unknown", "Техника", "Кабель") == "other"


def test_product_classifier_keeps_item_identity_ahead_of_ingredient_words():
    assert classify_product_category("Шоколад молочный") == "sweets"
    assert classify_product_category("Шампунь с молоком") == "personal_care"
    assert classify_product_category("Кошачьи консервы") == "pet_supplies"
    assert classify_product_category("Краска для волос") == "personal_care"


def test_lenta_root_categories_have_explicit_mappings():
    expected = {
        "Сыры": "dairy",
        "Молочные продукты, яйцо": "dairy",
        "Масло, майонез, соусы, специи": "condiments",
        "Напитки": "drinks",
        "Энергетические напитки": "energy_drinks",
        "Пиво": "alcohol",
        "Консервация": "canned",
        "Спорт и отдых": "sport",
        "Автотовары": "auto",
        "Дача и сад": "garden",
        "Канцтовары, хобби, книги": "stationery",
    }

    for name, category in expected.items():
        assert source_category_code("lenta", name) == category


def test_explicit_store_category_is_not_overridden_by_product_title():
    cases = (
        ("Сладости", "Шоколад молочный", "sweets"),
        ("Уход, гигиена", "Шампунь с молоком", "personal_care"),
        ("Товары для животных", "Консервы для кошек", "pet_supplies"),
        ("Уход, гигиена", "Краска для волос", "personal_care"),
    )
    for source_name, product_name, expected in cases:
        assert product_category_code("lenta", source_name, product_name) == expected


def test_mixed_store_categories_use_product_title_for_energy_and_beer():
    assert product_category_code("lenta", "Новинки", "Энергетический напиток") == "energy_drinks"
    assert product_category_code("lenta", "Новинки", "Пиво светлое") == "alcohol"

    assert product_category_code("lenta", "Напитки", "Напиток энергетический") == "energy_drinks"

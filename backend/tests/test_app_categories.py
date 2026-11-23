from app.catalog.category_mapping import (
    product_category_code,
    source_category_code,
)


def test_source_mapping_uses_store_and_source_category_name():
    """Проверяет сценарий: source mapping uses store and source category name."""
    assert source_category_code("magnit", "Энергетические напитки") == "energy_drinks"
    assert source_category_code("magnit", "Колбасные изделия") == "sausage"


def test_source_mapping_does_not_treat_a_local_id_as_a_source_category():
    # A database row ID must not change category mapping between environments.
    """Проверяет сценарий: source mapping does not treat a local id as a source category."""
    assert source_category_code("magnit", "Энергетические напитки") == "energy_drinks"
    assert source_category_code("magnit", "999999") == "other"


def test_product_name_refines_mixed_energy_drink_category():
    """Проверяет сценарий: product name refines mixed energy drink category."""
    assert product_category_code("magnit", "Напитки", "Lit Energy") == "energy_drinks"
    assert product_category_code("magnit", "Напитки", "Red Bull") == "energy_drinks"
    assert product_category_code("magnit", "Напитки", "Яблочный сок") == "drinks"


def test_product_name_distinguishes_sausage_and_apple_juice():
    """Проверяет сценарий: product name distinguishes sausage and apple juice."""
    assert product_category_code("magnit", "Мясо", "Колбаса Докторская") == "sausage"
    assert product_category_code("magnit", "Фрукты и овощи", "Сок яблочный") == "drinks"


def test_mixed_collection_uses_product_type_instead_of_flavour():
    """Шоколадный вкус и овощной соус не меняют основной тип товара."""
    examples = {
        "Батончик протеиновый Кокос Bombbar": "sweets",
        "Морской коктейль Добрый океан в масле": "fish",
        "Филе-кусочки сельди По-шведски": "fish",
        "Хлопья овсяные с молоком черника": "pantry",
        "Напиток кисломолочный Teos Pro": "dairy",
        "Чипсы со вкусом сыра": "snacks",
        "Фасоль Пиканта печеная в томатном соусе": "pantry",
        "Закуска с непонятным составом": "other",
    }
    for product, expected in examples.items():
        assert product_category_code("magnit", "Контроль калорий", product) == expected

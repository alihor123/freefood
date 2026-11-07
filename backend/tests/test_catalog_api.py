def _names(response) -> list[str]:
    assert response.status_code == 200
    return [item["name"] for item in response.json()["items"]]


def test_stores_and_categories_with_product_counts(client, catalog):
    stores = client.get("/api/stores").json()
    assert stores["total"] == 1
    assert stores["items"][0]["name"] == "Магнит"

    categories = client.get("/api/categories", params={"store_id": catalog["store"]})
    assert categories.status_code == 200
    counts = {item["name"]: item["product_count"] for item in categories.json()["items"]}
    assert counts == {"Молочное": 2, "Сладости": 2}

    other_store = client.get("/api/categories", params={"store_id": 999})
    assert other_store.json() == {"items": [], "total": 0}


def test_search_ignores_case_and_yo_and_escapes_like_wildcards(client, catalog):
    assert _names(client.get("/api/products", params={"search": "темный шоколад"})) == [
        "Тёмный ШОКОЛАД 70%"
    ]
    assert _names(client.get("/api/products", params={"search": "ТЁМН"})) == [
        "Тёмный ШОКОЛАД 70%"
    ]
    # % и _ ищутся как обычные символы, а не как шаблоны LIKE.
    assert _names(client.get("/api/products", params={"search": "70%"})) == [
        "Тёмный ШОКОЛАД 70%"
    ]
    assert _names(client.get("/api/products", params={"search": "_"})) == [
        "Конфеты_ассорти"
    ]


def test_filters_convert_rubles_to_kopecks(client, catalog):
    by_price = client.get("/api/products", params={"min_price": "89.5", "max_price": "130"})
    assert sorted(_names(by_price)) == ["Молоко 3,2%", "Тёмный ШОКОЛАД 70%"]

    # Граница с долей копейки не расширяет диапазон.
    assert _names(client.get("/api/products", params={"max_price": "89.499"})) == []

    assert sorted(
        _names(client.get("/api/products", params={"min_discount_percent": "10"}))
    ) == ["Молоко 3,2%", "Тёмный ШОКОЛАД 70%"]
    assert _names(
        client.get(
            "/api/products",
            params={"category_id": catalog["sweets"], "in_stock": "false"},
        )
    ) == ["Конфеты_ассорти"]


def test_sorting_keeps_unknown_values_last_and_paginates(client, catalog):
    assert _names(client.get("/api/products")) == [
        "Тёмный ШОКОЛАД 70%",
        "Молоко 3,2%",
        "Конфеты_ассорти",
        "Кефир",
    ]
    assert _names(client.get("/api/products", params={"sort": "price_asc"})) == [
        "Молоко 3,2%",
        "Тёмный ШОКОЛАД 70%",
        "Конфеты_ассорти",
        "Кефир",
    ]
    assert _names(client.get("/api/products", params={"sort": "recently_checked"}))[
        :2
    ] == ["Конфеты_ассорти", "Тёмный ШОКОЛАД 70%"]

    page = client.get("/api/products", params={"page": 2, "page_size": 3}).json()
    assert page["total"] == 4
    assert page["pages"] == 2
    assert [item["name"] for item in page["items"]] == ["Кефир"]


def test_product_card_returns_rubles_and_404_for_missing(client, catalog):
    response = client.get(f"/api/products/{catalog['chocolate']}")
    assert response.status_code == 200
    card = response.json()
    assert card["current_price"] == "129.99"
    assert card["previous_price"] == "199.99"
    assert card["discount_percent"] == "35.00"
    assert card["category_id"] == catalog["sweets"]
    assert "description" in card

    unknown = client.get(f"/api/products/{catalog['unknown']}").json()
    assert unknown["current_price"] is None
    assert unknown["discount_percent"] is None
    assert unknown["in_stock"] is None

    assert client.get("/api/products/999999").status_code == 404

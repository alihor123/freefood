def test_create_product_and_category_rules_with_target_details(
    client, catalog, login
):
    """Проверяет создание товарного и категорийного правил с параметрами цели."""
    headers = login()

    product_rule = client.post(
        "/api/tracking",
        json={"product_id": catalog["chocolate"], "min_discount_percent": 30},
        headers=headers,
    )
    assert product_rule.status_code == 201
    body = product_rule.json()
    assert body["store_id"] == catalog["store"]
    assert body["store"]["id"] == catalog["store"]
    assert body["store"]["code"] == "magnit"
    assert body["is_active"] is True
    assert body["product"]["name"] == "Тёмный ШОКОЛАД 70%"
    assert body["product"]["discount_percent"] == "35.00"
    assert body["category"] is None

    category_rule = client.post(
        "/api/tracking",
        json={
            "category_id": catalog["sweets"],
            "min_discount_percent": "15.5",
            "is_active": False,
        },
        headers=headers,
    )
    assert category_rule.status_code == 201
    assert category_rule.json()["category"]["name"] == "Сладости и десерты"
    assert category_rule.json()["min_discount_percent"] == "15.50"
    assert category_rule.json()["product"] is None
    assert category_rule.json()["store"] is None
    assert category_rule.json()["store_id"] is None

    listing = client.get("/api/tracking", headers=headers).json()
    assert listing["total"] == 2
    assert listing["pages"] == 1
    assert {item["id"] for item in listing["items"]} == {
        body["id"],
        category_rule.json()["id"],
    }


def test_create_rejects_duplicates_missing_targets_and_zero_threshold(
    client, catalog, login
):
    """Проверяет отказ для дубликатов, отсутствующих целей и нулевого порога."""
    headers = login()
    payload = {"product_id": catalog["milk"], "min_discount_percent": 10}

    assert client.post("/api/tracking", json=payload, headers=headers).status_code == 201
    duplicate = client.post("/api/tracking", json=payload, headers=headers)
    assert duplicate.status_code == 409

    missing_product = client.post(
        "/api/tracking",
        json={"product_id": 999999, "min_discount_percent": 10},
        headers=headers,
    )
    missing_category = client.post(
        "/api/tracking",
        json={"category_id": 999999, "min_discount_percent": 10},
        headers=headers,
    )
    zero = client.post(
        "/api/tracking",
        json={"product_id": catalog["candy"], "min_discount_percent": 0},
        headers=headers,
    )
    assert missing_product.status_code == 404
    assert missing_category.status_code == 404
    assert zero.status_code == 422

    # Тот же товар у другого пользователя — отдельное правило.
    other = client.post("/api/tracking", json=payload, headers=login(987654321))
    assert other.status_code == 201


def test_patch_and_delete_only_own_rules(client, catalog, login):
    """Проверяет изменение и удаление только собственных правил."""
    owner = login()
    stranger = login(987654321)
    created = client.post(
        "/api/tracking",
        json={"category_id": catalog["dairy"], "min_discount_percent": 20},
        headers=owner,
    ).json()
    url = f"/api/tracking/{created['id']}"

    assert client.get(url, headers=stranger).status_code == 404
    assert (
        client.patch(url, json={"is_active": False}, headers=stranger).status_code
        == 404
    )
    assert client.delete(url, headers=stranger).status_code == 404

    patched = client.patch(url, json={"min_discount_percent": 40}, headers=owner)
    assert patched.status_code == 200
    assert patched.json()["min_discount_percent"] == "40.00"
    assert patched.json()["is_active"] is True
    assert patched.json()["category"]["name"] == "Молочные продукты и яйца"

    assert client.patch(url, json={}, headers=owner).status_code == 422
    assert (
        client.patch(url, json={"min_discount_percent": 0}, headers=owner).status_code
        == 422
    )

    assert client.delete(url, headers=owner).status_code == 204
    assert client.get(url, headers=owner).status_code == 404
    assert client.get("/api/tracking", headers=owner).json()["total"] == 0


def test_list_is_paginated_newest_first(client, catalog, login):
    """Проверяет пагинация списка правил с новыми записями в начале."""
    headers = login()
    ids = [
        client.post(
            "/api/tracking",
            json={"product_id": catalog[name], "min_discount_percent": 5},
            headers=headers,
        ).json()["id"]
        for name in ("chocolate", "candy", "milk")
    ]

    first = client.get(
        "/api/tracking", params={"page_size": 2}, headers=headers
    ).json()
    second = client.get(
        "/api/tracking", params={"page": 2, "page_size": 2}, headers=headers
    ).json()

    assert first["total"] == 3
    assert first["pages"] == 2
    assert [item["id"] for item in first["items"] + second["items"]] == ids[::-1]

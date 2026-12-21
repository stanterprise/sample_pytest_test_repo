import re

import httpx
import pytest

from tests.support.data import BOTTLE, PRODUCT_COUNT, RAIN_JACKET
from tests.support.shop import add_to_cart, expect_ok

pytestmark = pytest.mark.api

PRODUCT_FIELDS = {"id", "sku", "name", "category", "price", "stock", "rating", "description"}


@pytest.mark.smoke
@pytest.mark.observer_demo
def test_lists_products_with_a_stable_schema(http: httpx.Client) -> None:
    response = expect_ok(http.get("/api/products"))
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert body["total"] == PRODUCT_COUNT
    first = body["items"][0]
    assert set(first) == PRODUCT_FIELDS
    assert re.fullmatch(r"ACM-\d{4}", first["sku"])
    assert isinstance(first["price"], int)


@pytest.mark.parametrize(
    ("sort", "key", "descending"),
    [("price-asc", "price", False), ("price-desc", "price", True), ("rating", "rating", True)],
)
def test_sorts_products(http: httpx.Client, sort: str, key: str, descending: bool) -> None:
    items = http.get("/api/products", params={"sort": sort}).json()["items"]
    values = [item[key] for item in items]
    assert values == sorted(values, reverse=descending)


@pytest.mark.parametrize(
    ("params", "skus"),
    [
        pytest.param(
            {"category": "Apparel", "q": "jacket"}, [RAIN_JACKET.sku], id="category-and-query"
        ),
        pytest.param({"q": "acm-1010"}, [BOTTLE.sku], id="sku-query"),
        pytest.param(
            {"q": "  INSULATED "}, ["ACM-1004", "ACM-1010"], id="trimmed-case-insensitive"
        ),
        pytest.param({"category": "Snacks"}, [], id="unknown-category"),
    ],
)
def test_filters_products(http: httpx.Client, params: dict[str, str], skus: list[str]) -> None:
    body = http.get("/api/products", params=params).json()
    assert [item["sku"] for item in body["items"]] == skus
    assert body["total"] == len(skus)


def test_unknown_products_return_404(http: httpx.Client) -> None:
    response = http.get("/api/products/404")
    assert response.status_code == 404
    assert response.json() == {"error": "Product not found"}


class TestReviews:
    def test_need_at_least_ten_characters(self, api: httpx.Client) -> None:
        response = api.post(
            f"/api/products/{BOTTLE.id}/reviews", json={"rating": 5, "text": "Great"}
        )
        assert response.status_code == 422

    def test_are_published_with_the_author_name(self, api: httpx.Client, observer) -> None:
        text = "Keeps water cold through a full summer hike."
        with observer.step("Post a review"):
            response = api.post(
                f"/api/products/{BOTTLE.id}/reviews", json={"rating": 4, "text": text}
            )
            assert response.status_code == 201
        with observer.step("Read it back"):
            reviews = api.get(f"/api/products/{BOTTLE.id}/reviews").json()["items"]
            assert {"rating": 4, "text": text} in [
                {"rating": r["rating"], "text": r["text"]} for r in reviews
            ]


class TestStores:
    @pytest.mark.parametrize(
        ("lat", "lon", "city"),
        [
            (43.7, -79.4, "Toronto"),
            (40.7, -74.0, "New York"),
            (51.5, -0.1, "London"),
            (48.1, 11.6, "Berlin"),
        ],
    )
    def test_finds_the_nearest_store(
        self, http: httpx.Client, lat: float, lon: float, city: str
    ) -> None:
        store = http.get("/api/stores/nearest", params={"lat": lat, "lon": lon}).json()
        assert store["city"] == city

    @pytest.mark.parametrize("params", [{}, {"lat": "43.7"}, {"lat": "north", "lon": "-79.4"}])
    def test_requires_coordinates(self, http: httpx.Client, params: dict[str, str]) -> None:
        assert http.get("/api/stores/nearest", params=params).status_code == 400


def test_recommendations_skip_items_already_in_the_cart(api: httpx.Client) -> None:
    before = [item["id"] for item in api.get("/api/recommendations").json()["items"]]
    assert len(before) == 3
    add_to_cart(api, before[0])
    after = [item["id"] for item in api.get("/api/recommendations").json()["items"]]
    assert before[0] not in after
    assert len(after) == 3

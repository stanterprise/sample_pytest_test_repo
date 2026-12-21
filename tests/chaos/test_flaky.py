"""Storefront checks under turbulence.

Faults are rolled on every attempt, so pytest-rerunfailures usually turns these into
"flaky" results. Faults hit the test body, a class-scoped fixture (setup) and a
fixture finalizer (teardown), so Observer sees failed, broken and flaky outcomes.
"""

from collections.abc import Iterator

import httpx
import pytest

from tests.support.chaos import chaos
from tests.support.data import BOTTLE, HEADLAMP, VALID_CARD, build_address
from tests.support.shop import add_to_cart, client, expect_ok

pytestmark = pytest.mark.flaky(reruns=2)


def test_the_catalog_loads_while_the_api_is_slow(http: httpx.Client) -> None:
    headers = chaos.latency_headers("catalog API slower than the client timeout", 0.3, ms=3000)
    response = expect_ok(http.get("/api/products", headers=headers, timeout=2))
    assert response.json()["total"] == 12


def test_checkout_survives_payment_gateway_hiccups(api: httpx.Client, observer) -> None:
    with observer.step("Fill the cart"):
        add_to_cart(api, HEADLAMP.id)
    with observer.step("Pay"):
        response = api.post(
            "/api/orders",
            json={"shipping": build_address(), "card": VALID_CARD},
            headers=chaos.fault_headers("payment gateway 503", 0.25),
        )
        expect_ok(response)
    assert response.json()["status"] == "pending"


@pytest.fixture(scope="class")
def snapshot(base_url: str) -> list[dict]:
    """Fetched once per class; a fault here errors the setup of every test in the class."""
    with client(base_url) as http:
        headers = chaos.fault_headers("inventory service 503 in class setup", 0.2)
        return expect_ok(http.get("/api/products", headers=headers)).json()["items"]


class TestInventorySnapshot:
    def test_low_stock_items_are_flagged(self, snapshot: list[dict]) -> None:
        low_stock = sorted(p["sku"] for p in snapshot if 0 < p["stock"] < 5)
        assert low_stock == ["ACM-1002", "ACM-1012"]

    def test_sold_out_items_cannot_be_bought(self, snapshot: list[dict], api: httpx.Client) -> None:
        for product in (p for p in snapshot if p["stock"] == 0):
            response = api.post("/api/cart/items", json={"productId": product["id"]})
            assert response.status_code == 409


class TestWithAccountCleanup:
    @pytest.fixture
    def cleanup(self, api: httpx.Client) -> Iterator[None]:
        yield
        headers = chaos.fault_headers("cleanup API 503 in teardown", 0.15)
        expect_ok(api.delete("/api/me/data", headers=headers))

    def test_cart_totals_add_up(self, api: httpx.Client, cleanup: None) -> None:
        cart = add_to_cart(api, BOTTLE.id, 2)
        assert cart["subtotal"] == BOTTLE.price * 2

import re
import time

import httpx
import pytest

from tests.support.data import (
    DECLINED_CARD,
    EXPRESS_SHIPPING,
    HEADLAMP,
    STANDARD_SHIPPING,
    TRAIL_SHOES,
    VALID_CARD,
    build_address,
)
from tests.support.shop import add_to_cart, expect_ok, place_order

pytestmark = pytest.mark.api

ORDER_ID = re.compile(r"ORD-\d{6}")


@pytest.mark.parametrize(
    ("seed_cart", "body", "status"),
    [
        pytest.param(
            False, {"shipping": build_address(), "card": VALID_CARD}, 422, id="empty-cart"
        ),
        pytest.param(
            True, {"shipping": build_address(city=""), "card": VALID_CARD}, 422, id="missing-city"
        ),
        pytest.param(True, {"shipping": build_address(), "card": "4242"}, 422, id="short-card"),
        pytest.param(
            True, {"shipping": build_address(), "card": DECLINED_CARD}, 402, id="declined-card"
        ),
    ],
)
def test_rejects_invalid_orders(
    api: httpx.Client, seed_cart: bool, body: dict, status: int
) -> None:
    if seed_cart:
        add_to_cart(api, HEADLAMP.id)
    assert api.post("/api/orders", json=body).status_code == status


@pytest.mark.smoke
def test_creates_an_order_and_empties_the_cart(api: httpx.Client) -> None:
    order = place_order(api, [(HEADLAMP.id, 1)])
    assert ORDER_ID.fullmatch(order["id"])
    assert order["total"] == HEADLAMP.price + STANDARD_SHIPPING
    assert api.get("/api/cart").json()["count"] == 0


@pytest.mark.parametrize(
    ("items", "method", "shipping"),
    [
        pytest.param([(HEADLAMP.id, 1)], "standard", STANDARD_SHIPPING, id="standard"),
        pytest.param([(TRAIL_SHOES.id, 1)], "standard", 0, id="free-over-100"),
        pytest.param([(HEADLAMP.id, 1)], "express", EXPRESS_SHIPPING, id="express"),
    ],
)
@pytest.mark.parametrize("country", ["US", "CA", "GB", "DE"])
def test_charges_shipping(
    api: httpx.Client, items: list[tuple[int, int]], method: str, shipping: int, country: str
) -> None:
    order = place_order(api, items, country=country, shipping_method=method)
    assert order["shippingCost"] == shipping
    assert order["total"] == order["subtotal"] + shipping
    assert order["shipping"]["country"] == country


@pytest.mark.slow
def test_payment_confirmation_completes(api: httpx.Client, observer) -> None:
    with observer.step("Place the order"):
        order = place_order(api, [(HEADLAMP.id, 1)])
        assert order["status"] == "pending"
    with observer.step("Poll until the payment is confirmed"):
        deadline = time.monotonic() + 5
        status = order["status"]
        while status == "pending" and time.monotonic() < deadline:
            time.sleep(0.25)
            status = api.get(f"/api/orders/{order['id']}").json()["status"]
        assert status == "confirmed"


def test_orders_are_private(api: httpx.Client, other_shopper: httpx.Client) -> None:
    order = place_order(api, [(HEADLAMP.id, 1)])
    assert other_shopper.get(f"/api/orders/{order['id']}").status_code == 404
    assert other_shopper.get("/api/orders").json()["items"] == []


class TestRefunds:
    def test_full_refunds_are_exact(self, api: httpx.Client, observer) -> None:
        with observer.step("Place the order"):
            order = place_order(api, [(HEADLAMP.id, 1)])
        with observer.step("Refund the full amount"):
            refunded = expect_ok(
                api.post(
                    f"/api/orders/{order['id']}/refunds",
                    json={"amount": order["total"], "reason": "Return"},
                )
            ).json()
        assert refunded["status"] == "refunded"
        assert refunded["refundable"] == 0

    @pytest.mark.xfail(reason="ACME-142: partial refunds drop the cents", strict=True)
    def test_partial_refunds_are_exact(self, api: httpx.Client) -> None:
        order = place_order(api, [(HEADLAMP.id, 1)])
        refunded = api.post(
            f"/api/orders/{order['id']}/refunds", json={"amount": 1050, "reason": "Damaged"}
        ).json()
        assert refunded["refunded"] == 1050

    def test_whole_dollar_partial_refunds_are_exact(self, api: httpx.Client) -> None:
        order = place_order(api, [(HEADLAMP.id, 1)])
        refunded = api.post(
            f"/api/orders/{order['id']}/refunds", json={"amount": 1000, "reason": "Damaged"}
        ).json()
        assert refunded["refunded"] == 1000
        assert refunded["status"] == "partially refunded"

    @pytest.mark.parametrize(
        "amount", [0, -100, 99.5, 10**7], ids=["zero", "negative", "fractional", "too-much"]
    )
    def test_rejects_invalid_amounts(self, api: httpx.Client, amount: float) -> None:
        order = place_order(api, [(HEADLAMP.id, 1)])
        response = api.post(f"/api/orders/{order['id']}/refunds", json={"amount": amount})
        assert response.status_code == 422


def test_exports_orders_as_a_csv_attachment(api: httpx.Client) -> None:
    order = place_order(api, [(HEADLAMP.id, 1)])
    response = expect_ok(api.get("/api/reports/orders.csv"))
    assert re.fullmatch(
        r'attachment; filename="orders-\d{4}-\d{2}-\d{2}\.csv"',
        response.headers["content-disposition"],
    )
    header, *rows = response.text.strip().split("\n")
    assert header == "order_id,created_at,status,total"
    assert [row.split(",")[0] for row in rows] == [order["id"]]

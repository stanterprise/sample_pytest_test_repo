"""HTTP helpers for the Acme Shop API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from tests.support.data import VALID_CARD, Country, build_address, unique_email


def expect_ok(response: httpx.Response) -> httpx.Response:
    assert response.is_success, (
        f"{response.request.method} {response.request.url.path} → "
        f"{response.status_code} {response.text}"
    )
    return response


@dataclass(frozen=True)
class Account:
    email: str
    password: str
    name: str
    token: str


def client(base_url: str, token: str | None = None, timeout: float = 10.0) -> httpx.Client:
    headers = {"authorization": f"Bearer {token}"} if token else {}
    return httpx.Client(base_url=base_url, headers=headers, timeout=timeout)


def create_account(http: httpx.Client, label: str = "shopper") -> Account:
    """Register and sign in a throwaway shopper; the session teardown removes it."""
    email = unique_email(label)
    body = {"email": email, "password": "correct-horse-1", "name": f"Shopper {email.split('@')[0]}"}
    expect_ok(http.post("/api/register", json=body))
    token = expect_ok(http.post("/api/login", json=body)).json()["token"]
    return Account(email=email, password=body["password"], name=body["name"], token=token)


def add_to_cart(api: httpx.Client, product_id: int, quantity: int = 1) -> dict[str, Any]:
    return expect_ok(
        api.post("/api/cart/items", json={"productId": product_id, "quantity": quantity})
    ).json()


def place_order(
    api: httpx.Client,
    items: list[tuple[int, int]],
    country: Country = "US",
    shipping_method: str = "standard",
) -> dict[str, Any]:
    for product_id, quantity in items:
        add_to_cart(api, product_id, quantity)
    body = {
        "shipping": build_address(country),
        "shippingMethod": shipping_method,
        "card": VALID_CARD,
    }
    return expect_ok(api.post("/api/orders", json=body)).json()

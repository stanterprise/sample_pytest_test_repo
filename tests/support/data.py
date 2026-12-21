"""Seed data that mirrors app/server.mjs."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Product:
    id: int
    sku: str
    name: str
    price: int
    stock: int


TRAIL_SHOES = Product(1, "ACM-1001", "Trail Running Shoes", 12900, 14)
HIKING_BOOTS = Product(2, "ACM-1002", "Waterproof Hiking Boots", 18950, 3)
RAIN_JACKET = Product(4, "ACM-1004", "Insulated Rain Jacket", 21900, 0)
CAMP_STOVE = Product(7, "ACM-1007", "Camp Stove", 6499, 31)
HEADLAMP = Product(8, "ACM-1008", "Headlamp 400lm", 3999, 52)
BOTTLE = Product(10, "ACM-1010", "Insulated Water Bottle", 2999, 80)
DUFFEL = Product(12, "ACM-1012", "Expedition Duffel 90L", 15900, 2)

PRODUCT_COUNT = 12
STANDARD_SHIPPING = 599
EXPRESS_SHIPPING = 1499
FREE_SHIPPING_THRESHOLD = 10000

VALID_CARD = "4242 4242 4242 4242"
DECLINED_CARD = "4000 0000 0000 0002"


@dataclass(frozen=True)
class Credentials:
    email: str
    password: str
    name: str

    def as_login(self) -> dict[str, str]:
        return {"email": self.email, "password": self.password}


# Shared seeded accounts: sign in with them, but never mutate their data.
CUSTOMER = Credentials("casey@acme.test", "demo-pass", "Casey Customer")
ADMIN = Credentials("ada@acme.test", "admin-pass", "Ada Admin")

Country = Literal["US", "CA", "GB", "DE"]

_CITIES: dict[str, dict[str, str]] = {
    "US": {"address": "350 5th Ave", "city": "New York", "zip": "10118"},
    "CA": {"address": "290 Bremner Blvd", "city": "Toronto", "zip": "M5V 3L9"},
    "GB": {"address": "221B Baker Street", "city": "London", "zip": "NW1 6XE"},
    "DE": {"address": "Pariser Platz 1", "city": "Berlin", "zip": "10117"},
}


def build_address(country: Country = "US", **overrides: str) -> dict[str, str]:
    return {"name": "Jordan Tester", "country": country, **_CITIES[country], **overrides}


def run_email_suffix() -> str:
    """Accounts created by this process end with this suffix, so teardown can remove them.

    The run tag is shared by every xdist worker; the worker id keeps their cleanups apart.
    """
    tag = os.environ.get("ACME_RUN_TAG", "local")
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    return f"@run-{tag}-{worker}.acme.test"


def unique_email(label: str) -> str:
    return f"{label}-{secrets.token_hex(4)}{run_email_suffix()}"

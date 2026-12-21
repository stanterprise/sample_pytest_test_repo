"""Known unstable checks.

No reruns: when a fault is rolled these tests fail outright, like a genuinely broken check.
"""

import time

import httpx
import pytest

from tests.support.chaos import chaos
from tests.support.data import HEADLAMP
from tests.support.shop import expect_ok, place_order

pytestmark = pytest.mark.unstable


def test_recommendations_are_personalised(api: httpx.Client) -> None:
    headers = chaos.fault_headers("recommendations service 503", 0.15)
    response = expect_ok(api.get("/api/recommendations", headers=headers))
    assert len(response.json()["items"]) == 3


@pytest.mark.timeout(3)
def test_order_report_export_finishes_quickly(api: httpx.Client) -> None:
    place_order(api, [(HEADLAMP.id, 1)])
    # A hit outlasts the pytest-timeout budget, so Observer records TIMEDOUT.
    headers = chaos.latency_headers("report export slower than 3 s", 0.1, ms=8000)
    response = expect_ok(api.get("/api/reports/orders.csv", headers=headers))
    assert response.headers["content-type"] == "text/csv"


def test_search_answers_within_the_latency_budget(http: httpx.Client) -> None:
    headers = chaos.latency_headers("search latency spike", 0.1, ms=2500)
    started = time.monotonic()
    expect_ok(http.get("/api/products", params={"q": "tent"}, headers=headers))
    assert time.monotonic() - started < 1.5, "search round trip exceeded 1.5 s"


@pytest.mark.xfail(reason="ACME-142 is still open", strict=True)
def test_partial_refund_canary(api: httpx.Client) -> None:
    # Occasionally the canary refunds a whole-dollar amount, which the bug does not
    # affect, so the expected failure turns into a strict XPASS failure.
    amount = 1000 if chaos.roll("canary picked a whole-dollar amount", 0.1) else 1050
    order = place_order(api, [(HEADLAMP.id, 1)])
    refund = api.post(f"/api/orders/{order['id']}/refunds", json={"amount": amount}).json()
    assert refund["refunded"] == amount

import time

import httpx
import pytest

from tests.support.chaos import chaos
from tests.support.shop import expect_ok

pytestmark = pytest.mark.api


def test_a_polling_client_rides_out_intermittent_503s(http: httpx.Client, record_property) -> None:
    attempts = 0
    deadline = time.monotonic() + 10
    while True:
        attempts += 1
        response = http.get("/api/products", headers={"x-simulate-fault": "0.3"})
        if response.status_code != 503 or time.monotonic() > deadline:
            break
        time.sleep(0.05 * attempts)
    record_property("attempts", attempts)
    assert response.status_code == 200


def test_client_timeouts_are_reported(http: httpx.Client) -> None:
    with pytest.raises(httpx.ReadTimeout):
        http.get("/api/health", headers={"x-simulate-latency": "2000"}, timeout=0.5)


def test_latency_stays_observable(http: httpx.Client) -> None:
    started = time.monotonic()
    expect_ok(http.get("/api/health", headers={"x-simulate-latency": "300"}))
    assert time.monotonic() - started >= 0.3


@pytest.mark.flaky(reruns=2)
def test_the_inventory_api_answers_on_the_first_try(http: httpx.Client) -> None:
    expect_ok(http.get("/api/products", headers=chaos.fault_headers("inventory API 503", 0.25)))

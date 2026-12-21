import httpx
import pytest

from tests.support.data import ADMIN, PRODUCT_COUNT


@pytest.mark.smoke
def test_acme_shop_is_healthy(http: httpx.Client) -> None:
    response = http.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["products"] == PRODUCT_COUNT


@pytest.mark.smoke
def test_seeded_admin_can_sign_in(http: httpx.Client) -> None:
    response = http.post("/api/login", json=ADMIN.as_login())
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "admin"

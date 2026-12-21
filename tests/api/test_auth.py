import re

import httpx
import pytest

from tests.support.data import CUSTOMER, unique_email
from tests.support.shop import Account

pytestmark = pytest.mark.api


class TestRegistration:
    @pytest.mark.parametrize(
        ("body", "status", "error"),
        [
            pytest.param(
                {"email": "not-an-email", "password": "long-enough"},
                422,
                "A valid email is required",
                id="malformed-email",
            ),
            pytest.param(
                {"email": "short@pw.acme.test", "password": "short"},
                422,
                "Password must have at least 8 characters",
                id="short-password",
            ),
            pytest.param(
                {"email": CUSTOMER.email, "password": "long-enough"},
                409,
                "An account with this email already exists",
                id="existing-email",
            ),
        ],
    )
    def test_rejects_invalid_registrations(
        self, http: httpx.Client, body: dict[str, str], status: int, error: str
    ) -> None:
        response = http.post("/api/register", json=body)
        assert response.status_code == status
        assert response.json()["error"] == error

    def test_emails_are_case_insensitive(self, http: httpx.Client) -> None:
        email = unique_email("case")
        assert (
            http.post("/api/register", json={"email": email, "password": "long-enough"}).status_code
            == 201
        )
        duplicate = http.post(
            "/api/register", json={"email": email.upper(), "password": "long-enough"}
        )
        assert duplicate.status_code == 409


class TestLogin:
    def test_returns_a_bearer_token_and_session_cookie(self, http: httpx.Client) -> None:
        response = http.post("/api/login", json=CUSTOMER.as_login())
        assert response.status_code == 200
        body = response.json()
        assert re.fullmatch(r"[0-9a-f-]{36}", body["token"])
        assert body["user"]["email"] == CUSTOMER.email
        assert body["user"]["role"] == "customer"
        assert "HttpOnly" in response.headers["set-cookie"]

    @pytest.mark.parametrize(
        "credentials",
        [
            pytest.param({"email": CUSTOMER.email, "password": "wrong-pass"}, id="wrong-password"),
            pytest.param(
                {"email": "nobody@acme.test", "password": "demo-pass"}, id="unknown-email"
            ),
            pytest.param({}, id="empty-body"),
        ],
    )
    def test_rejects_bad_credentials(self, http: httpx.Client, credentials: dict[str, str]) -> None:
        response = http.post("/api/login", json=credentials)
        assert response.status_code == 401
        assert response.json() == {"error": "Invalid email or password"}

    def test_logout_ends_the_cookie_session(self, http: httpx.Client) -> None:
        assert http.post("/api/login", json=CUSTOMER.as_login()).status_code == 200
        assert http.get("/api/me").status_code == 200
        assert http.post("/api/logout").status_code == 200
        assert http.get("/api/me").status_code == 401


@pytest.mark.parametrize(
    "path",
    ["/api/me", "/api/cart", "/api/orders", "/api/recommendations", "/api/reports/orders.csv"],
)
def test_protected_endpoints_require_a_session(http: httpx.Client, path: str) -> None:
    response = http.get(path)
    assert response.status_code == 401
    assert response.json() == {"error": "Sign in required"}


def test_the_bearer_token_identifies_the_shopper(api: httpx.Client, account: Account) -> None:
    me = api.get("/api/me").json()
    assert me["email"] == account.email
    assert me["role"] == "customer"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/admin/users"),
        ("GET", "/api/admin/stats"),
        ("DELETE", "/api/admin/users?emailSuffix=@acme.test"),
    ],
)
def test_customers_cannot_use_admin_endpoints(api: httpx.Client, method: str, path: str) -> None:
    assert api.request(method, path).status_code == 403

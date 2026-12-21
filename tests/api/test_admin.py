import httpx
import pytest

from tests.support.data import ADMIN, CUSTOMER, HEADLAMP
from tests.support.shop import Account, expect_ok, place_order

pytestmark = pytest.mark.api


def test_lists_users_including_the_seeded_accounts(
    admin_api: httpx.Client, account: Account
) -> None:
    users = {
        user["email"]: user["role"]
        for user in expect_ok(admin_api.get("/api/admin/users")).json()["items"]
    }
    assert users[ADMIN.email] == "admin"
    assert users[CUSTOMER.email] == "customer"
    assert users[account.email] == "customer"


def test_reports_store_statistics(admin_api: httpx.Client) -> None:
    stats = expect_ok(admin_api.get("/api/admin/stats")).json()
    assert set(stats) == {"users", "orders", "revenue"}
    assert stats["users"] >= 2


def test_sees_orders_placed_by_shoppers(admin_api: httpx.Client, api: httpx.Client) -> None:
    order = place_order(api, [(HEADLAMP.id, 1)])
    assert expect_ok(admin_api.get(f"/api/orders/{order['id']}")).json()["total"] == order["total"]


class TestRoles:
    @pytest.mark.parametrize("role", ["support", "admin", "customer"])
    def test_changes_a_shopper_role(
        self, admin_api: httpx.Client, other_shopper: httpx.Client, role: str
    ) -> None:
        shopper = other_shopper.get("/api/me").json()
        response = admin_api.patch(f"/api/admin/users/{shopper['id']}", json={"role": role})
        assert response.json() == {"id": shopper["id"], "role": role}
        assert other_shopper.get("/api/me").json()["role"] == role

    def test_rejects_unknown_roles(self, admin_api: httpx.Client, api: httpx.Client) -> None:
        shopper_id = api.get("/api/me").json()["id"]
        response = admin_api.patch(f"/api/admin/users/{shopper_id}", json={"role": "owner"})
        assert response.status_code == 422

    def test_unknown_users_return_404(self, admin_api: httpx.Client) -> None:
        response = admin_api.patch("/api/admin/users/no-such-user", json={"role": "support"})
        assert response.status_code == 404


@pytest.mark.parametrize("suffix", ["", "@x.io"])
def test_bulk_delete_needs_a_specific_suffix(admin_api: httpx.Client, suffix: str) -> None:
    response = admin_api.delete("/api/admin/users", params={"emailSuffix": suffix})
    assert response.status_code == 422

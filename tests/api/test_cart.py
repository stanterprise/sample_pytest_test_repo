import httpx
import pytest

from tests.support.data import BOTTLE, HEADLAMP, HIKING_BOOTS, RAIN_JACKET, Product
from tests.support.shop import add_to_cart

pytestmark = pytest.mark.api


def test_adds_updates_and_removes_items(api: httpx.Client) -> None:
    add_to_cart(api, HEADLAMP.id, 2)
    cart = api.patch(f"/api/cart/items/{HEADLAMP.id}", json={"quantity": 3}).json()
    assert cart["count"] == 3
    assert cart["subtotal"] == HEADLAMP.price * 3
    cart = api.delete(f"/api/cart/items/{HEADLAMP.id}").json()
    assert cart == {"items": [], "count": 0, "subtotal": 0}


def test_adding_the_same_product_merges_lines(api: httpx.Client) -> None:
    add_to_cart(api, BOTTLE.id, 1)
    cart = add_to_cart(api, BOTTLE.id, 2)
    assert [(line["sku"], line["quantity"]) for line in cart["items"]] == [(BOTTLE.sku, 3)]
    assert cart["items"][0]["lineTotal"] == BOTTLE.price * 3


@pytest.mark.parametrize(
    ("product", "quantity"),
    [(RAIN_JACKET, 1), (HIKING_BOOTS, HIKING_BOOTS.stock + 1)],
    ids=lambda value: value.sku if isinstance(value, Product) else f"qty-{value}",
)
def test_refuses_quantities_beyond_stock(
    api: httpx.Client, product: Product, quantity: int
) -> None:
    response = api.post("/api/cart/items", json={"productId": product.id, "quantity": quantity})
    assert response.status_code == 409
    assert response.json()["error"] == f"Only {product.stock} of {product.name} left in stock"


def test_a_failed_update_keeps_the_previous_quantity(api: httpx.Client) -> None:
    add_to_cart(api, HIKING_BOOTS.id, 2)
    response = api.patch(f"/api/cart/items/{HIKING_BOOTS.id}", json={"quantity": 10})
    assert response.status_code == 409
    assert api.get("/api/cart").json()["count"] == 2


@pytest.mark.parametrize("quantity", [0, -1, 1.5, "two"])
def test_rejects_invalid_quantities(api: httpx.Client, quantity: object) -> None:
    response = api.post("/api/cart/items", json={"productId": HEADLAMP.id, "quantity": quantity})
    assert response.status_code == 400


class TestCsvImport:
    def test_imports_rows(self, api: httpx.Client) -> None:
        csv = f"sku,quantity\n{BOTTLE.sku},2\n{HEADLAMP.sku},1\n"
        body = api.post("/api/cart/import", json={"csv": csv}).json()
        assert body["imported"] == 2
        assert body["cart"]["count"] == 3

    @pytest.mark.parametrize(
        ("csv", "error"),
        [
            pytest.param(
                "product,qty\nACM-1010,1", "CSV header must be: sku,quantity", id="bad-header"
            ),
            pytest.param("sku,quantity\nACM-9999,1", "Unknown SKU: ACM-9999", id="unknown-sku"),
        ],
    )
    def test_rejects_bad_files(self, api: httpx.Client, csv: str, error: str) -> None:
        response = api.post("/api/cart/import", json={"csv": csv})
        assert response.status_code == 422
        assert response.json()["error"] == error

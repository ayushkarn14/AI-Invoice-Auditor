import pytest
from fastapi.testclient import TestClient

from database import init_db
from mock_erp_server import app


@pytest.fixture(scope="module", autouse=True)
def seed_database():
    init_db()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": True}


def test_search_vendor(client):
    response = client.get("/vendor/search", params={"name": "Global"})

    assert response.status_code == 200
    assert response.json()["vendor_id"] == "VEND-001"
    assert response.json()["vendor_name"] == "Global Logistics Ltd"


def test_search_vendor_not_found(client):
    response = client.get("/vendor/search", params={"name": "Unknown Vendor"})

    assert response.status_code == 404
    assert response.json()["detail"] == "Vendor not found: Unknown Vendor"


def test_get_vendor(client):
    response = client.get("/vendor/VEND-004")

    assert response.status_code == 200
    assert response.json()["vendor_name"] == "HafenLogistik GmbH"
    assert response.json()["currency"] == "EUR"


def test_get_vendor_not_found(client):
    response = client.get("/vendor/MISSING")

    assert response.status_code == 404


def test_get_purchase_order(client):
    response = client.get("/po/PO-1001")

    assert response.status_code == 200
    data = response.json()
    assert data["po_number"] == "PO-1001"
    assert data["vendor_id"] == "VEND-001"
    assert data["currency"] == "USD"
    assert len(data["line_items"]) == 3


def test_get_purchase_order_not_found(client):
    response = client.get("/po/PO-MISSING")

    assert response.status_code == 404


def test_get_sku(client):
    response = client.get("/sku/SKU-101")

    assert response.status_code == 200
    assert response.json()["description"] == "Container Seals"


def test_get_sku_not_found(client):
    response = client.get("/sku/SKU-MISSING")

    assert response.status_code == 404


def test_get_skus(client):
    response = client.get("/skus", params={"codes": "SKU-001,SKU-002"})

    assert response.status_code == 200
    codes = {item["sku"] for item in response.json()}
    assert codes == {"SKU-001", "SKU-002"}


def test_get_skus_empty_or_unknown(client):
    missing = client.get("/skus", params={"codes": "UNKNOWN"})
    assert missing.status_code == 200
    assert missing.json() == []


def test_plural_aliases(client):
    vendor_list = client.get("/vendors")
    vendor_search = client.get("/vendors/search", params={"name": "Ocean"})
    vendor = client.get("/vendors/VEND-002")
    purchase_order = client.get("/purchase-orders/PO-1002")

    assert vendor_list.status_code == 200
    assert len(vendor_list.json()) == 6
    assert vendor_search.status_code == 200
    assert vendor.status_code == 200
    assert purchase_order.status_code == 200

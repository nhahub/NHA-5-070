
import pytest

from souqsmart.tools.compare_tool import compare_products


def test_compare_samsung_and_oppo():
    results = compare_products(["PHN-033", "PHN-025"])

    assert len(results) == 2

    result_ids = {
        item["canonical_product_id"]
        for item in results
    }

    assert result_ids == {"PHN-033", "PHN-025"}

    # Technical comparison remains available without eligible prices.
    for item in results:
        assert item["price"] is None
        assert item["price_status"] == "No current eligible offer"


def test_compare_requires_two_products():
    with pytest.raises(ValueError):
        compare_products(["PHN-033"])


def test_compare_rejects_duplicate_ids():
    with pytest.raises(ValueError):
        compare_products(["PHN-033", "PHN-033"])


def test_compare_allows_unverified_products_without_commercial_data():
    results = compare_products(["PHN-001", "PHN-033"])

    assert len(results) == 2

    for item in results:
        assert item["price"] is None
        assert item["price_status"] == "No current eligible offer"


def test_compare_live_discovery_products(monkeypatch):
    from souqsmart.data.discovery_registry import register_discovered_product
    from souqsmart.tools import compare_tool

    products = [
        {
            "product_id": "LIVE-AAA", "canonical_product_id": None,
            "name": "Samsung A17 4GB RAM 128GB", "ram_gb": 4,
            "storage_gb": 128, "network": "4G", "price": None,
            "market_price_discovery": [{"store": "Store A", "price": 12000, "url": "https://example.com/a"}],
        },
        {
            "product_id": "LIVE-BBB", "canonical_product_id": None,
            "name": "Samsung A17 8GB RAM 256GB", "ram_gb": 8,
            "storage_gb": 256, "network": "5G", "price": None,
            "market_price_discovery": [{"store": "Store B", "price": 15000, "url": "https://example.com/b"}],
        },
    ]
    for product in products:
        register_discovered_product(product["product_id"], product)

    rows = compare_tool.compare_products(["LIVE-AAA", "LIVE-BBB"])
    assert len(rows) == 2
    assert rows[0]["comparison_type"] == "unverified_retailer_discovery"
    assert rows[0]["comparison_price"] == 12000
    assert rows[0]["price"] is None
    assert rows[1]["ram_gb"] == 8


def test_compare_mixed_live_discovery_and_catalog_product(monkeypatch, recommendation_data):
    from souqsmart.data.discovery_registry import register_discovered_product
    from souqsmart.tools import compare_tool

    live = {
        "product_id": "LIVE-MIXED-01",
        "canonical_product_id": None,
        "name": "Samsung Galaxy A17 8GB RAM 256GB",
        "ram_gb": 8,
        "storage_gb": 256,
        "network": "4G",
        "price": None,
        "market_price_discovery": [{
            "store": "Live Store", "price": 12500,
            "url": "https://example.com/live-a17",
        }],
    }
    register_discovered_product(live["product_id"], live)
    catalog = recommendation_data.copy()
    catalog["category"] = "Smartphone"
    monkeypatch.setattr(compare_tool, "load_recommendation_data", lambda: catalog.copy())
    monkeypatch.setattr(compare_tool, "search_free_retail_prices", lambda query: {
        "listings": [], "sources": [], "provider": "test", "price_status": "no_direct_listings"
    })

    rows = compare_tool.compare_products(["LIVE-MIXED-01", "PHN-033"])

    assert [row["comparison_type"] for row in rows] == [
        "unverified_retailer_discovery", "catalog_product"
    ]
    assert rows[0]["comparison_price"] == 12500
    assert rows[0]["price"] is None
    assert rows[1]["canonical_product_id"] == "PHN-033"
    assert rows[1]["price"] == 13099

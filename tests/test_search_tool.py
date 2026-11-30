
import pandas as pd
import pytest

from souqsmart.tools import search_tool


@pytest.fixture
def eligible_offers(monkeypatch):
    now = pd.Timestamp.now(tz="UTC")

    offers = pd.DataFrame(
        [
            {
                "canonical_product_id": "PHN-TEST-01",
                "name": "Samsung Test Phone",
                "brand": "Samsung",
                "ram_gb": 8,
                "storage_gb": 256,
                "network": "5G",
                "price": 12000,
                "currency": "EGP",
                "normalized_store": "Store A",
                "source_url": "https://example.com/phone-a",
                "final_verification_status": "verified",
                "price_checked_at": now - pd.Timedelta(hours=1),
                "availability": "available",
            },
            {
                "canonical_product_id": "PHN-TEST-02",
                "name": "Xiaomi Test Phone",
                "brand": "Xiaomi",
                "ram_gb": 12,
                "storage_gb": 256,
                "network": "5G",
                "price": 15000,
                "currency": "EGP",
                "normalized_store": "Store B",
                "source_url": "https://example.com/phone-b",
                "final_verification_status": "verified",
                "price_checked_at": now - pd.Timedelta(hours=2),
                "availability": "available",
            },
            {
                "canonical_product_id": "PHN-TEST-03",
                "name": "OPPO Test Phone",
                "brand": "OPPO",
                "ram_gb": 6,
                "storage_gb": 128,
                "network": "4G",
                "price": 9000,
                "currency": "EGP",
                "normalized_store": "Store C",
                "source_url": "https://example.com/phone-c",
                "final_verification_status": "verified",
                "price_checked_at": now - pd.Timedelta(hours=3),
                "availability": "available",
            },
        ]
    )

    monkeypatch.setattr(
        search_tool,
        "load_recommendation_data",
        lambda: offers.copy(),
    )


def test_search_products_returns_results(eligible_offers):
    results = search_tool.search_products(
        budget=17000,
        top_n=3,
    )

    assert isinstance(results, list)
    assert len(results) > 0
    assert len(results) <= 3

    for product in results:
        assert product["price"] <= 17000
        assert product["canonical_product_id"]


def test_search_products_respects_ram_requirement(eligible_offers):
    results = search_tool.search_products(
        budget=17000,
        min_ram_gb=8,
        top_n=3,
    )

    assert len(results) > 0

    for product in results:
        assert product["ram_gb"] >= 8


def test_search_products_returns_empty_when_no_match(eligible_offers):
    results = search_tool.search_products(
        budget=1,
        top_n=3,
    )

    assert results == []

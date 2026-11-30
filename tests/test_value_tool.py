
import pandas as pd
import pytest

from souqsmart.tools import value_tool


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
        value_tool,
        "load_recommendation_data",
        lambda: offers.copy(),
    )


def test_value_score_returns_ranked_products(eligible_offers):
    results = value_tool.calculate_value_score(
        budget=18000,
        top_n=5,
    )

    assert isinstance(results, list)
    assert len(results) > 0
    assert len(results) <= 5

    for item in results:
        assert item["price"] <= 18000
        assert item["value_score"] >= 0


def test_value_score_respects_budget(eligible_offers):
    results = value_tool.calculate_value_score(
        budget=14000,
        top_n=5,
    )

    assert all(item["price"] <= 14000 for item in results)


def test_value_score_rejects_invalid_budget():
    with pytest.raises(ValueError):
        value_tool.calculate_value_score(budget=0)


def test_value_score_rejects_invalid_top_n():
    with pytest.raises(ValueError):
        value_tool.calculate_value_score(
            budget=18000,
            top_n=0,
        )

"""Regression tests: unverified Waffari offers must never be used commercially."""

import pandas as pd
import pytest

from souqsmart.tools import compare_tool, search_tool, value_tool


@pytest.fixture
def mixed_catalog_and_waffari_offers(monkeypatch):
    """A cheap, fresh Waffari row must not override a verified catalog offer."""
    now = pd.Timestamp.now(tz="UTC")
    offers = pd.DataFrame(
        [
            {
                "canonical_product_id": "PHN-CAT-01",
                "name": "Samsung Catalog Phone",
                "brand": "Samsung",
                "category": "Smartphone",
                "ram_gb": 8,
                "storage_gb": 256,
                "network": "5G",
                "price": 12000,
                "currency": "EGP",
                "normalized_store": "Verified Store",
                "source_url": "https://example.com/catalog-phone",
                "price_checked_at": now - pd.Timedelta(hours=1),
                "availability": "available",
                "final_verification_status": "verified",
                "source": "catalog",
                "match_status": None,
            },
            {
                "canonical_product_id": "PHN-CAT-01",
                "name": "Samsung Catalog Phone",
                "brand": "Samsung",
                "category": "Smartphone",
                "ram_gb": 8,
                "storage_gb": 256,
                "network": "5G",
                "price": 5000,
                "currency": "EGP",
                "normalized_store": "Waffari Candidate Store",
                "source_url": "https://example.com/waffari-cheaper",
                "price_checked_at": now - pd.Timedelta(minutes=30),
                "availability": "available",
                "final_verification_status": "unverified",
                "source": "Waffari",
                "match_status": "MATCH_CANDIDATE",
            },
            {
                "canonical_product_id": "PHN-WAF-ONLY",
                "name": "Waffari-Only Phone",
                "brand": "Example",
                "category": "Smartphone",
                "ram_gb": 12,
                "storage_gb": 256,
                "network": "5G",
                "price": 7000,
                "currency": "EGP",
                "normalized_store": "Waffari Only Store",
                "source_url": "https://example.com/waffari-only",
                "price_checked_at": now - pd.Timedelta(minutes=20),
                "availability": "available",
                "final_verification_status": "unverified",
                "source": "Waffari",
                "match_status": "MATCH_CANDIDATE",
            },
        ]
    )

    monkeypatch.setattr(
        search_tool,
        "load_recommendation_data",
        lambda: offers.copy(),
    )
    monkeypatch.setattr(
        compare_tool,
        "load_recommendation_data",
        lambda: offers.copy(),
    )
    monkeypatch.setattr(
        value_tool,
        "load_recommendation_data",
        lambda: offers.copy(),
    )

    return offers


def test_search_never_uses_unverified_waffari_price(
    mixed_catalog_and_waffari_offers,
):
    results = search_tool.search_products(
        query="Samsung phone",
        budget=20000,
        top_n=5,
    )

    assert results
    assert {
        item["canonical_product_id"] for item in results
    } == {"PHN-CAT-01"}

    # The cheaper Waffari candidate must not replace the verified price.
    assert results[0]["price"] == 12000
    assert results[0]["normalized_store"] == "Verified Store"


def test_comparison_keeps_waffari_only_product_without_commercial_offer(
    mixed_catalog_and_waffari_offers,
):
    results = compare_tool.compare_products(
        ["PHN-CAT-01", "PHN-WAF-ONLY"]
    )
    by_id = {item["canonical_product_id"]: item for item in results}

    assert by_id["PHN-CAT-01"]["price"] == 12000
    assert (
        by_id["PHN-CAT-01"]["normalized_store"]
        == "Verified Store"
    )

    # Technical comparison is allowed, but Waffari's unverified price/store
    # must not appear as a commercial offer.
    assert by_id["PHN-WAF-ONLY"]["price"] is None
    assert by_id["PHN-WAF-ONLY"]["normalized_store"] is None
    assert (
        by_id["PHN-WAF-ONLY"]["price_status"]
        == "No current eligible offer"
    )


def test_value_ranking_excludes_all_unverified_waffari_rows(
    mixed_catalog_and_waffari_offers,
):
    results = value_tool.calculate_value_score(
        budget=20000,
        top_n=5,
    )

    assert results
    assert {
        item["canonical_product_id"] for item in results
    } == {"PHN-CAT-01"}
    assert results[0]["price"] == 12000
    assert results[0]["normalized_store"] == "Verified Store"


def test_best_eligible_offer_lookup_excludes_waffari_candidates(
    mixed_catalog_and_waffari_offers,
):
    best_offers = search_tool._get_best_eligible_offers()

    assert set(best_offers) == {"PHN-CAT-01"}
    assert best_offers["PHN-CAT-01"]["price"] == 12000
    assert best_offers["PHN-CAT-01"]["source"] == "catalog"

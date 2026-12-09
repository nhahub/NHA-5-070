
import pandas as pd
import pytest

from souqsmart.tools import search_tool


@pytest.fixture
def eligible_offers(monkeypatch):
    monkeypatch.setattr(
        search_tool,
        "search_free_retail_prices",
        lambda query: {"listings": [], "sources": [], "provider": "test", "price_status": "no_direct_listings"},
    )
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

@pytest.mark.parametrize(
    ("product", "expected"),
    [
        ({"price": 18000, "historical_price_offers": []}, "OVER_BUDGET"),
        ({"price": None, "historical_price_offers": [{"price": 22000}]}, "HISTORICAL_ABOVE_BUDGET"),
        ({"price": None, "historical_price_offers": [{"price": 14000}]}, "HISTORICAL_ONLY_UNVERIFIED"),
        ({"price": None, "historical_price_offers": []}, "UNVERIFIED_NO_PRICE"),
    ],
)
def test_semantic_fallback_classifies_budget_evidence(monkeypatch, product, expected):
    monkeypatch.setattr(
        search_tool, "search_free_retail_prices",
        lambda query: {"listings": [], "sources": [], "provider": "test", "price_status": "no_direct_listings"},
    )
    monkeypatch.setattr(search_tool, "_structured_search", lambda **kwargs: [])
    monkeypatch.setattr(search_tool, "_semantic_search", lambda **kwargs: [dict(product)])

    results = search_tool.search_products(
        query="8GB RAM 256GB phone",
        budget=15000,
        top_n=1,
    )

    assert len(results) == 1
    assert results[0]["search_mode"] == "semantic_fallback"
    assert results[0]["budget_compliance"] == expected
    assert results[0]["budget"] == 15000



def test_structured_search_applies_brand_from_query(eligible_offers):
    results = search_tool.search_products(
        query="Show me only Samsung options",
        budget=17000,
        top_n=5,
    )

    assert results
    assert {product["brand"] for product in results} == {"Samsung"}
    assert all(product["price"] <= 17000 for product in results)


def test_structured_search_does_not_match_brand_substrings(eligible_offers):
    # "Sam" is not a catalog brand and must not accidentally match Samsung.
    results = search_tool.search_products(
        query="Sam smartphones",
        budget=17000,
        top_n=5,
    )

    assert results
    assert {product["brand"] for product in results} == {
        "Samsung", "Xiaomi", "OPPO"
    }


def test_live_retailer_search_is_independent_of_catalog(monkeypatch):
    monkeypatch.setattr(
        search_tool,
        "search_free_retail_prices",
        lambda query: {
            "provider": "test-provider",
            "price_status": "unverified_discovery",
            "sources": [],
            "listings": [{
                "store": "Test Store",
                "title": "Samsung Galaxy A17 4G 128GB 4GB RAM",
                "price": 12499,
                "currency": "EGP",
                "url": "https://example.com/a17",
                "commercial_status": "unverified_discovery",
            }],
        },
    )
    monkeypatch.setattr(
        search_tool, "load_recommendation_data",
        lambda: (_ for _ in ()).throw(AssertionError("Catalog must not be loaded")),
    )

    results = search_tool.search_products(query="Samsung Galaxy A17 4G", top_n=5)

    assert len(results) == 1
    item = results[0]
    assert item["search_mode"] == "live_retailer_discovery"
    assert item["canonical_product_id"] is None
    assert item["product_id"].startswith("LIVE-")
    assert item["ram_gb"] == 4
    assert item["storage_gb"] == 128
    assert item["network"] == "4G"
    assert item["price"] is None
    assert item["market_price_discovery"][0]["price"] == 12499
    assert item["budget_compliance"] == "UNVERIFIED_DISCOVERY"


def test_live_retailer_search_rejects_unknown_mandatory_specs(monkeypatch):
    monkeypatch.setattr(
        search_tool,
        "search_free_retail_prices",
        lambda query: {
            "provider": "test-provider", "price_status": "unverified_discovery", "sources": [],
            "listings": [{
                "store": "Test Store", "title": "Samsung Galaxy A17 4G", "price": 10000,
                "url": "https://example.com/a17",
            }],
        },
    )
    monkeypatch.setattr(search_tool, "_semantic_search", lambda **kwargs: [])
    results = search_tool.search_products(
        query="Samsung Galaxy A17 4G", min_ram_gb=8, top_n=5
    )
    assert results == []


def test_exact_named_product_does_not_fall_back_to_unrelated_catalog(monkeypatch):
    monkeypatch.setattr(
        search_tool, "search_free_retail_prices",
        lambda query: {"listings": [], "sources": [], "provider": "test", "price_status": "no_direct_listings"},
    )
    monkeypatch.setattr(
        search_tool, "load_recommendation_data",
        lambda: (_ for _ in ()).throw(AssertionError("Exact product search must not fall back to catalog")),
    )
    results = search_tool.search_products(
        query="Xiaomi Redmi Note 14 4G 256GB 8GB RAM", top_n=5
    )
    assert results == []


def test_exact_named_product_filters_unrelated_live_listings(monkeypatch):
    monkeypatch.setattr(
        search_tool, "search_free_retail_prices",
        lambda query: {
            "provider": "test", "price_status": "unverified_discovery", "sources": [],
            "listings": [
                {"store": "Wrong Store", "title": "realme C85 4G 256GB 8GB RAM", "price": 9000, "url": "https://example.com/realme"},
                {"store": "Right Store", "title": "Xiaomi Redmi Note 14 4G 256GB 8GB RAM", "price": 12000, "url": "https://example.com/redmi"},
            ],
        },
    )
    results = search_tool.search_products(
        query="Xiaomi Redmi Note 14 4G 256GB 8GB RAM", top_n=5
    )
    assert len(results) == 1
    assert "Redmi Note 14" in results[0]["name"]


def test_exact_model_match_rejects_pro_variant():
    assert not search_tool._listing_matches_explicit_model(
        "Find Xiaomi Redmi Note 14 4G 256GB 8GB RAM",
        "Xiaomi Redmi Note 14 Pro 4G Ocean Blue (8GB RAM / 256GB, Global Version)",
    )


def test_exact_model_match_accepts_base_variant():
    assert search_tool._listing_matches_explicit_model(
        "Find Xiaomi Redmi Note 14 4G 256GB 8GB RAM",
        "Xiaomi Redmi Note 14 4G (8GB RAM / 256GB)",
    )


def test_exact_model_match_rejects_other_model_number():
    assert not search_tool._listing_matches_explicit_model(
        "Samsung Galaxy A17 4G",
        "Samsung Galaxy A18 4G 8GB RAM 256GB",
    )


def test_live_washing_machine_discovery_uses_washer_specifications(monkeypatch):
    monkeypatch.setattr(
        search_tool,
        "search_free_retail_prices",
        lambda query: {
            "provider": "test-provider",
            "price_status": "unverified_discovery",
            "sources": [],
            "listings": [{
                "store": "Noon",
                "title": "Toshiba Front Load Washing Machine 9 kg with 6 kg Drying TWD-BM100GF4EG(MK)",
                "price": 27787,
                "currency": "EGP",
                "url": "https://example.com/toshiba-washer",
            }],
        },
    )
    results = search_tool.search_products(query="Toshiba washing machine 9 kg", top_n=5)

    assert len(results) == 1
    item = results[0]
    assert item["category"] == "washing_machine"
    assert item["capacity_kg"] == 9
    assert item["dryer_capacity_kg"] == 6
    assert item["loading_type"] == "Front load"
    assert item["ram_gb"] is None
    assert item["storage_gb"] is None
    assert item["network"] is None
    assert item["price"] is None
    assert item["market_price_discovery"][0]["price"] == 27787


def test_live_top_load_washer_does_not_infer_dryer_capacity(monkeypatch):
    monkeypatch.setattr(
        search_tool,
        "search_free_retail_prices",
        lambda query: {
            "provider": "test-provider",
            "price_status": "unverified_discovery",
            "sources": [],
            "listings": [{
                "store": "Noon",
                "title": "Toshiba Top Load Washing Machine 9 KG Grey AW-J900DUPEG-MK",
                "price": 15263,
                "currency": "EGP",
                "url": "https://example.com/toshiba-top-load",
            }],
        },
    )
    results = search_tool.search_products(query="Toshiba washing machine 9 kg", top_n=5)

    assert len(results) == 1
    item = results[0]
    assert item["category"] == "washing_machine"
    assert item["capacity_kg"] == 9
    assert item["dryer_capacity_kg"] is None
    assert item["loading_type"] == "Top load"

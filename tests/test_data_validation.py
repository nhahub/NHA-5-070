from datetime import datetime, timezone
from decimal import Decimal

import pytest

from souqsmart.data.schema import Product, ProductOffer
from souqsmart.data.validation import classify_source_url, audit_catalog


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://www.priceteq.com/eg/phones",
            {
                "source_type": "aggregator_listing_page",
                "url_status": "not_product_specific",
            },
        ),
        (
            "https://www.priceteq.com/eg/phones/",
            {
                "source_type": "aggregator_listing_page",
                "url_status": "not_product_specific",
            },
        ),
        (
            "https://www.kolasaar.com/eg/en/phones/samsung-galaxy",
            {
                "source_type": "aggregator_product_page",
                "url_status": "product_page_requires_offer_check",
            },
        ),
        (
            "https://example.com/product",
            {
                "source_type": "unknown_source",
                "url_status": "requires_manual_review",
            },
        ),
    ],
)
def test_classify_source_url(url, expected):
    assert classify_source_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://fakepriceteq.com/eg/phones",
        "https://fakekolasaar.com/eg/en/phones/samsung",
    ],
)
def test_rejects_lookalike_domains(url):
    result = classify_source_url(url)

    assert result["source_type"] == "unknown_source"
    assert result["url_status"] == "requires_manual_review"


def test_classify_source_url_with_query_parameters():
    result = classify_source_url(
        "https://www.priceteq.com/eg/phones?brand=samsung"
    )

    assert result["source_type"] == "aggregator_listing_page"


def test_audit_catalog_with_multiple_offers():
    product = Product(
        product_id="TEST-001",
        name="Test Smartphone",
        brand="Test Brand",
        category="smartphones",
        description="Test product",
        offers=[
            ProductOffer(
                store="Store A",
                price=Decimal("15000"),
                source_url="https://www.priceteq.com/eg/phones",
                price_checked_at=datetime.now(timezone.utc),
            ),
            ProductOffer(
                store="Store B",
                price=Decimal("14500"),
                source_url="https://www.kolasaar.com/eg/en/phones/test",
                price_checked_at=datetime.now(timezone.utc),
            ),
        ],
    )

    results = audit_catalog([product])

    assert len(results) == 2
    assert results[0]["product_id"] == "TEST-001"
    assert results[0]["store"] == "Store A"
    assert results[0]["price"] == 15000.0
    assert results[0]["source_type"] == "aggregator_listing_page"
    assert results[1]["store"] == "Store B"
    assert results[1]["source_type"] == "aggregator_product_page"


def test_audit_catalog_product_without_offers():
    product = Product(
        product_id="TEST-002",
        name="Product Without Offers",
        brand="Test Brand",
        category="smartphones",
        description="Test product",
    )

    assert audit_catalog([product]) == []


def test_audit_catalog_empty_list():
    assert audit_catalog([]) == []

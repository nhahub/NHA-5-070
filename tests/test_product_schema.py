
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from souqsmart.data.schema import Product, ProductOffer


def test_valid_product_with_multiple_offers():
    product = Product(
        product_id="TEST-001",
        name="Test Smartphone",
        brand="Test Brand",
        category="smartphones",
        description="Test product",
        specifications={
            "processor": "Test Processor",
            "ram_gb": 8,
            "storage_gb": 256,
        },
        offers=[
            ProductOffer(
                store="Store A",
                price=Decimal("15000.00"),
                source_url="https://example.com/product-a",
                price_checked_at=datetime.now(timezone.utc),
                availability="available",
            ),
            ProductOffer(
                store="Store B",
                price=Decimal("14500.00"),
                source_url="https://example.com/product-b",
                price_checked_at=datetime.now(timezone.utc),
                availability="available",
            ),
        ],
    )

    assert len(product.offers) == 2
    assert product.offers[0].price == Decimal("15000.00")
    assert product.offers[1].price == Decimal("14500.00")


def test_reject_zero_offer_price():
    with pytest.raises(ValidationError):
        ProductOffer(
            store="Store A",
            price=Decimal("0"),
            source_url="https://example.com/product",
            price_checked_at=datetime.now(timezone.utc),
        )


def test_product_without_offers():
    product = Product(
        product_id="TEST-003",
        name="Test Smartphone",
        brand="Test Brand",
        category="smartphones",
        description="Product without available offers",
    )

    assert product.offers == []

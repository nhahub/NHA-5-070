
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

import json

import numpy as np
import pandas as pd
import pytest

from souqsmart.retrieval import document_builder as builder


def make_offers():
    return pd.DataFrame([
        {
            "name": "Samsung Galaxy Test",
            "brand": "Samsung",
            "category": "smartphones",
            "description": "Test smartphone",
            "ram_gb": 8,
            "storage_gb": 256,
            "network": "5G",
            "price": 15000,
            "final_verification_status": "verified",
        },
        {
            "name": "Samsung Galaxy Test",
            "brand": "Samsung",
            "category": "smartphones",
            "description": "Test smartphone",
            "ram_gb": 8,
            "storage_gb": 256,
            "network": "5G",
            "price": 14000,
            "final_verification_status": "pending",
        },
        {
            "name": "Samsung Galaxy Test",
            "brand": "Samsung",
            "category": "smartphones",
            "description": "Test smartphone",
            "ram_gb": 8,
            "storage_gb": 256,
            "network": "5G",
            "price": 15500,
            "final_verification_status": "verified",
        },
    ])


def test_clean_value_handles_none_and_nan():
    assert builder.clean_value(None) is None
    assert builder.clean_value(np.nan) is None


def test_clean_value_preserves_normal_values():
    assert builder.clean_value("Samsung") == "Samsung"
    assert builder.clean_value(8) == 8


def test_clean_value_handles_pandas_na():
    assert builder.clean_value(pd.NA) is None


def test_build_product_document_creates_expected_text():
    document = builder.build_product_document(
        "PHN-TEST",
        make_offers(),
    )

    assert document["document_id"] == "product::PHN-TEST"

    text = document["text"]

    assert "Product: Samsung Galaxy Test" in text
    assert "Brand: Samsung" in text
    assert "RAM: 8 GB" in text
    assert "Storage: 256 GB" in text
    assert "Network: 5G" in text


def test_build_product_document_keeps_prices_out_of_text():
    document = builder.build_product_document(
        "PHN-TEST",
        make_offers(),
    )

    assert "15000" not in document["text"]
    assert "14000" not in document["text"]
    assert "15500" not in document["text"]


def test_build_product_document_uses_verified_prices_only():
    document = builder.build_product_document(
        "PHN-TEST",
        make_offers(),
    )

    metadata = document["metadata"]

    assert metadata["verified_offer_count"] == 2
    assert metadata["has_verified_price"] is True
    assert metadata["min_verified_price_egp"] == 15000.0
    assert metadata["max_verified_price_egp"] == 15500.0


def test_build_product_document_without_verified_prices():
    offers = make_offers()
    offers["final_verification_status"] = "pending"

    document = builder.build_product_document(
        "PHN-TEST",
        offers,
    )

    metadata = document["metadata"]

    assert metadata["verified_offer_count"] == 0
    assert metadata["has_verified_price"] is False
    assert "min_verified_price_egp" not in metadata
    assert "max_verified_price_egp" not in metadata


def test_build_product_documents_groups_by_canonical_id(monkeypatch):
    offers = make_offers()
    offers["canonical_product_id"] = "PHN-TEST"

    second_product = offers.iloc[[0]].copy()
    second_product["canonical_product_id"] = "PHN-OTHER"
    second_product["name"] = "Another Smartphone"

    offers = pd.concat(
        [offers, second_product],
        ignore_index=True,
    )

    monkeypatch.setattr(
        builder,
        "load_recommendation_data",
        lambda: offers,
    )

    documents = builder.build_product_documents()

    assert len(documents) == 2
    assert [d["metadata"]["canonical_product_id"] for d in documents] == [
        "PHN-OTHER",
        "PHN-TEST",
    ]


def test_build_product_documents_rejects_empty_catalog(monkeypatch):
    monkeypatch.setattr(
        builder,
        "load_recommendation_data",
        lambda: pd.DataFrame(),
    )

    with pytest.raises(ValueError, match="no offers"):
        builder.build_product_documents()


def test_build_product_documents_rejects_missing_columns(monkeypatch):
    monkeypatch.setattr(
        builder,
        "load_recommendation_data",
        lambda: pd.DataFrame({"name": ["Test"]}),
    )

    with pytest.raises(ValueError, match="Missing required columns"):
        builder.build_product_documents()


def test_save_product_documents_creates_valid_jsonl(tmp_path):
    documents = [
        {
            "document_id": "product::PHN-TEST",
            "text": "Test smartphone",
            "metadata": {
                "canonical_product_id": "PHN-TEST",
            },
        },
        {
            "document_id": "product::PHN-OTHER",
            "text": "Another smartphone",
            "metadata": {
                "canonical_product_id": "PHN-OTHER",
            },
        },
    ]

    output_path = tmp_path / "products.jsonl"

    builder.save_product_documents(
        documents,
        output_path,
    )

    assert output_path.exists()

    lines = output_path.read_text(encoding="utf-8").splitlines()
    loaded = [json.loads(line) for line in lines]

    assert len(loaded) == 2
    assert loaded[0]["document_id"] == "product::PHN-TEST"
    assert loaded[1]["document_id"] == "product::PHN-OTHER"

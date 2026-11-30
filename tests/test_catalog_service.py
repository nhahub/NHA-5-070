
import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.recommendation.scoring import recommend_products

def test_catalog_service_loads_expected_data():
    df = load_recommendation_data()

    assert len(df) == 50
    assert df["canonical_product_id"].nunique() == 44

    assert (
        df["final_verification_status"] == "verified"
    ).sum() == 6

def test_recommendations_use_verified_catalog_offers():
    now = pd.Timestamp.now(tz="UTC")

    offers = pd.DataFrame([
        {
            "canonical_product_id": "PHN-TEST-01",
            "name": "Test Phone A",
            "brand": "Samsung",
            "ram_gb": 8,
            "storage_gb": 256,
            "network": "5G",
            "price": 12000,
            "normalized_store": "Store A",
            "final_verification_status": "verified",
            "price_checked_at": now - pd.Timedelta(hours=1),
            "availability": "available",
        },
        {
            "canonical_product_id": "PHN-TEST-02",
            "name": "Test Phone B",
            "brand": "Xiaomi",
            "ram_gb": 12,
            "storage_gb": 256,
            "network": "5G",
            "price": 15000,
            "normalized_store": "Store B",
            "final_verification_status": "verified",
            "price_checked_at": now - pd.Timedelta(hours=2),
            "availability": "available",
        },
        {
            "canonical_product_id": "PHN-TEST-03",
            "name": "Test Phone C",
            "brand": "OPPO",
            "ram_gb": 6,
            "storage_gb": 128,
            "network": "4G",
            "price": 9000,
            "normalized_store": "Store C",
            "final_verification_status": "verified",
            "price_checked_at": now - pd.Timedelta(hours=3),
            "availability": "available",
        },
    ])

    recommendations = recommend_products(
        offers=offers,
        budget=17000,
        top_n=3,
    )

    assert not recommendations.empty
    assert len(recommendations) <= 3
    assert (recommendations["price"] <= 17000).all()
    assert recommendations["canonical_product_id"].nunique() == len(
        recommendations
    )
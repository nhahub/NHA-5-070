
from datetime import datetime, timezone

import pandas as pd
import pytest


@pytest.fixture
def recommendation_data():
    checked_at = datetime.now(timezone.utc).isoformat()

    return pd.DataFrame([
        {
            "canonical_product_id": "PHN-033",
            "name": "Samsung Galaxy A07",
            "brand": "Samsung",
            "ram_gb": 8,
            "storage_gb": 256,
            "network": "4G",
            "price": 13099,
            "normalized_store": "Jumia",
            "final_verification_status": "verified",
            "price_checked_at": checked_at,
            "availability": "available",
        },
        {
            "canonical_product_id": "PHN-032",
            "name": "Xiaomi Redmi 17",
            "brand": "Xiaomi",
            "ram_gb": 4,
            "storage_gb": 256,
            "network": "5G",
            "price": 12999,
            "normalized_store": "Jumia",
            "final_verification_status": "verified",
            "price_checked_at": checked_at,
            "availability": "available",
        },
        {
            "canonical_product_id": "PHN-999",
            "name": "Test Phone",
            "brand": "Test",
            "ram_gb": 12,
            "storage_gb": 512,
            "network": "5G",
            "price": 10000,
            "normalized_store": "Test Store",
            "final_verification_status": "pending",
            "price_checked_at": checked_at,
            "availability": "available",
        },
    ])

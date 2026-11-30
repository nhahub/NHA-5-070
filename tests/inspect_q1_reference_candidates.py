
from souqsmart.data.catalog_service import load_recommendation_data

import pandas as pd


def main():
    df = load_recommendation_data()

    required_columns = [
        "canonical_product_id",
        "name",
        "ram_gb",
        "storage_gb",
        "network",
    ]

    missing = [col for col in required_columns if col not in df.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")

    products = (
        df[required_columns]
        .drop_duplicates(subset="canonical_product_id")
        .copy()
    )

    eligible = products[
        (pd.to_numeric(products["ram_gb"], errors="coerce") >= 8)
        & (pd.to_numeric(products["storage_gb"], errors="coerce") >= 256)
        & (products["network"].astype(str).str.strip().str.upper() == "5G")
    ].copy()

    eligible = eligible.sort_values(
        ["ram_gb", "storage_gb", "name"],
        ascending=[False, False, True],
    )

    print("\nQ1 — ELIGIBLE PRODUCTS")
    print("Criteria: RAM >= 8GB, Storage >= 256GB, Network = 5G")
    print(f"\nEligible products: {len(eligible)}\n")

    print(
        eligible.to_string(index=False)
    )


if __name__ == "__main__":
    main()

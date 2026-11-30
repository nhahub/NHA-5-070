
import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data


def main():
    df = load_recommendation_data()

    columns = [
        "canonical_product_id",
        "name",
        "ram_gb",
        "storage_gb",
        "network",
    ]

    products = (
        df[columns]
        .drop_duplicates(subset="canonical_product_id")
        .copy()
    )

    products["ram_gb"] = pd.to_numeric(
        products["ram_gb"], errors="coerce"
    )
    products["storage_gb"] = pd.to_numeric(
        products["storage_gb"], errors="coerce"
    )
    products["network"] = (
        products["network"]
        .astype("string")
        .str.strip()
        .str.upper()
    )

    eligible = products[
        (products["ram_gb"] >= 8)
        & (products["storage_gb"] >= 256)
    ].copy()

    eligible = eligible.sort_values(
        ["ram_gb", "network", "name"],
        ascending=[False, True, True]
    )

    print("\nQ5 — ELIGIBLE PRODUCTS")
    print("=" * 65)
    print("Criteria: RAM >= 8GB, Storage >= 256GB")
    print(f"\nEligible products: {len(eligible)}\n")
    print(eligible.to_string(index=False))

    print("\nRAM DISTRIBUTION")
    print(eligible["ram_gb"].value_counts().sort_index(ascending=False))

    print("\nNETWORK DISTRIBUTION")
    print(eligible["network"].value_counts(dropna=False))


if __name__ == "__main__":
    main()

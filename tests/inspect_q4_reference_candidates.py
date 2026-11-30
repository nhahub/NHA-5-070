
import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data


def main():
    df = load_recommendation_data()

    required_columns = [
        "canonical_product_id",
        "name",
        "ram_gb",
        "storage_gb",
        "network",
    ]

    missing_columns = [
        column
        for column in required_columns
        if column not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Missing catalog columns: {missing_columns}"
        )

    products = (
        df[required_columns]
        .drop_duplicates(
            subset="canonical_product_id"
        )
        .copy()
    )

    products["ram_gb"] = pd.to_numeric(
        products["ram_gb"],
        errors="coerce"
    )

    products["storage_gb"] = pd.to_numeric(
        products["storage_gb"],
        errors="coerce"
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
        & (products["network"] == "5G")
    ].copy()

    eligible = eligible.sort_values(
        by=["ram_gb", "storage_gb", "name"],
        ascending=[False, False, True]
    )

    print("\nQ4 — ELIGIBLE PRODUCTS")
    print("=" * 65)
    print(
        "Criteria: RAM >= 8GB, "
        "Storage >= 256GB, Network = 5G"
    )

    print(f"\nEligible products: {len(eligible)}\n")

    print(
        eligible.to_string(index=False)
    )

    print("\nRAM DISTRIBUTION")
    print(
        eligible["ram_gb"]
        .value_counts()
        .sort_index(ascending=False)
        .to_string()
    )

    print("\nSTORAGE DISTRIBUTION")
    print(
        eligible["storage_gb"]
        .value_counts()
        .sort_index(ascending=False)
        .to_string()
    )


if __name__ == "__main__":
    main()

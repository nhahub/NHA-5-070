
import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data


def main():
    df = load_recommendation_data()

    products = (
        df[
            [
                "canonical_product_id",
                "name",
                "ram_gb",
                "storage_gb",
                "network",
            ]
        ]
        .drop_duplicates(subset="canonical_product_id")
        .copy()
    )

    products["ram_gb"] = pd.to_numeric(
        products["ram_gb"], errors="coerce"
    )
    products["storage_gb"] = pd.to_numeric(
        products["storage_gb"], errors="coerce"
    )

    eligible = products[
        (products["ram_gb"] >= 8)
        & (products["storage_gb"] >= 128)
        & (
            products["network"].astype(str).str.strip().str.upper()
            == "5G"
        )
    ].sort_values(
        ["ram_gb", "storage_gb", "name"],
        ascending=[False, False, True],
    )

    print("\nQ3 — ELIGIBLE PRODUCTS")
    print("Criteria: RAM >= 8GB, Storage >= 128GB, Network = 5G")
    print(f"\nEligible products: {len(eligible)}\n")
    print(eligible.to_string(index=False))


if __name__ == "__main__":
    main()

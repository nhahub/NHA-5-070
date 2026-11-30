
import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data

catalog = load_recommendation_data()

products = (
    catalog
    .drop_duplicates(subset="canonical_product_id")
    .copy()
)

products["ram_gb"] = pd.to_numeric(
    products["ram_gb"],
    errors="coerce",
)

print("\nRAM DISTRIBUTION")
print(
    products["ram_gb"]
    .value_counts(dropna=False)
    .sort_index()
    .to_string()
)

print("\nTHRESHOLD COUNTS")

for threshold in [8, 12, 16]:
    count = (products["ram_gb"] >= threshold).sum()

    print(
        f"RAM >= {threshold} GB: "
        f"{count} products"
    )

print("\nTOTAL UNIQUE PRODUCTS:", len(products))
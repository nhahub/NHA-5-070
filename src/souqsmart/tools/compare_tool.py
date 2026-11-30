
import math

import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.data.offer_quality import evaluate_offer_quality
from souqsmart.recommendation.scoring import add_value_scores


def compare_products(
    product_ids: list[str],
) -> list[dict]:
    """
    Compare selected canonical products using catalog data.

    Technical comparison remains available even when no eligible
    commercial offer exists. Commercial metrics require an eligible
    verified offer with a valid positive price.
    """

    if not product_ids:
        raise ValueError("At least one product ID is required.")

    if len(product_ids) < 2:
        raise ValueError("At least two products are required.")

    if len(product_ids) != len(set(product_ids)):
        raise ValueError("Duplicate product IDs are not allowed.")

    offers = load_recommendation_data()

    selected = offers[
        offers["canonical_product_id"].isin(product_ids)
    ].copy()

    found_ids = set(selected["canonical_product_id"])
    missing_ids = set(product_ids) - found_ids

    if missing_ids:
        raise ValueError(
            f"Products not found in catalog: {sorted(missing_ids)}"
        )

    product_columns = [
        "canonical_product_id",
        "name",
        "brand",
        "category",
        "ram_gb",
        "storage_gb",
        "network",
    ]

    products = (
        selected[product_columns]
        .drop_duplicates(subset=["canonical_product_id"])
        .copy()
    )

    # Apply the centralized verification, freshness and availability rules.
    evaluated = evaluate_offer_quality(selected)

    # A valid commercial price must be numeric, finite and positive.
    evaluated["price"] = pd.to_numeric(
        evaluated["price"],
        errors="coerce",
    )

    valid_price = (
        evaluated["price"].notna()
        & evaluated["price"].map(
            lambda value: math.isfinite(value) and value > 0
            if pd.notna(value)
            else False
        )
    )

    eligible_offers = evaluated[
        evaluated["eligible"] & valid_price
    ].copy()

    # Keep the cheapest eligible offer for each product.
    eligible_offers = (
        eligible_offers.sort_values("price")
        .drop_duplicates(
            subset=["canonical_product_id"],
            keep="first",
        )
        .copy()
    )

    if not eligible_offers.empty:
        eligible_offers = add_value_scores(eligible_offers)

        lowest_price = eligible_offers["price"].min()

        eligible_offers["price_difference_from_lowest"] = (
            eligible_offers["price"] - lowest_price
        )

        commercial_columns = [
            "canonical_product_id",
            "price",
            "normalized_store",
            "availability",
            "price_checked_at",
            "spec_score",
            "value_score",
            "price_difference_from_lowest",
        ]

        commercial = eligible_offers[commercial_columns].copy()

        result = products.merge(
            commercial,
            on="canonical_product_id",
            how="left",
            validate="one_to_one",
        )

    else:
        result = products.copy()

        for column in [
            "price",
            "normalized_store",
            "availability",
            "price_checked_at",
            "spec_score",
            "value_score",
            "price_difference_from_lowest",
        ]:
            result[column] = None

    # NaN and invalid prices must never be reported as available.
    result["price_status"] = result["price"].apply(
        lambda price: (
            "Verified offer available"
            if pd.notna(price)
            and math.isfinite(float(price))
            and float(price) > 0
            else "No current eligible offer"
        )
    )

    result["_order"] = result["canonical_product_id"].map(
        {
            product_id: index
            for index, product_id in enumerate(product_ids)
        }
    )

    result = result.sort_values("_order").drop(columns="_order")

    # Convert missing commercial values to JSON-safe None. A left merge
    # produces NaN for products that have no eligible verified offer.
    commercial_output_columns = [
        "price",
        "normalized_store",
        "availability",
        "price_checked_at",
        "spec_score",
        "value_score",
        "price_difference_from_lowest",
    ]
    for column in commercial_output_columns:
        if column in result.columns:
            result[column] = result[column].astype(object).where(
                pd.notna(result[column]), None
            )

    return result.to_dict(orient="records")

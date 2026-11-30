
from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.data.offer_quality import evaluate_offer_quality
from souqsmart.recommendation.scoring import add_value_scores


def calculate_value_score(
    budget: float,
    top_n: int = 5,
) -> list[dict]:
    """
    Rank eligible products within a budget by value for money.

    Only offers accepted by evaluate_offer_quality are considered.
    """

    if budget <= 0:
        raise ValueError("Budget must be greater than zero.")

    if top_n < 1:
        raise ValueError("top_n must be at least 1.")

    offers = load_recommendation_data()

    if offers.empty:
        return []

    # Apply the shared offer-quality rules.
    evaluated = evaluate_offer_quality(offers)

    candidates = evaluated[
        evaluated["eligible"]
    ].copy()

    if candidates.empty:
        return []

    # Validate prices.
    candidates["price"] = (
        candidates["price"]
        .astype(float)
    )

    candidates = candidates[
        candidates["price"].notna()
        & (candidates["price"] > 0)
        & (candidates["price"] <= budget)
    ].copy()

    if candidates.empty:
        return []

    # Keep the cheapest eligible offer per product.
    candidates = (
        candidates.sort_values("price")
        .drop_duplicates(
            subset=["canonical_product_id"],
            keep="first",
        )
        .copy()
    )

    # Apply the shared recommendation scoring.
    candidates = add_value_scores(candidates)

    result_columns = [
        "canonical_product_id",
        "name",
        "brand",
        "price",
        "currency",
        "normalized_store",
        "ram_gb",
        "storage_gb",
        "network",
        "price_checked_at",
        "price_age_days",
        "freshness_status",
        "availability",
        "source_url",
        "spec_score",
        "value_score",
    ]

    available_columns = [
        column
        for column in result_columns
        if column in candidates.columns
    ]

    return (
        candidates[available_columns]
        .sort_values("value_score", ascending=False)
        .head(top_n)
        .to_dict(orient="records")
    )

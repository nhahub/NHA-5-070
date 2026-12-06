
import math

import pandas as pd

from souqsmart.data.offer_quality import evaluate_offer_quality


def add_value_scores(products: pd.DataFrame) -> pd.DataFrame:
    """
    Calculate specification and value scores for products.

    Weights:
    - RAM: 40%
    - Storage: 40%
    - Network: 20%

    Value score is relative to the supplied product group.
    """

    required_columns = {
        "ram_gb",
        "storage_gb",
        "network",
        "price",
    }

    missing_columns = required_columns - set(products.columns)

    if missing_columns:
        raise ValueError(
            f"Missing required columns: {sorted(missing_columns)}"
        )

    if products.empty:
        return products.copy()

    candidates = products.copy()

    candidates["price"] = pd.to_numeric(
        candidates["price"], errors="coerce"
    )

    candidates["ram_gb"] = pd.to_numeric(
        candidates["ram_gb"], errors="coerce"
    )

    candidates["storage_gb"] = pd.to_numeric(
        candidates["storage_gb"], errors="coerce"
    )

    candidates = candidates[
        candidates["price"].map(math.isfinite)
        & (candidates["price"] > 0)
    ].copy()

    if candidates.empty:
        return candidates

    candidates["ram_score"] = (
        candidates["ram_gb"].clip(upper=12).fillna(0)
        / 12 * 100
    )

    candidates["storage_score"] = (
        candidates["storage_gb"].clip(upper=512).fillna(0)
        / 512 * 100
    )

    candidates["network_score"] = (
        candidates["network"]
        .fillna("")
        .astype(str)
        .str.upper()
        .map({"5G": 100, "4G": 70})
        .fillna(0)
    )

    candidates["spec_score"] = (
        candidates["ram_score"] * 0.40
        + candidates["storage_score"] * 0.40
        + candidates["network_score"] * 0.20
    )

    candidates["value_index"] = (
        candidates["spec_score"] / candidates["price"]
    )

    max_value = candidates["value_index"].max()

    if max_value > 0:
        candidates["value_score"] = (
            candidates["value_index"] / max_value * 100
        )
    else:
        candidates["value_score"] = 0

    return candidates


def recommend_products(
    offers: pd.DataFrame,
    budget: float,
    top_n: int = 3,
    min_ram_gb: int | None = None,
    min_storage_gb: int | None = None,
    network: str | None = None,
    brand: str | None = None,
) -> pd.DataFrame:
    """
    Rank eligible product offers by value for money.

    Offer quality is evaluated before budget/specification filtering
    and value scoring. Aging offers remain eligible but must be
    reconfirmed before purchase.
    """

    if not math.isfinite(budget) or budget <= 0:
        raise ValueError("Budget must be greater than zero.")

    if top_n < 1:
        raise ValueError("top_n must be at least 1.")

    required_columns = {
        "canonical_product_id",
        "name",
        "brand",
        "ram_gb",
        "storage_gb",
        "network",
        "price",
        "normalized_store",
        "final_verification_status",
        "price_checked_at",
        "availability",
    }

    missing_columns = required_columns - set(offers.columns)

    if missing_columns:
        raise ValueError(
            f"Missing required columns: {sorted(missing_columns)}"
        )

    # 1. Evaluate offer quality
    candidates = evaluate_offer_quality(offers)

    candidates = candidates[
        candidates["eligible"]
    ].copy()

    if candidates.empty:
        return pd.DataFrame()

    # 2. Apply budget
    candidates["price"] = pd.to_numeric(
        candidates["price"], errors="coerce"
    )

    candidates = candidates[
        candidates["price"].map(math.isfinite)
        & (candidates["price"] > 0)
        & (candidates["price"] <= budget)
    ].copy()

    # 3. Apply an explicit brand constraint when supplied.
    if brand is not None:
        brand = str(brand).strip()
        if brand:
            candidates = candidates[
                candidates["brand"].fillna("").astype(str).str.strip().str.casefold()
                == brand.casefold()
            ].copy()

    # 4. Apply mandatory specifications
    if min_ram_gb is not None:
        candidates["ram_gb"] = pd.to_numeric(
            candidates["ram_gb"], errors="coerce"
        )
        candidates = candidates[
            candidates["ram_gb"] >= min_ram_gb
        ]

    if min_storage_gb is not None:
        candidates["storage_gb"] = pd.to_numeric(
            candidates["storage_gb"], errors="coerce"
        )
        candidates = candidates[
            candidates["storage_gb"] >= min_storage_gb
        ]

    if network is not None:
        candidates = candidates[
            candidates["network"]
            .fillna("")
            .astype(str)
            .str.upper() == network.upper()
        ]

    if candidates.empty:
        return pd.DataFrame()

    # 5. Select the cheapest eligible offer per canonical product
    candidates = (
        candidates.sort_values("price")
        .drop_duplicates(
            subset=["canonical_product_id"],
            keep="first",
        )
        .copy()
    )

    # 6. Apply the existing value-scoring model
    candidates = add_value_scores(candidates)

    candidates["budget_remaining"] = (
        budget - candidates["price"]
    )

    result_columns = [
        "canonical_product_id",
        "name",
        "brand",
        "ram_gb",
        "storage_gb",
        "network",
        "price",
        "normalized_store",
        "spec_score",
        "value_score",
        "budget_remaining",
        "price_checked_at",
        "price_age_days",
        "freshness_status",
        "availability",
        "exclusion_reasons",
    ]

    return (
        candidates[result_columns]
        .sort_values("value_score", ascending=False)
        .head(top_n)
        .reset_index(drop=True)
    )

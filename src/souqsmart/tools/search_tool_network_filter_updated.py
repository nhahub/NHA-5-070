
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.data.offer_quality import evaluate_offer_quality
from souqsmart.recommendation.scoring import recommend_products
from souqsmart.retrieval.retriever import retrieve_products
from souqsmart.retrieval.reranker import rerank_products


# --------------------------------------------------
# Shared Utilities
# --------------------------------------------------

def _infer_network_from_query(query: str | None) -> str | None:
    """Infer an explicit 4G/5G requirement from the customer's query.

    Returns a network only when exactly one network type is mentioned.
    If both 4G and 5G appear, no automatic filter is applied.
    """
    if not query:
        return None

    normalized = query.upper()
    mentioned = set()

    if re.search(r"(?<![A-Z0-9])4\s*G(?![A-Z0-9])", normalized):
        mentioned.add("4G")

    if re.search(r"(?<![A-Z0-9])5\s*G(?![A-Z0-9])", normalized):
        mentioned.add("5G")

    return next(iter(mentioned)) if len(mentioned) == 1 else None

def _to_records(data: pd.DataFrame) -> list[dict]:
    """Convert a DataFrame into JSON-safe records."""

    if data.empty:
        return []

    return json.loads(
        data.to_json(
            orient="records",
            date_format="iso",
        )
    )




# --------------------------------------------------
# Historical Kolasaar Snapshot (informational only)
# --------------------------------------------------

@lru_cache(maxsize=1)
def _load_historical_kolasaar_offers() -> pd.DataFrame:
    """Load confidently matched historical Kolasaar offers only."""
    project_root = Path(__file__).resolve().parents[3]
    csv_path = (
        project_root / "data" / "processed"
        / "souqsmart_kolasaar_matched_offers.csv"
    )
    if not csv_path.exists():
        return pd.DataFrame()

    data = pd.read_csv(csv_path)
    required = {
        "canonical_product_id", "store", "price", "currency",
        "source_updated_at", "product_reference_url",
        "match_status", "price_validity",
    }
    if not required.issubset(data.columns):
        return pd.DataFrame()

    data = data[
        data["match_status"].astype(str).str.upper().eq("AUTO_MATCH")
        & data["price_validity"].astype(str).str.upper().eq("HISTORICAL_ONLY")
    ].copy()
    data["price"] = pd.to_numeric(data["price"], errors="coerce")
    return data[data["price"].notna() & (data["price"] > 0)]


def _get_historical_offers(
    canonical_product_id: str,
    limit: int = 3,
) -> list[dict]:
    """Return lowest recorded historical prices, clearly labelled as stale."""
    data = _load_historical_kolasaar_offers()
    if data.empty:
        return []

    matches = data[
        data["canonical_product_id"].astype(str).eq(str(canonical_product_id))
    ].copy()
    if matches.empty:
        return []

    matches = (
        matches.sort_values(["price", "store"])
        .drop_duplicates(subset=["store"], keep="first")
        .head(limit)
    )

    offers = []
    for _, row in matches.iterrows():
        offers.append({
            "store": str(row["store"]),
            "price": float(row["price"]),
            "currency": str(row["currency"]),
            "source_updated_at": str(row["source_updated_at"]),
            "source_product_url": str(row["product_reference_url"]),
            "price_validity": "HISTORICAL_ONLY",
            "availability_at_snapshot": bool(row.get("availability", False)),
            "price_usage_note": (
                "Historical snapshot only. Not a current price and not valid "
                "for budget compliance or recommendation scoring."
            ),
        })
    return offers


def _attach_historical_context(
    result: dict,
    canonical_product_id: str | None,
) -> dict:
    """Attach historical context without populating the current price field."""
    historical = (
        _get_historical_offers(str(canonical_product_id))
        if canonical_product_id
        else []
    )
    result["historical_price_offers"] = historical
    result["historical_price_status"] = (
        "Historical reference only; not a current offer"
        if historical
        else "No matched historical price record"
    )
    result["historical_price_source_updated_at"] = (
        historical[0]["source_updated_at"] if historical else None
    )
    return result


# --------------------------------------------------
# Structured Product Search
# --------------------------------------------------

def _structured_search(
    budget: float,
    top_n: int,
    min_ram_gb: int | None,
    min_storage_gb: int | None,
    network: str | None,
) -> list[dict]:
    """
    Search products using structured catalog data.

    Applies:
    - Offer quality validation
    - Budget filtering
    - Mandatory specification filtering
    - Value-for-money ranking
    """

    offers = load_recommendation_data()

    recommendations = recommend_products(
        offers=offers,
        budget=budget,
        top_n=top_n,
        min_ram_gb=min_ram_gb,
        min_storage_gb=min_storage_gb,
        network=network,
    )

    return _to_records(recommendations)


# --------------------------------------------------
# Eligible Offer Lookup
# --------------------------------------------------

def _get_best_eligible_offers() -> dict[str, dict]:
    """
    Return the cheapest eligible offer per canonical product.

    Only offers accepted by evaluate_offer_quality are included.
    Aging offers remain eligible but require price reconfirmation.
    """

    offers = load_recommendation_data()

    if offers.empty:
        return {}

    evaluated = evaluate_offer_quality(offers)

    eligible = evaluated[
        evaluated["eligible"]
    ].copy()

    if eligible.empty:
        return {}

    eligible["price"] = pd.to_numeric(
        eligible["price"],
        errors="coerce",
    )

    eligible = eligible[
        eligible["price"].notna()
        & (eligible["price"] > 0)
    ].copy()

    if eligible.empty:
        return {}

    eligible = (
        eligible.sort_values("price")
        .drop_duplicates(
            subset=["canonical_product_id"],
            keep="first",
        )
    )

    return {
        str(row["canonical_product_id"]): row.to_dict()
        for _, row in eligible.iterrows()
    }


# --------------------------------------------------
# Semantic RAG Search
# --------------------------------------------------

def _semantic_search(
    query: str,
    top_n: int,
    min_ram_gb: int | None,
    min_storage_gb: int | None,
    network: str | None,
    prefer_high_ram: bool,
    prefer_5g: bool,
) -> list[dict]:
    """
    Retrieve semantically relevant products, apply hard constraints,
    rerank candidates, and attach eligible structured offers.

    Mandatory metadata filters are applied during retrieval.
    """

    if not query or not query.strip():
        raise ValueError(
            "A non-empty query is required for semantic search."
        )

    # 1. Prepare mandatory constraints.
    criteria: dict[str, Any] = {}

    if min_ram_gb is not None:
        criteria["min_ram_gb"] = min_ram_gb

    if min_storage_gb is not None:
        criteria["min_storage_gb"] = min_storage_gb

    if network is not None:
        criteria["network"] = network.upper()

    # 2. Prepare soft preferences.
    preferences: dict[str, Any] = {}

    if prefer_high_ram:
        preferences["ram_gb"] = "higher"

    if prefer_5g:
        preferences["network"] = "5G"

    # 3. Retrieve candidates with metadata filters.
    candidates = retrieve_products(
        query=query.strip(),
        top_k=max(top_n * 5, 20),
        min_ram_gb=min_ram_gb,
        min_storage_gb=min_storage_gb,
        network=network,
    )

    if not candidates:
        return []

    # 4. Rerank retrieved candidates.
    ranked = rerank_products(
        products=candidates,
        criteria=criteria or None,
        preferences=preferences or None,
    )

    if not ranked:
        return []

    # 5. Enforce mandatory constraints.
    # UNKNOWN products must not be presented as confirmed matches.
    if criteria:
        ranked = [
            product
            for product in ranked
            if product.get("constraint_status") == "MATCH"
        ]

    if not ranked:
        return []

    # 6. Load eligible offers from the structured catalog.
    eligible_offers = _get_best_eligible_offers()

    # 7. Combine RAG results with structured catalog information.
    results = []

    for product in ranked:

        metadata = product.get("metadata", {})

        canonical_id = metadata.get(
            "canonical_product_id"
        )

        if not canonical_id:
            continue

        offer = eligible_offers.get(str(canonical_id))

        result = {
            "canonical_product_id": canonical_id,
            "name": metadata.get("name"),
            "brand": metadata.get("brand"),
            "category": metadata.get("category"),
            "ram_gb": metadata.get("ram_gb"),
            "storage_gb": metadata.get("storage_gb"),
            "network": metadata.get("network"),

            # Reranking information
            "semantic_score": product.get("semantic_score"),
            "preference_score": product.get("preference_score"),
            "reranking_score": product.get("reranking_score"),

            # Constraint validation
            "constraint_status": product.get(
                "constraint_status",
                "UNKNOWN",
            ),

            # Default price information
            "price": None,
            "currency": "EGP",
            "normalized_store": None,
            "price_checked_at": None,
            "price_age_days": None,
            "freshness_status": None,
            "availability": None,
            "source_url": None,
            "price_status": "No current eligible offer",
        }

        # Attach an eligible offer when available.
        if offer is not None:

            freshness = offer.get("freshness_status")

            result.update({
                "price": float(offer["price"]),
                "currency": offer.get("currency", "EGP"),
                "normalized_store": offer.get("normalized_store"),
                "price_checked_at": offer.get("price_checked_at"),
                "price_age_days": offer.get("price_age_days"),
                "freshness_status": freshness,
                "availability": offer.get("availability"),
                "source_url": offer.get("source_url"),

                "price_status": (
                    "Requires reconfirmation"
                    if freshness == "Aging"
                    else "Fresh verified offer"
                ),
            })

        # Historical prices remain separate from current eligible offers.
        _attach_historical_context(result, str(canonical_id))

        results.append(result)

        if len(results) >= top_n:
            break

    return results


# --------------------------------------------------
# Unified Product Search
# --------------------------------------------------

def search_products(
    query: str | None = None,
    budget: float | None = None,
    top_n: int = 5,
    min_ram_gb: int | None = None,
    min_storage_gb: int | None = None,
    network: str | None = None,
    prefer_high_ram: bool = False,
    prefer_5g: bool = False,
) -> list[dict]:
    """
    Unified product search.

    STRUCTURED MODE:
        Activated when a budget is supplied.
        Uses structured catalog data and the existing
        recommendation/value-scoring engine.

    SEMANTIC FALLBACK:
        If no eligible priced offers are found, uses RAG
        to retrieve technically relevant products.
        Budget compliance cannot be confirmed in this mode.

    SEMANTIC MODE:
        When no budget is supplied, uses RAG retrieval
        and constraint-aware reranking.

    Mandatory specifications are hard constraints.
    Preferences influence ranking without becoming hard filters.
    """

    # 1. Validate result count.
    if top_n < 1:
        raise ValueError(
            "top_n must be at least 1."
        )

    # 2. Validate numeric constraints.
    if min_ram_gb is not None and min_ram_gb < 0:
        raise ValueError(
            "min_ram_gb cannot be negative."
        )

    if min_storage_gb is not None and min_storage_gb < 0:
        raise ValueError(
            "min_storage_gb cannot be negative."
        )

    # 3. Validate network requirement.
    if network is not None:

        network = network.strip().upper()

        if network not in {"4G", "5G"}:
            raise ValueError(
                "network must be either 4G or 5G."
            )

    # Normalize query.
    query = query.strip() if query else None

    # Enforce an explicitly requested network even if the Agent omitted
    # the network argument when calling this tool.
    if network is None:
        network = _infer_network_from_query(query)

    # 4. Budget-based search.
    if budget is not None:

        if budget <= 0:
            raise ValueError(
                "Budget must be greater than zero."
            )

        # First attempt: structured search.
        structured_results = _structured_search(
            budget=budget,
            top_n=top_n,
            min_ram_gb=min_ram_gb,
            min_storage_gb=min_storage_gb,
            network=network,
        )

        if structured_results:

            for product in structured_results:
                product["search_mode"] = "structured"
                product["budget_status"] = (
                    "Verified against eligible offers"
                )

            return structured_results

        # Fallback: semantic search.
        # A meaningful query is required to identify relevant products.
        if query is None:
            return []

        semantic_results = _semantic_search(
            query=query,
            top_n=top_n,
            min_ram_gb=min_ram_gb,
            min_storage_gb=min_storage_gb,
            network=network,
            prefer_high_ram=prefer_high_ram,
            prefer_5g=prefer_5g,
        )

        for product in semantic_results:
            product["search_mode"] = "semantic_fallback"
            product["budget"] = budget
            product["budget_status"] = (
                "Cannot verify budget compliance: "
                "no eligible current price is available"
            )

        return semantic_results

    # 5. Semantic search without a budget.
    if query is None:
        raise ValueError(
            "Provide either a query or a budget."
        )

    results = _semantic_search(
        query=query,
        top_n=top_n,
        min_ram_gb=min_ram_gb,
        min_storage_gb=min_storage_gb,
        network=network,
        prefer_high_ram=prefer_high_ram,
        prefer_5g=prefer_5g,
    )

    for product in results:
        product["search_mode"] = "semantic_rag"

    return results

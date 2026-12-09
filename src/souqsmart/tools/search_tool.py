
import json
import re
import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.data.offer_quality import evaluate_offer_quality
from souqsmart.data.free_price_provider import search_free_retail_prices
from souqsmart.data.discovery_registry import register_discovered_product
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


def _infer_brand_from_query(
    query: str | None,
    offers: pd.DataFrame,
) -> str | None:
    """Return a catalog brand explicitly mentioned in the query.

    Brand names come from the catalog rather than a hard-coded list.
    Matching is case-insensitive and uses token boundaries to avoid
    partial-word matches.
    """
    if not query or offers.empty or "brand" not in offers.columns:
        return None

    brands = (
        offers["brand"]
        .dropna()
        .astype(str)
        .str.strip()
        .loc[lambda values: values.ne("")]
        .unique()
        .tolist()
    )
    brands.sort(key=len, reverse=True)

    for brand in brands:
        pattern = rf"(?<![A-Za-z0-9]){re.escape(brand)}(?![A-Za-z0-9])"
        if re.search(pattern, query, flags=re.IGNORECASE):
            return brand

    return None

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




_KNOWN_BRANDS = {
    "samsung", "xiaomi", "redmi", "poco", "apple", "iphone", "oppo",
    "vivo", "realme", "honor", "infinix", "tecno", "motorola",
    "huawei", "nokia", "oneplus", "google", "pixel",
}
_MODEL_QUERY_NOISE = {
    "gb", "tb", "ram", "rom", "storage", "memory", "dual", "sim",
    "lte", "4g", "5g", "phone", "mobile", "smartphone", "find",
    "show", "only", "just", "available", "options", "option", "prices", "price",
    "offers", "offer", "compare", "comparison", "retailer", "retailers",
    "egypt", "current", "latest", "the", "and", "with", "for", "me",
}

def _explicit_model_tokens(query: str | None) -> list[str]:
    """Extract the requested model identity, excluding brand/spec/intent words.

    A named brand plus at least one model token (including a model number) is
    treated as an exact-product search. This prevents unrelated catalog items
    from leaking into the response when live retailer discovery has no match.
    """
    if not query:
        return []
    tokens = re.findall(r"[a-z]+\d*|\d+[a-z]*", query.lower())
    meaningful = [
        token for token in tokens
        if token not in _KNOWN_BRANDS and token not in _MODEL_QUERY_NOISE
        and not token.endswith("gb") and not token.endswith("tb")
    ]
    # Keep numeric model identifiers (e.g. 14) and alphanumeric model codes
    # (e.g. a17); discard isolated RAM/storage quantities.
    meaningful = [t for t in meaningful if not (t.isdigit() and int(t) in {4, 5, 8, 12, 16, 32, 64, 128, 256, 512, 1024})]
    has_brand = any(re.search(rf"(?<![a-z0-9]){re.escape(b)}(?![a-z0-9])", query.lower()) for b in _KNOWN_BRANDS)
    return meaningful if has_brand and meaningful else []

_MODEL_IDENTITY_STOP_WORDS = {
    "4g", "5g", "lte", "ram", "rom", "storage", "memory", "gb", "tb",
    "dual", "sim", "wifi", "wi-fi", "global", "version", "inch", "inches",
}


def _model_identity(text: str | None) -> tuple[str, ...]:
    """Extract the exact model name, not merely a subset of matching tokens.

    Start at the first known brand and stop at the first technical variant
    marker. This deliberately distinguishes e.g. Redmi Note 14 from Redmi
    Note 14 Pro while ignoring RAM/storage/network details.
    """
    if not text:
        return ()
    lowered = str(text).lower()
    tokens = re.findall(r"[a-z]+\d*|\d+[a-z]*", lowered)
    brand_positions = [i for i, token in enumerate(tokens) if token in _KNOWN_BRANDS]
    if not brand_positions:
        return ()
    tokens = tokens[brand_positions[0]:]
    identity: list[str] = []
    for token in tokens:
        if token in _MODEL_IDENTITY_STOP_WORDS:
            break
        if token in {"find", "show", "only", "just", "available", "options", "option", "prices", "price", "offers", "offer", "the", "and", "with", "for", "me"}:
            continue
        identity.append(token)
    # Retailer titles often put "Dual SIM" between model and network.
    while identity and identity[-1] in {"dual", "sim"}:
        identity.pop()
    return tuple(identity)


def _listing_matches_explicit_model(query: str | None, title: str) -> bool:
    requested_identity = _model_identity(query)
    if not requested_identity:
        return True
    return _model_identity(title) == requested_identity

def _parse_listing_specs(title: str) -> dict[str, Any]:
    """Extract category-appropriate specifications from a retailer title.

    Unknown specifications remain None; title parsing is not treated as
    independent merchant verification.
    """
    text = str(title or "")
    is_washer = bool(re.search(r"(?i)washing\s*machine|\bwasher\b|غسالة", text))
    if is_washer:
        capacities = re.findall(r"(?i)(\d{1,2}(?:\.\d+)?)\s*kg\b", text)
        dryer_match = re.search(
            r"(?i)(?:dry(?:er|ing)?|\bdry\b)[^0-9]{0,12}(\d{1,2}(?:\.\d+)?)\s*kg\b"
            r"|(\d{1,2}(?:\.\d+)?)\s*kg\s*(?:dry(?:er|ing)?|\bdry\b)",
            text,
        )
        loading_type = (
            "Front load" if re.search(r"(?i)front[ -]?load", text)
            else "Top load" if re.search(r"(?i)top[ -]?load", text)
            else None
        )
        spin_match = re.search(r"(?i)(\d{3,4})\s*(?:rpm|r\.?p\.?m\.?)", text)
        return {
            "category": "washing_machine",
            "capacity_kg": float(capacities[0]) if capacities else None,
            "dryer_capacity_kg": (
                float(next(group for group in dryer_match.groups() if group))
                if dryer_match else None
            ),
            "loading_type": loading_type,
            "spin_speed_rpm": int(spin_match.group(1)) if spin_match else None,
            "ram_gb": None,
            "storage_gb": None,
            "network": None,
        }

    ram = re.search(r"(?i)(\d{1,2})\s*GB\s*RAM|RAM\s*(\d{1,2})\s*GB", text)
    storage = re.search(r"(?i)(\d{2,4})\s*GB(?!\s*RAM)", text)
    ram_gb = int(next(group for group in ram.groups() if group)) if ram else None
    storage_gb = int(storage.group(1)) if storage else None
    network = "5G" if re.search(r"(?i)\b5\s*G\b", text) else ("4G" if re.search(r"(?i)\b4\s*G\b", text) else None)
    category = "smartphone" if re.search(r"(?i)\b(phone|smartphone|mobile|iphone|galaxy)\b", text) else None
    return {
        "category": category,
        "ram_gb": ram_gb,
        "storage_gb": storage_gb,
        "network": network,
        "capacity_kg": None,
        "dryer_capacity_kg": None,
        "loading_type": None,
        "spin_speed_rpm": None,
    }

def _live_retailer_search(
    query: str, top_n: int, budget: float | None,
    min_ram_gb: int | None, min_storage_gb: int | None, network: str | None,
) -> list[dict[str, Any]]:
    """Create standalone product results from direct retailer listings.

    These results do not require catalog or vector-store membership.
    Discovered prices remain unverified and never become eligible offers.
    """
    discovery = search_free_retail_prices(query)
    results: list[dict[str, Any]] = []
    for listing in discovery.get("listings") or []:
        title = str(listing.get("title") or "").strip()
        if not title or not _listing_matches_explicit_model(query, title):
            continue
        specs = _parse_listing_specs(title)
        # Explicit technical constraints are enforced only when the listing
        # title supplies enough evidence; unknown specs are not treated as a match.
        if min_ram_gb is not None and (specs["ram_gb"] is None or specs["ram_gb"] < min_ram_gb):
            continue
        if min_storage_gb is not None and (specs["storage_gb"] is None or specs["storage_gb"] < min_storage_gb):
            continue
        if network is not None and specs["network"] != network.upper():
            continue
        url = str(listing.get("url") or "")
        stable_key = f"{listing.get('store','')}|{url or title}"
        product_id = "LIVE-" + hashlib.sha256(stable_key.encode("utf-8")).hexdigest()[:16].upper()
        price = listing.get("price")
        try:
            numeric_price = float(price)
        except (TypeError, ValueError):
            numeric_price = None
        row = {
            "product_id": product_id,
            "canonical_product_id": None,
            "name": title,
            "title": title,
            "brand": None,
            **specs,
            "price": None,
            "currency": listing.get("currency", "EGP"),
            "price_status": "No verified current price",
            "constraint_status": "MATCH" if any(v is not None for v in specs.values()) else "UNKNOWN",
            "search_mode": "live_retailer_discovery",
            "budget": budget,
            "budget_status": (
                "Unverified retailer discovery; indicative price appears within budget"
                if budget is not None and numeric_price is not None and numeric_price <= budget
                else "Unverified retailer discovery; budget compliance not confirmed"
            ),
            "budget_compliance": "UNVERIFIED_DISCOVERY",
            "market_price_discovery": [dict(listing)],
            "market_price_discovery_status": discovery.get("price_status"),
            "market_price_provider": discovery.get("provider"),
            "market_price_sources": discovery.get("sources", []),
            "market_price_cache_hit": discovery.get("cache_hit", False),
        }
        register_discovered_product(product_id, row)
        results.append(row)
    # Cheapest discovered listing first; this is display ordering, not a
    # value recommendation or verification claim.
    results.sort(key=lambda item: float((item.get("market_price_discovery") or [{}])[0].get("price") or float("inf")))
    return results[:top_n]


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
    query: str | None = None,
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

    brand = _infer_brand_from_query(query, offers)

    recommendations = recommend_products(
        offers=offers,
        budget=budget,
        top_n=top_n,
        min_ram_gb=min_ram_gb,
        min_storage_gb=min_storage_gb,
        network=network,
        brand=brand,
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



def _attach_free_market_price_discovery(
    results: list[dict],
    query: str | None,
) -> list[dict]:
    """Attach direct-retailer price discoveries without promoting eligibility.

    These offers are deliberately separate from `price` and the verified
    catalog. They may be shown as indicative shop listings, but never affect
    budget filtering, value scoring, or the comparison tool's verified price.
    """
    if not results or not query:
        return results

    discovery = search_free_retail_prices(query)
    listings = discovery.get("listings") or []
    for product in results:
        product_name = str(product.get("name") or "")
        product_tokens = {
            token for token in re.findall(r"[a-z0-9]+", product_name.lower())
            if len(token) > 1
        }
        matched = []
        for listing in listings:
            title_tokens = {
                token for token in re.findall(r"[a-z0-9]+", str(listing.get("title") or "").lower())
                if len(token) > 1
            }
            if not product_tokens or not title_tokens:
                continue
            overlap = product_tokens & title_tokens
            ratio = len(overlap) / max(1, len(product_tokens))
            # Require a meaningful product-name overlap; model tokens such as
            # A17/256GB are retained, reducing cross-variant contamination.
            if ratio >= 0.55 and len(overlap) >= min(2, len(product_tokens)):
                matched.append(listing)
        matched.sort(key=lambda item: float(item.get("price") or float("inf")))
        product["market_price_discovery"] = matched[:8]
        product["market_price_discovery_status"] = discovery.get("price_status")
        product["market_price_provider"] = discovery.get("provider")
        product["market_price_sources"] = discovery.get("sources", [])
        product["market_price_cache_hit"] = discovery.get("cache_hit", False)
        if discovery.get("message"):
            product["market_price_provider_message"] = discovery["message"]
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

    # Primary path: direct retailer discovery. It is independent of the
    # catalog and vector store. Fall back to legacy catalog/RAG only when the
    # provider returns no usable direct listings.
    if query:
        live_results = _live_retailer_search(
            query=query, top_n=top_n, budget=budget,
            min_ram_gb=min_ram_gb, min_storage_gb=min_storage_gb, network=network,
        )
        if live_results:
            return live_results
        # Exact named-product searches must fail closed. Do not substitute
        # unrelated catalog/RAG products just because they share RAM/storage
        # or category attributes with the requested model.
        if _explicit_model_tokens(query):
            return []

    # 4. Budget-based catalog fallback.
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
            query=query,
        )

        if structured_results:

            for product in structured_results:
                product["search_mode"] = "structured"
                product["budget_status"] = (
                    "Verified against eligible offers"
                )

            return _attach_free_market_price_discovery(structured_results, query)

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

            # A semantic fallback is exploratory, never a budget-qualified
            # recommendation. Explicitly distinguish a known over-budget
            # current offer from a historical-only reference or no price.
            current_price = pd.to_numeric(
                pd.Series([product.get("price")]), errors="coerce"
            ).iloc[0]
            if pd.notna(current_price) and float(current_price) > budget:
                product["budget_status"] = "Current eligible offer exceeds budget"
                product["budget_compliance"] = "OVER_BUDGET"
            elif pd.notna(current_price) and float(current_price) <= budget:
                # This should be rare in fallback mode; preserve the evidence
                # but do not claim a structured recommendation was produced.
                product["budget_status"] = (
                    "Current eligible offer is within budget; "
                    "returned through semantic fallback"
                )
                product["budget_compliance"] = "WITHIN_BUDGET_OFFER_FOUND"
            else:
                historical = product.get("historical_price_offers") or []
                historical_prices = [
                    pd.to_numeric(pd.Series([offer.get("price")]), errors="coerce").iloc[0]
                    for offer in historical
                ]
                historical_prices = [float(value) for value in historical_prices if pd.notna(value) and float(value) > 0]
                if historical_prices and min(historical_prices) > budget:
                    product["budget_status"] = (
                        "No current eligible offer; historical reference is above budget"
                    )
                    product["budget_compliance"] = "HISTORICAL_ABOVE_BUDGET"
                elif historical_prices:
                    product["budget_status"] = (
                        "No current eligible offer; historical reference is not proof of current budget compliance"
                    )
                    product["budget_compliance"] = "HISTORICAL_ONLY_UNVERIFIED"
                else:
                    product["budget_status"] = (
                        "Cannot verify budget compliance: no current or matched historical price"
                    )
                    product["budget_compliance"] = "UNVERIFIED_NO_PRICE"

        return _attach_free_market_price_discovery(semantic_results, query)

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

    return _attach_free_market_price_discovery(results, query)

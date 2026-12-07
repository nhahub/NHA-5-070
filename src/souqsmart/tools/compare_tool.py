
import math

import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.data.offer_quality import evaluate_offer_quality
from souqsmart.data.free_price_provider import search_free_retail_prices
from souqsmart.data.discovery_registry import get_discovered_products
from souqsmart.recommendation.scoring import add_value_scores


def compare_products(
    product_ids: list[str],
) -> list[dict]:
    """Compare live retailer discoveries or canonical catalog products.

    Live discoveries expose indicative retailer prices separately from
    verified commercial prices. Catalog comparisons retain the existing
    offer-quality and value-scoring rules.
    """

    if not product_ids:
        raise ValueError("At least one product ID is required.")

    if len(product_ids) < 2:
        raise ValueError("At least two products are required.")

    if len(product_ids) != len(set(product_ids)):
        raise ValueError("Duplicate product IDs are not allowed.")

    # Resolve live retailer discoveries independently from catalog products.
    # Keeping the two paths separate prevents an indicative retailer price
    # from entering the verified commercial-price calculations.
    live_ids = [str(pid) for pid in product_ids if str(pid).startswith("LIVE-")]
    catalog_ids = [str(pid) for pid in product_ids if not str(pid).startswith("LIVE-")]
    live_by_id: dict[str, dict] = {}
    if live_ids:
        live_products = get_discovered_products(live_ids)
        live_by_id = {str(item.get("product_id")): item for item in live_products}
        missing = [product_id for product_id in live_ids if product_id not in live_by_id]
        if missing:
            raise ValueError(
                "Live discovery results have expired. Search for the products again before comparing."
            )

    # Catalog comparison logic below still handles the existing eligibility,
    # freshness and scoring rules. For a mixed comparison, one catalog product
    # is enough to provide its technical and verified-price row.
    catalog_rows: dict[str, dict] = {}
    if catalog_ids:
        offers = load_recommendation_data()
        selected = offers[offers["canonical_product_id"].isin(catalog_ids)].copy()
        found_ids = set(selected["canonical_product_id"].astype(str))
        missing_ids = set(catalog_ids) - found_ids
        if missing_ids:
            raise ValueError(f"Products not found in catalog: {sorted(missing_ids)}")

        product_columns = ["canonical_product_id", "name", "brand", "category", "ram_gb", "storage_gb", "network"]
        products = selected[product_columns].drop_duplicates(subset=["canonical_product_id"]).copy()
        evaluated = evaluate_offer_quality(selected)
        evaluated["price"] = pd.to_numeric(evaluated["price"], errors="coerce")
        valid_price = evaluated["price"].notna() & evaluated["price"].map(
            lambda value: math.isfinite(value) and value > 0 if pd.notna(value) else False
        )
        eligible_offers = evaluated[evaluated["eligible"] & valid_price].copy()
        eligible_offers = eligible_offers.sort_values("price").drop_duplicates(
            subset=["canonical_product_id"], keep="first"
        ).copy()

        if not eligible_offers.empty:
            eligible_offers = add_value_scores(eligible_offers)
            lowest_price = eligible_offers["price"].min()
            eligible_offers["price_difference_from_lowest"] = eligible_offers["price"] - lowest_price
            commercial = eligible_offers[[
                "canonical_product_id", "price", "normalized_store", "availability",
                "price_checked_at", "spec_score", "value_score", "price_difference_from_lowest",
            ]].copy()
            result = products.merge(commercial, on="canonical_product_id", how="left", validate="one_to_one")
        else:
            result = products.copy()
            for column in ["price", "normalized_store", "availability", "price_checked_at", "spec_score", "value_score", "price_difference_from_lowest"]:
                result[column] = None

        result["price_status"] = result["price"].apply(
            lambda price: "Verified offer available" if pd.notna(price)
            and math.isfinite(float(price)) and float(price) > 0
            else "No current eligible offer"
        )
        commercial_output_columns = [
            "price", "normalized_store", "availability", "price_checked_at", "spec_score",
            "value_score", "price_difference_from_lowest",
        ]
        for column in commercial_output_columns:
            result[column] = result[column].astype(object).where(pd.notna(result[column]), None)
        for row in result.to_dict(orient="records"):
            key = str(row["canonical_product_id"])
            row["comparison_type"] = "catalog_product"
            # Preserve informational retailer discoveries for catalog items,
            # but never merge them into verified price/value fields.
            discovery = search_free_retail_prices(str(row.get("name") or ""))
            row["market_price_discovery"] = discovery.get("listings", [])[:8]
            row["market_price_discovery_status"] = discovery.get("price_status")
            row["market_price_provider"] = discovery.get("provider")
            row["market_price_sources"] = discovery.get("sources", [])
            row["market_price_cache_hit"] = discovery.get("cache_hit", False)
            if discovery.get("message"):
                row["market_price_provider_message"] = discovery["message"]
            catalog_rows[key] = row

    rows = []
    for product_id in product_ids:
        key = str(product_id)
        if key.startswith("LIVE-"):
            product = dict(live_by_id[key])
            discoveries = product.get("market_price_discovery") or []
            listing = discoveries[0] if discoveries else {}
            product.update({
                "comparison_type": "unverified_retailer_discovery",
                "price": None,
                "price_status": "Unverified retailer discovery; verify at retailer checkout",
                "comparison_price": listing.get("price"),
                "comparison_store": listing.get("store"),
                "comparison_url": listing.get("url"),
                "value_score": None,
                "budget_compliance": "UNVERIFIED_DISCOVERY",
            })
            rows.append(product)
        else:
            rows.append(catalog_rows[key])
    return rows


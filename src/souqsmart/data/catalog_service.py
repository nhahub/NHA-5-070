
import pandas as pd

from souqsmart.data.catalog import load_catalog


def load_recommendation_data() -> pd.DataFrame:
    """
    Load products, verification audit, and canonical mapping
    into one DataFrame for the recommendation engine.
    """

    catalog = load_catalog()

    project_root = (
        __import__("pathlib").Path(__file__).resolve().parents[3]
    )

    processed_dir = project_root / "data" / "processed"

    verification_path = (
        processed_dir / "kolasaar_verification.csv"
    )

    mapping_path = (
        processed_dir / "canonical_product_mapping.csv"
    )

    if not verification_path.exists():
        raise FileNotFoundError(
            f"Verification file not found: {verification_path}"
        )

    if not mapping_path.exists():
        raise FileNotFoundError(
            f"Canonical mapping not found: {mapping_path}"
        )

    verification_df = pd.read_csv(verification_path)
    mapping_df = pd.read_csv(mapping_path)

    # Validate mapping
    required_mapping_columns = {
        "original_product_id",
        "canonical_product_id",
    }

    if not required_mapping_columns.issubset(mapping_df.columns):
        raise ValueError("Invalid canonical mapping columns.")

    if mapping_df["original_product_id"].duplicated().any():
        raise ValueError("Duplicate original product IDs in mapping.")

    # Validate verification data
    required_audit_columns = {
        "product_id",
        "verification_status",
    }

    if not required_audit_columns.issubset(verification_df.columns):
        raise ValueError("Invalid verification audit columns.")

    if verification_df["product_id"].duplicated().any():
        raise ValueError("Duplicate product IDs in verification audit.")

    # Build one row per product offer
    rows = []

    for product in catalog:
        for offer in product.offers:

            specifications = product.specifications or {}

            rows.append({
                "original_product_id": product.product_id,
                "name": product.name,
                "brand": product.brand,
                "category": product.category,
                "description": product.description,
                "ram_gb": specifications.get("ram_gb"),
                "storage_gb": specifications.get("storage_gb"),
                "network": specifications.get("network"),
                "price": float(offer.price),
                "currency": offer.currency,
                "normalized_store": offer.store.strip(),
                "source_url": str(offer.source_url),
                "price_checked_at": offer.price_checked_at,
                "availability": offer.availability,
            })

    offers_df = pd.DataFrame(rows)

    # Attach canonical product IDs
    offers_df = offers_df.merge(
        mapping_df,
        on="original_product_id",
        how="left",
        validate="many_to_one",
    )

    if offers_df["canonical_product_id"].isna().any():
        raise ValueError("Some products have no canonical mapping.")

    # Attach verification status
    offers_df = offers_df.merge(
        verification_df[
            ["product_id", "verification_status"]
        ],
        left_on="original_product_id",
        right_on="product_id",
        how="left",
        validate="many_to_one",
    )

    # Products without an audit record are not verified
    offers_df["final_verification_status"] = (
        offers_df["verification_status"].fillna("unverified")
    )

    offers_df = offers_df.drop(columns=["product_id"])

    return offers_df

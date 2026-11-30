from pathlib import Path

import pandas as pd

from souqsmart.data.catalog import load_catalog


PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

WAFFARI_REQUIRED_COLUMNS = {
    "source_product_id",
    "product_name",
    "canonical_product_id",
    "match_status",
    "store",
    "price",
    "currency",
    "availability",
    "price_checked_at",
    "source_url",
}


def _resolve_final_verification_status(
    verification_status: object,
    source_type: object,
    url_status: object,
) -> str:
    """Resolve evidence status without promoting aggregator matches to verified.

    A commercial ``verified`` status requires an explicit merchant offer page
    and a merchant-offer verification result. Matching a product, price, and
    store on an aggregator page is useful evidence, but is not independent
    confirmation of the merchant's live offer.
    """
    status = str(verification_status or "unverified").strip().lower()
    source = str(source_type or "unknown_source").strip().lower()
    url_state = str(url_status or "requires_manual_review").strip().lower()

    if status != "verified":
        return status

    if (
        source == "aggregator_product_page"
        and url_state == "product_page_requires_offer_check"
    ):
        return "aggregator_matched"

    if (
        source == "merchant_offer_page"
        and url_state == "merchant_offer_verified"
    ):
        return "verified"

    # Fail closed when a legacy or incomplete audit says "verified" but does
    # not carry the required merchant-level provenance.
    return "pending_source_verification"


def _load_waffari_candidate_rows(
    catalog: list,
    mapping_df: pd.DataFrame,
    output_columns: list[str],
) -> pd.DataFrame:
    """Load identity-matched Waffari candidates as explicitly unverified rows."""
    audit_files = sorted(
        PROCESSED_DIR.glob("waffari_normalized_audit_*.csv")
    )
    if not audit_files:
        return pd.DataFrame(columns=output_columns)

    # Run IDs are UTC timestamps, so lexical sorting selects the latest run.
    audit_path = audit_files[-1]
    waffari_df = pd.read_csv(audit_path)

    missing = WAFFARI_REQUIRED_COLUMNS - set(waffari_df.columns)
    if missing:
        raise ValueError(
            f"Invalid Waffari audit file {audit_path.name}; "
            f"missing columns: {sorted(missing)}"
        )

    candidates = waffari_df.loc[
        waffari_df["match_status"].astype(str).str.upper().eq(
            "MATCH_CANDIDATE"
        )
    ].copy()
    if candidates.empty:
        return pd.DataFrame(columns=output_columns)

    # Resolve canonical IDs to catalog product metadata. Prefer a catalog
    # product whose own ID equals the canonical ID when one exists.
    original_to_canonical = dict(
        zip(
            mapping_df["original_product_id"].astype(str),
            mapping_df["canonical_product_id"].astype(str),
        )
    )
    product_by_canonical = {}
    for product in catalog:
        canonical_id = original_to_canonical.get(str(product.product_id))
        if canonical_id is None:
            continue
        existing = product_by_canonical.get(canonical_id)
        if existing is None or str(product.product_id) == canonical_id:
            product_by_canonical[canonical_id] = product

    rows = []
    for _, offer in candidates.iterrows():
        canonical_id = str(offer["canonical_product_id"]).strip()
        product = product_by_canonical.get(canonical_id)
        if product is None:
            raise ValueError(
                "Waffari candidate references an unknown canonical "
                f"product ID: {canonical_id}"
            )

        specifications = product.specifications or {}
        price = pd.to_numeric(
            pd.Series([offer["price"]]), errors="coerce"
        ).iloc[0]

        rows.append(
            {
                "original_product_id": product.product_id,
                "name": product.name,
                "brand": product.brand,
                "category": product.category,
                "description": product.description,
                "ram_gb": specifications.get("ram_gb"),
                "storage_gb": specifications.get("storage_gb"),
                "network": specifications.get("network"),
                "price": price,
                "currency": offer["currency"],
                "normalized_store": str(offer["store"]).strip(),
                "source_url": str(offer["source_url"]).strip(),
                "price_checked_at": offer["price_checked_at"],
                "availability": str(offer["availability"]).strip().lower(),
                "canonical_product_id": canonical_id,
                "verification_status": "unverified",
                "verification_source_type": "waffari_aggregator",
                "verification_url_status": "not_independently_verified",
                "verification_scope": "unverified",
                "final_verification_status": "unverified",
                "source": "Waffari",
                "source_product_id": str(offer["source_product_id"]),
                "match_status": "MATCH_CANDIDATE",
                "merchant_verification_reason": "",
                "merchant_evidence_name": "",
                "merchant_final_url": "",
            }
        )

    result = pd.DataFrame(rows).reindex(columns=output_columns)

    # Apply only a matching, independently collected merchant-page audit.
    # Both the Waffari source product ID and exact source URL must match.
    merchant_audit_path = PROCESSED_DIR / "merchant_verification_audit.csv"
    if merchant_audit_path.exists() and not result.empty:
        merchant_audit = pd.read_csv(merchant_audit_path).fillna("")
        required = {
            "source_product_id", "source_url", "verification_status",
            "verification_source_type", "verification_url_status",
            "verification_scope", "checked_at", "observed_price",
            "observed_currency", "observed_availability",
            "verification_reason", "evidence_name", "final_url",
        }
        if required.issubset(merchant_audit.columns):
            if merchant_audit.duplicated(["source_product_id", "source_url"]).any():
                raise ValueError("Duplicate merchant verification audit keys.")
            audit_lookup = {
                (str(row["source_product_id"]), str(row["source_url"])): row
                for row in merchant_audit.to_dict(orient="records")
            }
            for index, offer in result.iterrows():
                key = (str(offer["source_product_id"]), str(offer["source_url"]))
                evidence = audit_lookup.get(key)
                if evidence is None:
                    continue
                verification_status = str(evidence["verification_status"]).strip().lower()
                source_type = str(evidence["verification_source_type"]).strip().lower()
                url_status = str(evidence["verification_url_status"]).strip().lower()
                final_status = _resolve_final_verification_status(
                    verification_status, source_type, url_status
                )
                result.at[index, "verification_status"] = verification_status
                result.at[index, "verification_source_type"] = source_type
                result.at[index, "verification_url_status"] = url_status
                result.at[index, "verification_scope"] = str(evidence["verification_scope"] or "not_verified")
                result.at[index, "final_verification_status"] = final_status
                result.at[index, "merchant_verification_reason"] = str(evidence["verification_reason"])
                result.at[index, "merchant_evidence_name"] = str(evidence["evidence_name"])
                result.at[index, "merchant_final_url"] = str(evidence["final_url"])

                # A verified page becomes the source of the live price and
                # stock state. Never use the aggregator-reported price for it.
                if final_status == "verified":
                    try:
                        observed_price = float(evidence["observed_price"])
                    except (TypeError, ValueError):
                        observed_price = float("nan")
                    if (
                        pd.notna(observed_price)
                        and observed_price > 0
                        and str(evidence["observed_currency"]).upper() == "EGP"
                        and str(evidence["observed_availability"]).lower() == "available"
                    ):
                        result.at[index, "price"] = observed_price
                        result.at[index, "currency"] = "EGP"
                        result.at[index, "availability"] = "available"
                        result.at[index, "price_checked_at"] = evidence["checked_at"]
                    else:
                        result.at[index, "verification_status"] = "pending"
                        result.at[index, "final_verification_status"] = "pending"
                        result.at[index, "verification_url_status"] = "merchant_offer_check_incomplete"
                        result.at[index, "verification_scope"] = "not_verified"

                elif verification_status == "out_of_stock":
                    result.at[index, "availability"] = "out_of_stock"

    return result.reindex(columns=output_columns)


def load_recommendation_data() -> pd.DataFrame:
    """
    Load catalog offers, verification audit, canonical mapping, and
    identity-matched Waffari offers into one DataFrame.

    Waffari offers remain unverified and must not enter commercial
    recommendations until independently verified.
    """
    catalog = load_catalog()
    verification_path = PROCESSED_DIR / "kolasaar_verification.csv"
    mapping_path = PROCESSED_DIR / "canonical_product_mapping.csv"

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

    required_mapping_columns = {
        "original_product_id",
        "canonical_product_id",
    }
    if not required_mapping_columns.issubset(mapping_df.columns):
        raise ValueError("Invalid canonical mapping columns.")
    if mapping_df["original_product_id"].duplicated().any():
        raise ValueError("Duplicate original product IDs in mapping.")

    required_audit_columns = {"product_id", "verification_status"}
    if not required_audit_columns.issubset(verification_df.columns):
        raise ValueError("Invalid verification audit columns.")

    # Older audit files may not contain source provenance. Treat those rows as
    # unverified rather than trusting a bare legacy "verified" label.
    if "source_type" not in verification_df.columns:
        verification_df["source_type"] = "unknown_source"
    if "url_status" not in verification_df.columns:
        verification_df["url_status"] = "requires_manual_review"
    if verification_df["product_id"].duplicated().any():
        raise ValueError("Duplicate product IDs in verification audit.")

    # Build one row per existing catalog offer.
    rows = []
    for product in catalog:
        for offer in product.offers:
            specifications = product.specifications or {}
            rows.append(
                {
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
                    "source": "catalog",
                    "source_product_id": None,
                    "match_status": None,
                }
            )

    offers_df = pd.DataFrame(rows)
    offers_df = offers_df.merge(
        mapping_df,
        on="original_product_id",
        how="left",
        validate="many_to_one",
    )
    if offers_df["canonical_product_id"].isna().any():
        raise ValueError("Some products have no canonical mapping.")

    audit_columns = [
        "product_id",
        "verification_status",
        "source_type",
        "url_status",
    ]
    offers_df = offers_df.merge(
        verification_df[audit_columns],
        left_on="original_product_id",
        right_on="product_id",
        how="left",
        validate="many_to_one",
    )
    offers_df["verification_status"] = (
        offers_df["verification_status"]
        .fillna("unverified")
        .astype(str)
        .str.strip()
        .str.lower()
    )
    offers_df["verification_source_type"] = (
        offers_df["source_type"]
        .fillna("unknown_source")
        .astype(str)
        .str.strip()
        .str.lower()
    )
    offers_df["verification_url_status"] = (
        offers_df["url_status"]
        .fillna("requires_manual_review")
        .astype(str)
        .str.strip()
        .str.lower()
    )
    offers_df["final_verification_status"] = offers_df.apply(
        lambda row: _resolve_final_verification_status(
            row["verification_status"],
            row["verification_source_type"],
            row["verification_url_status"],
        ),
        axis=1,
    )
    offers_df["verification_scope"] = offers_df[
        "final_verification_status"
    ].map(
        {
            "verified": "merchant_offer",
            "aggregator_matched": "aggregator_only",
        }
    ).fillna("not_verified")
    offers_df = offers_df.drop(
        columns=["product_id", "source_type", "url_status"]
    )

    offers_df["merchant_verification_reason"] = ""
    offers_df["merchant_evidence_name"] = ""
    offers_df["merchant_final_url"] = ""

    waffari_rows = _load_waffari_candidate_rows(
        catalog=catalog,
        mapping_df=mapping_df,
        output_columns=list(offers_df.columns),
    )
    if not waffari_rows.empty:
        offers_df = pd.concat(
            [offers_df, waffari_rows], ignore_index=True
        )

    return offers_df

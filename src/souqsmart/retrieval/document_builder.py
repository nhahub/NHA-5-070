
import json
from pathlib import Path
from typing import Any

import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data


PROJECT_ROOT = Path(__file__).resolve().parents[3]

OUTPUT_PATH = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "product_documents.jsonl"
)


def clean_value(value: Any) -> Any:
    """
    Convert missing scalar values (None, NaN, pd.NA) into None.
    Preserve valid values.
    """

    if value is None:
        return None

    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    return value


def build_product_document(
    canonical_product_id: str,
    product_offers: pd.DataFrame,
) -> dict:
    """
    Build one semantic document per canonical product.

    Product descriptions and specifications are included
    in the document text.

    Verified prices are retained as metadata for structured
    filtering, not as semantic text.
    """

    if product_offers.empty:
        raise ValueError(
            f"No offers found for product: {canonical_product_id}"
        )

    product = product_offers.iloc[0]

    # Extract product information
    name = clean_value(product["name"]) or "Unknown product"
    brand = clean_value(product["brand"]) or "Unknown"
    category = clean_value(product["category"]) or "Unknown"
    description = clean_value(product["description"]) or ""

    ram = clean_value(product["ram_gb"])
    storage = clean_value(product["storage_gb"])
    network = clean_value(product["network"])

    # Build semantic document text
    text_parts = [
        f"Product: {name}",
        f"Brand: {brand}",
        f"Category: {category}",
        f"Description: {description}",
    ]

    if ram is not None:
        text_parts.append(f"RAM: {ram} GB")

    if storage is not None:
        text_parts.append(f"Storage: {storage} GB")

    if network is not None:
        text_parts.append(f"Network: {network}")

    document_text = "\n".join(text_parts)

    # Keep verified offers only for price metadata
    verified_offers = product_offers[
        product_offers["final_verification_status"] == "verified"
    ].copy()

    verified_prices = verified_offers["price"].dropna()

    # Build base metadata
    metadata = {
        "canonical_product_id": str(canonical_product_id),
        "name": str(name),
        "brand": str(brand),
        "category": str(category),
        "document_type": "product",
        "source_type": "product_catalog",
        "verified_offer_count": int(len(verified_prices)),
        "has_verified_price": bool(not verified_prices.empty),
    }

    # Add available specifications
    if ram is not None:
        metadata["ram_gb"] = float(ram)

    if storage is not None:
        metadata["storage_gb"] = float(storage)

    if network is not None:
        metadata["network"] = str(network)

    # Add verified price range only when available
    if not verified_prices.empty:
        metadata["min_verified_price_egp"] = float(
            verified_prices.min()
        )

        metadata["max_verified_price_egp"] = float(
            verified_prices.max()
        )

    return {
        "document_id": f"product::{canonical_product_id}",
        "text": document_text,
        "metadata": metadata,
    }


def build_product_documents() -> list[dict]:
    """
    Build semantic documents from the product catalog.

    Products are grouped by canonical_product_id,
    producing one document per canonical product.
    """

    offers = load_recommendation_data()

    if offers.empty:
        raise ValueError("Product catalog contains no offers.")

    required_columns = {
        "canonical_product_id",
        "name",
        "brand",
        "category",
        "description",
        "ram_gb",
        "storage_gb",
        "network",
        "price",
        "final_verification_status",
    }

    missing_columns = required_columns - set(offers.columns)

    if missing_columns:
        raise ValueError(
            f"Missing required columns: {sorted(missing_columns)}"
        )

    documents = []

    grouped_products = offers.groupby(
        "canonical_product_id",
        sort=True,
    )

    for canonical_id, product_offers in grouped_products:

        document = build_product_document(
            canonical_product_id=canonical_id,
            product_offers=product_offers,
        )

        documents.append(document)

    return documents


def save_product_documents(
    documents: list[dict],
    output_path: Path = OUTPUT_PATH,
) -> None:
    """
    Save product documents in JSON Lines format.
    Each line represents one independent product document.
    """

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with output_path.open(
        "w",
        encoding="utf-8",
    ) as file:

        for document in documents:
            file.write(
                json.dumps(
                    document,
                    ensure_ascii=False,
                )
                + "\n"
            )


def main():
    documents = build_product_documents()

    save_product_documents(documents)

    print("Product document generation completed.")
    print(f"Documents generated: {len(documents)}")
    print(f"Output file: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()


import json
from pathlib import Path

from souqsmart.data.schema import Product


PROJECT_ROOT = Path(__file__).resolve().parents[3]
CATALOG_PATH = PROJECT_ROOT / "data" / "raw" / "products.json"


def load_catalog() -> list[Product]:
    """Load and validate products from the JSON catalog."""

    if not CATALOG_PATH.exists():
        raise FileNotFoundError(
            f"Product catalog not found: {CATALOG_PATH}"
        )

    with CATALOG_PATH.open("r", encoding="utf-8") as file:
        raw_products = json.load(file)

    if not isinstance(raw_products, list):
        raise ValueError("Catalog must contain a JSON list.")

    products = [Product.model_validate(item) for item in raw_products]

    product_ids = [product.product_id for product in products]

    if len(product_ids) != len(set(product_ids)):
        raise ValueError("Duplicate product IDs found in catalog.")

    return products

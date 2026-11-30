import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests


BASE_URL = "https://waffari.com/api/public/v1"
SEARCH_QUERIES = [
    "Samsung Galaxy A17 4GB 128GB",
    "Samsung Galaxy A17",
]
SEARCH_LIMIT = 20
TIMEOUT = 30

ROOT = Path(__file__).resolve().parents[3]
OUTPUT_DIR = ROOT / "data" / "raw" / "waffari"


def save_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def extract_products(payload):
    """Extract product records without modifying the saved raw response."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]

    if not isinstance(payload, dict):
        return []

    if payload.get("id"):
        return [payload]

    for key in ("products", "results", "items", "data"):
        value = payload.get(key)

        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]

        if isinstance(value, dict):
            found = extract_products(value)
            if found:
                return found

    return []


def safe_filename(value):
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value))
    return value[:100] or "unknown"


def main():
    session = requests.Session()
    session.headers.update({"Accept": "application/json"})

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = OUTPUT_DIR / run_id
    search_dir = run_dir / "search"
    details_dir = run_dir / "products"

    run_dir.mkdir(parents=True, exist_ok=True)

    products_by_id = {}
    errors = []

    print(f"Starting Waffari ingestion: {run_id}")

    for index, query in enumerate(SEARCH_QUERIES, start=1):
        print(f"\n[{index}/{len(SEARCH_QUERIES)}] Searching: {query}")

        try:
            response = session.get(
                f"{BASE_URL}/search",
                params={"q": query, "limit": SEARCH_LIMIT},
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()

            # Save the API response exactly as returned (JSON structure).
            filename = f"search_{index}_{safe_filename(query)}.json"
            save_json(search_dir / filename, payload)

            products = extract_products(payload)

            for product in products:
                product_id = product.get("id")
                if product_id:
                    products_by_id[str(product_id)] = product

            print(f"Saved search response. Products identified: {len(products)}")

        except Exception as exc:
            message = f"Search failed for '{query}': {exc}"
            errors.append(message)
            print(message)

    print(f"\nUnique product IDs found: {len(products_by_id)}")

    detail_success = 0

    for index, product_id in enumerate(sorted(products_by_id), start=1):
        print(f"[{index}/{len(products_by_id)}] Fetching: {product_id}")

        try:
            response = session.get(
                f"{BASE_URL}/products/{quote(product_id, safe='')}",
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            payload = response.json()

            save_json(
                details_dir / f"{safe_filename(product_id)}.json",
                payload,
            )
            detail_success += 1

        except Exception as exc:
            message = f"Product detail failed for '{product_id}': {exc}"
            errors.append(message)
            print(message)

    manifest = {
        "run_id": run_id,
        "source": "Waffari Public API",
        "base_url": BASE_URL,
        "search_queries": SEARCH_QUERIES,
        "search_limit": SEARCH_LIMIT,
        "unique_product_ids": sorted(products_by_id),
        "search_products_identified": len(products_by_id),
        "detail_success_count": detail_success,
        "errors": errors,
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    save_json(run_dir / "manifest.json", manifest)

    print("\nIngestion completed.")
    print(f"Search products: {len(products_by_id)}")
    print(f"Product details saved: {detail_success}")
    print(f"Errors: {len(errors)}")
    print(f"Output: {run_dir}")

    if not products_by_id or detail_success == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()

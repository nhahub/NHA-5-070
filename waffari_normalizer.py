import csv
import re
from pathlib import Path
from collections import Counter
import json


RUN_ID = "20261129T224432Z"
INPUT_DIR = Path("data/raw/waffari") / RUN_ID / "products"
OUTPUT_DIR = Path("data/processed")

TARGET = {
    "ram_gb": 4,
    "storage_gb": 128,
    "network": "4G",
    "brand": "samsung",
    "model": "a17",
}


def extract_specs(text):
    text = str(text or "").lower()
    specs = {"ram_gb": None, "storage_gb": None, "network": None}

    ram_patterns = [
        r"(\d{1,2})\s*gb\s*ram\b",
        r"\bram\s*[:/-]?\s*(\d{1,2})\s*gb\b",
    ]

    for pattern in ram_patterns:
        match = re.search(pattern, text)
        if match:
            specs["ram_gb"] = int(match.group(1))
            break

    gb_values = [
        int(value)
        for value in re.findall(r"(?<!\d)(\d{1,3})\s*gb\b", text)
    ]

    remaining = gb_values.copy()
    if specs["ram_gb"] is not None:
        try:
            remaining.remove(specs["ram_gb"])
        except ValueError:
            pass

    storage_patterns = [
        r"(\d{2,4})\s*gb\s*(?:rom|storage)\b",
        r"\b(?:storage|rom)\s*[:/-]?\s*(\d{2,4})\s*gb\b",
    ]

    for pattern in storage_patterns:
        match = re.search(pattern, text)
        if match:
            specs["storage_gb"] = int(match.group(1))
            break

    if specs["storage_gb"] is None:
        capacities = [value for value in remaining if value >= 32]
        if len(set(capacities)) == 1:
            specs["storage_gb"] = capacities[0]

    if specs["ram_gb"] is None:
        plausible_ram = [
            value for value in gb_values
            if value in (2, 3, 4, 6, 8, 12, 16, 24)
        ]
        if len(set(plausible_ram)) == 1:
            specs["ram_gb"] = plausible_ram[0]

    networks = re.findall(r"(?<![a-z0-9])(4g|5g)(?![a-z0-9])", text)
    networks = list(dict.fromkeys(value.upper() for value in networks))
    if len(networks) == 1:
        specs["network"] = networks[0]

    return specs


def compare_specs(title_specs, url_specs):
    conflicts = []
    for field in ("ram_gb", "storage_gb", "network"):
        title_value = title_specs[field]
        url_value = url_specs[field]
        if (
            title_value is not None
            and url_value is not None
            and title_value != url_value
        ):
            conflicts.append(field)
    return conflicts


def classify_product_identity(product_name, source_brand, source_model):
    """Conservatively verify that a source record identifies Samsung Galaxy A17."""
    name = str(product_name or "").strip().lower()
    brand = str(source_brand or "").strip().lower()
    model = str(source_model or "").strip().lower()

    # Explicit brand metadata takes precedence; conflicting brand is a rejection.
    if brand and "samsung" not in brand:
        return "NOT_MATCH"

    title_has_samsung = bool(re.search(r"\bsamsung\b", name))
    if not brand and not title_has_samsung:
        return "REVIEW_REQUIRED"

    # A clearly identified different Galaxy A-series model is not the target.
    other_title_model = re.search(r"\bgalaxy\s+a(\d{1,2})\b", name)
    if other_title_model and other_title_model.group(1) != "17":
        return "NOT_MATCH"

    if model:
        # The model field must identify A17 explicitly; unknown model strings
        # are not accepted based on RAM/storage/network similarity.
        model_match = bool(
            re.search(r"(?<![a-z0-9])(?:galaxy\s*)?a17(?![a-z0-9])", model)
        )
        if not model_match:
            return "NOT_MATCH"

    title_has_target = bool(re.search(r"\bgalaxy\s+a17\b", name))
    model_has_target = bool(
        re.search(r"(?<![a-z0-9])(?:galaxy\s*)?a17(?![a-z0-9])", model)
    )

    if title_has_target or model_has_target:
        return "MATCH"

    return "REVIEW_REQUIRED"


def classify(title_specs, url_specs, conflicts, in_stock,
             product_name="", source_brand="", source_model=""):
    identity_status = classify_product_identity(
        product_name, source_brand, source_model
    )
    if identity_status != "MATCH":
        return "NOT_MATCH" if identity_status == "NOT_MATCH" else "REVIEW_REQUIRED"

    if conflicts:
        return "REVIEW_REQUIRED"

    for field in ("ram_gb", "storage_gb", "network"):
        values = [
            value for value in (title_specs.get(field), url_specs.get(field))
            if value is not None
        ]

        if any(value != TARGET[field] for value in values):
            return "NOT_MATCH"
        if not values:
            return "REVIEW_REQUIRED"

    # Availability is recorded independently; it does not establish identity.
    return "MATCH_CANDIDATE"


def main():
    if not INPUT_DIR.exists():
        raise FileNotFoundError(f"Input directory not found: {INPUT_DIR}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = []

    for path in sorted(INPUT_DIR.glob("*.json")):
        product = json.loads(path.read_text(encoding="utf-8-sig"))

        for offer in product.get("offers") or []:
            title = product.get("name") or ""
            source_brand = product.get("brand") or ""
            source_model = product.get("model") or ""
            url = offer.get("url") or ""

            title_specs = extract_specs(title)
            url_specs = extract_specs(url)
            conflicts = compare_specs(title_specs, url_specs)

            identity_status = classify_product_identity(
                title, source_brand, source_model
            )
            status = classify(
                title_specs,
                url_specs,
                conflicts,
                offer.get("inStock"),
                product_name=title,
                source_brand=source_brand,
                source_model=source_model,
            )

            rows.append({
                "source": "Waffari",
                "source_product_id": product.get("id"),
                "product_name": title,
                "source_brand": source_brand,
                "source_model": source_model,
                "identity_status": identity_status,
                "title_ram_gb": title_specs["ram_gb"],
                "title_storage_gb": title_specs["storage_gb"],
                "title_network": title_specs["network"],
                "url_ram_gb": url_specs["ram_gb"],
                "url_storage_gb": url_specs["storage_gb"],
                "url_network": url_specs["network"],
                "conflict_fields": "|".join(conflicts),
                "canonical_product_id": (
                    "PHN-051" if status == "MATCH_CANDIDATE" else ""
                ),
                "match_status": status,
                "store": offer.get("storeName") or offer.get("store"),
                "price": offer.get("price"),
                "currency": product.get("currency"),
                "availability": (
                    "available" if offer.get("inStock") is True
                    else "out_of_stock" if offer.get("inStock") is False
                    else "unknown"
                ),
                "price_checked_at": offer.get("checkedAt"),
                "source_url": url,
                "verification_status": "UNVERIFIED",
            })

    output_file = OUTPUT_DIR / f"waffari_normalized_audit_{RUN_ID}.csv"
    fieldnames = list(rows[0].keys()) if rows else []

    with output_file.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    counts = Counter(row["match_status"] for row in rows)
    print("\n=== WAFFARI NORMALIZATION AUDIT ===")
    print(f"Total offers: {len(rows)}")
    for status, count in sorted(counts.items()):
        print(f"{status}: {count}")

    print("\n=== POTENTIAL PHN-051 MATCHES ===")
    for row in rows:
        if row["match_status"] in ("MATCH_CANDIDATE", "REVIEW_REQUIRED"):
            print(
                f'{row["store"]} | {row["price"]} EGP | '
                f'{row["product_name"]} | {row["match_status"]} | '
                f'Identity: {row["identity_status"]} | '
                f'Conflicts: {row["conflict_fields"] or "None"}'
            )

    print(f"\nOutput saved: {output_file}")


if __name__ == "__main__":
    main()

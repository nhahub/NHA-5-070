
import json
from pathlib import Path

import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data


BASE_DIR = Path(__file__).resolve().parents[1]
JUDGMENTS_PATH = BASE_DIR / "tests" / "preference_judgments.json"

REQUIRED_QUERIES = {"Q1", "Q2", "Q3", "Q4", "Q5"}

RAM_GRADE_MAPPING = {
    12.0: 3,
    8.0: 2,
}

QUERY_GRADING_RULES = {
    "Q1": "RAM_PREFERENCE",
    "Q2": "RAM_PREFERENCE",
    "Q3": "HARD_CONSTRAINTS_ONLY",
    "Q4": "RAM_PREFERENCE",
    "Q5": "RAM_AND_NETWORK_PREFERENCES",
}


def normalize_network(value):
    if pd.isna(value):
        return None

    return str(value).strip().upper()


def load_reference_judgments():
    if not JUDGMENTS_PATH.exists():
        raise FileNotFoundError(
            f"Preference judgments file not found: {JUDGMENTS_PATH}"
        )

    with open(JUDGMENTS_PATH, "r", encoding="utf-8") as file:
        judgments = json.load(file)

    if not isinstance(judgments, dict):
        raise ValueError("The JSON root must be an object.")

    return judgments


def load_unique_catalog():
    df = load_recommendation_data()

    required_columns = {
        "canonical_product_id",
        "ram_gb",
        "storage_gb",
        "network",
    }

    missing_columns = required_columns - set(df.columns)

    if missing_columns:
        raise ValueError(
            f"Catalog is missing required columns: {sorted(missing_columns)}"
        )

    products = df[
        [
            "canonical_product_id",
            "ram_gb",
            "storage_gb",
            "network",
        ]
    ].copy()

    products["ram_gb"] = pd.to_numeric(
        products["ram_gb"], errors="coerce"
    )

    products["storage_gb"] = pd.to_numeric(
        products["storage_gb"], errors="coerce"
    )

    products["network"] = products["network"].apply(normalize_network)

    # One row per canonical product.
    products = products.drop_duplicates(
        subset="canonical_product_id"
    ).copy()

    return products


def get_eligible_products(products, hard_constraints):
    eligible = products.copy()

    min_ram = hard_constraints.get("min_ram_gb")
    min_storage = hard_constraints.get("min_storage_gb")
    required_network = hard_constraints.get("network")

    if min_ram is not None:
        eligible = eligible[
            eligible["ram_gb"].notna()
            & (eligible["ram_gb"] >= float(min_ram))
        ]

    if min_storage is not None:
        eligible = eligible[
            eligible["storage_gb"].notna()
            & (eligible["storage_gb"] >= float(min_storage))
        ]

    if required_network is not None:
        eligible = eligible[
            eligible["network"] == normalize_network(required_network)
        ]

    return eligible.copy()


def expected_grade(product, query_id):
    rule = QUERY_GRADING_RULES.get(query_id)

    if rule is None:
        raise ValueError(
            f"No grading rule defined for {query_id}"
        )

    ram = product["ram_gb"]
    network = product["network"]

    if pd.isna(ram):
        return None

    if rule == "HARD_CONSTRAINTS_ONLY":
        return 3

    if rule == "RAM_PREFERENCE":
        return RAM_GRADE_MAPPING.get(float(ram))

    if rule == "RAM_AND_NETWORK_PREFERENCES":
        ram_preference = float(ram) >= 12.0
        network_preference = network == "5G"

        if ram_preference and network_preference:
            return 3

        if ram_preference or network_preference:
            return 2

        return 1

    raise ValueError(f"Unsupported grading rule: {rule}")


def validate_query(query_id, query_data, products):
    print(f"\n{query_id}")
    print("-" * 45)

    errors = []

    hard_constraints = query_data.get("hard_constraints", {})
    judgments = query_data.get("judgments", [])

    eligible = get_eligible_products(
        products,
        hard_constraints,
    )

    eligible_ids = set(
        eligible["canonical_product_id"].astype(str)
    )

    judged_ids_list = [
        str(item.get("product_id"))
        for item in judgments
    ]

    judged_ids = set(judged_ids_list)

    missing_products = sorted(eligible_ids - judged_ids)
    unexpected_products = sorted(judged_ids - eligible_ids)

    duplicate_ids = sorted(
        product_id
        for product_id in set(judged_ids_list)
        if judged_ids_list.count(product_id) > 1
    )

    grade_errors = []

    catalog_by_id = eligible.set_index("canonical_product_id")

    for judgment in judgments:
        product_id = str(judgment.get("product_id"))
        actual_grade = judgment.get("grade")

        if product_id not in eligible_ids:
            continue

        product = catalog_by_id.loc[product_id]
        expected = expected_grade(product, query_id)

        if expected is None:
            grade_errors.append(
                f"{product_id}: cannot determine expected grade"
            )
            continue

        if actual_grade != expected:
            grade_errors.append(
                f"{product_id}: expected {expected}, got {actual_grade}"
            )

    grade_distribution = {}

    for item in judgments:
        grade = item.get("grade")
        grade_distribution[grade] = (
            grade_distribution.get(grade, 0) + 1
        )

    if missing_products:
        errors.append("Missing products")

    if unexpected_products:
        errors.append("Unexpected products")

    if duplicate_ids:
        errors.append("Duplicate IDs")

    if grade_errors:
        errors.append("Grade errors")

    print(f"Eligible products: {len(eligible_ids)}")
    print(f"Judged products: {len(judged_ids_list)}")
    print(f"Grade distribution: {grade_distribution}")
    print(f"Missing products: {len(missing_products)}")
    print(f"Unexpected products: {len(unexpected_products)}")
    print(f"Duplicate IDs: {len(duplicate_ids)}")
    print(f"Grade errors: {len(grade_errors)}")

    if missing_products:
        print("Missing IDs:", missing_products)

    if unexpected_products:
        print("Unexpected IDs:", unexpected_products)

    if duplicate_ids:
        print("Duplicate IDs:", duplicate_ids)

    if grade_errors:
        for error in grade_errors:
            print(" -", error)

    if errors:
        print("STATUS: FAILED")
        return False

    print("STATUS: PASSED")
    return True


def main():
    print("\nPREFERENCE JUDGMENTS VALIDATION")
    print("=" * 55)

    try:
        judgments_data = load_reference_judgments()
        products = load_unique_catalog()

        actual_queries = set(judgments_data.keys())

        missing_queries = REQUIRED_QUERIES - actual_queries
        unexpected_queries = actual_queries - REQUIRED_QUERIES

        if missing_queries:
            print("Missing queries:", sorted(missing_queries))

        if unexpected_queries:
            print("Unexpected queries:", sorted(unexpected_queries))

        if missing_queries or unexpected_queries:
            print("\nOVERALL STATUS: VALIDATION FAILED")
            return

        passed_queries = 0

        for query_id in sorted(REQUIRED_QUERIES):
            query_data = judgments_data[query_id]

            if not isinstance(query_data, dict):
                print(f"\nERROR: {query_id} must contain an object.")
                continue

            if query_id not in QUERY_GRADING_RULES:
                print(f"\nERROR: No grading rule defined for {query_id}")
                continue

            if validate_query(query_id, query_data, products):
                passed_queries += 1

        print("\n" + "=" * 55)
        print(f"Queries validated: {len(REQUIRED_QUERIES)}")

        if passed_queries == len(REQUIRED_QUERIES):
            print("OVERALL STATUS: VALIDATION PASSED")
        else:
            print("OVERALL STATUS: VALIDATION FAILED")

    except Exception as error:
        print(f"\nVALIDATION ERROR: {error}")
        print("OVERALL STATUS: VALIDATION FAILED")


if __name__ == "__main__":
    main()

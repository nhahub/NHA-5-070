import csv
import math
import time
from pathlib import Path

import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.retrieval.retriever import retrieve_products


TEST_CASES = [
    {
        "id": "Q1",
        "query": "I need a phone with high RAM, plenty of storage and 5G connectivity",
        "min_ram": 8,
        "min_storage": 256,
        "required_network": "5G",
        "preferred_network": None,
    },
    {
        "id": "Q2",
        "query": "Find me a future-proof smartphone for multitasking and storing lots of files",
        "min_ram": 8,
        "min_storage": 256,
        "required_network": None,
        "preferred_network": None,
    },
    {
        "id": "Q3",
        "query": "I want a 5G phone with at least 8GB memory and enough space for apps and media",
        "min_ram": 8,
        "min_storage": 128,
        "required_network": "5G",
        "preferred_network": None,
    },
    {
        "id": "Q4",
        "query": "Show smartphones suitable for heavy app usage with large internal storage and 5G",
        "min_ram": 8,
        "min_storage": 256,
        "required_network": "5G",
        "preferred_network": None,
    },
    {
        "id": "Q5",
        "query": "Recommend phones with strong memory capacity, generous storage and fast mobile connectivity",
        "min_ram": 8,
        "min_storage": 256,
        "required_network": None,
        "preferred_network": "5G",
    },
]

TOP_K_VALUES = [5, 10]
RETRIEVAL_LIMIT = 44


def numeric_value(value):
    if value is None or pd.isna(value):
        return None

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_network(value):
    if value is None or pd.isna(value):
        return None

    return str(value).strip().upper()


def relevance_grade(product, case):
    """
    Return:
        3    = hard requirements and preferences satisfied
        2    = hard requirements satisfied, optional preference not met
        0    = at least one hard requirement violated
        None = insufficient information
    """

    ram = numeric_value(product.get("ram_gb"))
    storage = numeric_value(product.get("storage_gb"))
    network = normalize_network(product.get("network"))

    unknown = False

    # Mandatory RAM requirement
    if ram is None:
        unknown = True
    elif ram < case["min_ram"]:
        return 0

    # Mandatory storage requirement
    if storage is None:
        unknown = True
    elif storage < case["min_storage"]:
        return 0

    # Mandatory network requirement
    required_network = case["required_network"]

    if required_network is not None:
        if network is None:
            unknown = True
        elif network != required_network:
            return 0

    if unknown:
        return None

    # Optional network preference
    preferred_network = case["preferred_network"]

    if preferred_network is not None:
        if network is None:
            return None

        if network != preferred_network:
            return 2

    return 3


def build_catalog_grades(catalog, case):
    products = (
        catalog.drop_duplicates("canonical_product_id")
        .to_dict("records")
    )

    grades = {}

    for product in products:
        product_id = product["canonical_product_id"]
        grades[product_id] = relevance_grade(product, case)

    return grades


def dcg_at_k(grades, k):
    """
    DCG using exponential gain:
    gain = 2^relevance - 1
    """

    score = 0.0

    for rank, grade in enumerate(grades[:k], start=1):
        if grade is None:
            grade = 0

        gain = (2 ** grade) - 1
        score += gain / math.log2(rank + 1)

    return score


def ndcg_at_k(retrieved_ids, catalog_grades, k):
    actual_grades = [
        catalog_grades.get(product_id)
        for product_id in retrieved_ids
    ]

    actual_dcg = dcg_at_k(actual_grades, k)

    known_grades = [
        grade
        for grade in catalog_grades.values()
        if grade is not None
    ]

    ideal_grades = sorted(known_grades, reverse=True)
    ideal_dcg = dcg_at_k(ideal_grades, k)

    if ideal_dcg == 0:
        return 0.0

    return actual_dcg / ideal_dcg


def evaluate_case(catalog, case):
    catalog_grades = build_catalog_grades(catalog, case)

    ground_truth_relevant = {
        product_id
        for product_id, grade in catalog_grades.items()
        if grade is not None and grade >= 2
    }

    unknown_ids = {
        product_id
        for product_id, grade in catalog_grades.items()
        if grade is None
    }

    start = time.perf_counter()

    results = retrieve_products(
        query=case["query"],
        top_k=RETRIEVAL_LIMIT,
    )

    latency = time.perf_counter() - start

    retrieved_ids = [
        item["metadata"].get("canonical_product_id")
        for item in results
    ]

    retrieved_grades = [
        catalog_grades.get(product_id)
        for product_id in retrieved_ids
    ]

    first_relevant_rank = next(
        (
            rank
            for rank, grade in enumerate(retrieved_grades, start=1)
            if grade is not None and grade >= 2
        ),
        None,
    )

    mrr = (
        1 / first_relevant_rank
        if first_relevant_rank is not None
        else 0.0
    )

    print("\n" + "=" * 90)
    print(f'{case["id"]}: {case["query"]}')
    print("=" * 90)

    print(f"Catalog products: {len(catalog_grades)}")
    print(f"Relevant products (grade >= 2): {len(ground_truth_relevant)}")
    print(f"Unknown catalog products: {len(unknown_ids)}")
    print(f"Retrieved products: {len(results)}")
    print(f"Retrieval latency: {latency:.4f} seconds")

    metrics = {}

    for k in TOP_K_VALUES:
        ndcg = ndcg_at_k(
            retrieved_ids,
            catalog_grades,
            k,
        )

        metrics[f"ndcg_at_{k}"] = ndcg

        print(f"NDCG@{k}: {ndcg:.4f}")

    first_relevant_rank_value = (
        first_relevant_rank
        if first_relevant_rank is not None
        else ""
    )

    print(f"First relevant rank: {first_relevant_rank_value}")
    print(f"MRR: {mrr:.4f}")

    print("\nTOP 10 RESULTS:")

    for rank, item in enumerate(results[:10], start=1):
        metadata = item["metadata"]
        product_id = metadata.get("canonical_product_id")
        grade = catalog_grades.get(product_id)

        grade_label = (
            "UNKNOWN"
            if grade is None
            else str(grade)
        )

        print(
            f'{rank:02d}. {metadata.get("name")} | '
            f'ID={product_id} | '
            f'RAM={metadata.get("ram_gb")} | '
            f'Storage={metadata.get("storage_gb")} | '
            f'Network={metadata.get("network")} | '
            f'Grade={grade_label}'
        )

    return {
        "test_id": case["id"],
        "query": case["query"],
        "catalog_products": len(catalog_grades),
        "ground_truth_relevant": len(ground_truth_relevant),
        "catalog_unknown": len(unknown_ids),
        "retrieved_products": len(results),
        "retrieval_latency_seconds": latency,
        **metrics,
        "first_relevant_rank": first_relevant_rank_value,
        "mrr": mrr,
    }


def main():
    catalog = load_recommendation_data()

    all_results = []

    for case in TEST_CASES:
        all_results.append(
            evaluate_case(catalog, case)
        )

    print("\n" + "=" * 90)
    print("FINAL GRADED RELEVANCE SUMMARY")
    print("=" * 90)

    for result in all_results:
        print(
            f'{result["test_id"]} | '
            f'NDCG@5={result["ndcg_at_5"]:.4f} | '
            f'NDCG@10={result["ndcg_at_10"]:.4f} | '
            f'MRR={result["mrr"]:.4f} | '
            f'Latency={result["retrieval_latency_seconds"]:.3f}s'
        )

    output_path = Path("outputs/graded_relevance_evaluation.csv")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=all_results[0].keys(),
        )

        writer.writeheader()
        writer.writerows(all_results)

    print(f"\nResults saved to: {output_path}")


if __name__ == "__main__":
    main()

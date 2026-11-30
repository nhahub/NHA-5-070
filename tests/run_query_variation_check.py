import csv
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
        "explicit_requirements": "RAM >= 8GB, storage >= 256GB, 5G",
        "evaluation_assumptions": "None",
    },
    {
        "id": "Q2",
        "query": "Find me a future-proof smartphone for multitasking and storing lots of files",
        "min_ram": 8,
        "min_storage": 256,
        "required_network": None,
        "explicit_requirements": "No numeric or network constraints",
        "evaluation_assumptions": "RAM >= 8GB and storage >= 256GB",
    },
    {
        "id": "Q3",
        "query": "I want a 5G phone with at least 8GB memory and enough space for apps and media",
        "min_ram": 8,
        "min_storage": 128,
        "required_network": "5G",
        "explicit_requirements": "RAM >= 8GB and 5G",
        "evaluation_assumptions": "Storage >= 128GB",
    },
    {
        "id": "Q4",
        "query": "Show smartphones suitable for heavy app usage with large internal storage and 5G",
        "min_ram": 8,
        "min_storage": 256,
        "required_network": "5G",
        "explicit_requirements": "5G",
        "evaluation_assumptions": "RAM >= 8GB and storage >= 256GB",
    },
    {
        "id": "Q5",
        "query": "Recommend phones with strong memory capacity, generous storage and fast mobile connectivity",
        "min_ram": 8,
        "min_storage": 256,
        "required_network": None,
        "preferred_network": "5G",
        "explicit_requirements": "No numeric or specific network constraints",
        "evaluation_assumptions": "RAM >= 8GB and storage >= 256GB; 5G is a preference, not a hard requirement",
    },
]


TOP_K_VALUES = [5, 10]
RETRIEVAL_LIMIT = 44


def numeric_value(value):
    """Convert a catalog or metadata value to a number, or None."""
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


def is_relevant(product, case):
    """
    Return:
        True  = satisfies all hard evaluation criteria
        False = violates at least one known hard criterion
        None  = insufficient data to decide
    """

    unknown = False

    ram = numeric_value(product.get("ram_gb"))
    storage = numeric_value(product.get("storage_gb"))
    network = normalize_network(product.get("network"))

    # RAM
    if ram is None:
        unknown = True
    elif ram < case["min_ram"]:
        return False

    # Storage
    if storage is None:
        unknown = True
    elif storage < case["min_storage"]:
        return False

    # Required network, if explicitly required
    required_network = case.get("required_network")

    if required_network is not None:
        if network is None:
            unknown = True
        elif network != required_network:
            return False

    if unknown:
        return None

    return True


def build_ground_truth(catalog, case):
    """Build relevance labels independently from the Retriever."""

    products = (
        catalog.drop_duplicates("canonical_product_id")
        .to_dict("records")
    )

    labels = {}

    for product in products:
        product_id = product["canonical_product_id"]
        labels[product_id] = is_relevant(product, case)

    relevant_ids = {
        product_id
        for product_id, status in labels.items()
        if status is True
    }

    unknown_ids = {
        product_id
        for product_id, status in labels.items()
        if status is None
    }

    return labels, relevant_ids, unknown_ids


def calculate_metrics(retrieved_ids, relevant_ids, k):
    """Calculate ranking metrics against catalog Ground Truth."""

    top_results = retrieved_ids[:k]
    hits = sum(product_id in relevant_ids for product_id in top_results)

    precision = hits / k if k else 0.0

    recall = (
        hits / len(relevant_ids)
        if relevant_ids
        else 0.0
    )

    return precision, recall


def evaluate_case(catalog, case):
    labels, ground_truth, catalog_unknown = build_ground_truth(
        catalog,
        case,
    )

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

    retrieved_statuses = [
        labels.get(product_id)
        for product_id in retrieved_ids
    ]

    relevant_retrieved = sum(
        status is True for status in retrieved_statuses
    )

    unknown_retrieved = sum(
        status is None for status in retrieved_statuses
    )

    not_relevant_retrieved = sum(
        status is False for status in retrieved_statuses
    )

    first_relevant_rank = next(
        (
            rank
            for rank, product_id in enumerate(retrieved_ids, start=1)
            if product_id in ground_truth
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

    print(f'Explicit requirements: {case["explicit_requirements"]}')
    print(f'Evaluation assumptions: {case["evaluation_assumptions"]}')

    print(f"\nCatalog products: {len(labels)}")
    print(f"Ground Truth relevant: {len(ground_truth)}")
    print(f"Catalog unknown: {len(catalog_unknown)}")

    print(f"\nRetrieved products: {len(results)}")
    print(f"Relevant retrieved: {relevant_retrieved}")
    print(f"Not relevant retrieved: {not_relevant_retrieved}")
    print(f"Unknown retrieved: {unknown_retrieved}")

    print(f"\nRetrieval latency: {latency:.4f} seconds")

    metrics = {}

    for k in TOP_K_VALUES:
        precision, recall = calculate_metrics(
            retrieved_ids,
            ground_truth,
            k,
        )

        metrics[f"precision_at_{k}"] = precision
        metrics[f"recall_at_{k}"] = recall

        print(f"Precision@{k}: {precision:.2%}")
        print(f"Recall@{k}:    {recall:.2%}")

    print(f"First relevant rank: {first_relevant_rank}")
    print(f"MRR: {mrr:.4f}")

    print("\nTOP 10 RESULTS:")

    status_labels = {
        True: "RELEVANT",
        False: "NOT RELEVANT",
        None: "UNKNOWN",
    }

    for rank, item in enumerate(results[:10], start=1):
        metadata = item["metadata"]
        product_id = metadata.get("canonical_product_id")
        status = labels.get(product_id)

        print(
            f'{rank:02d}. {metadata.get("name")} | '
            f'ID={product_id} | '
            f'RAM={metadata.get("ram_gb")} | '
            f'Storage={metadata.get("storage_gb")} | '
            f'Network={metadata.get("network")} | '
            f'{status_labels[status]}'
        )

    return {
        "test_id": case["id"],
        "query": case["query"],
        "explicit_requirements": case["explicit_requirements"],
        "evaluation_assumptions": case["evaluation_assumptions"],
        "catalog_products": len(labels),
        "ground_truth_relevant": len(ground_truth),
        "catalog_unknown": len(catalog_unknown),
        "retrieved_products": len(results),
        "relevant_retrieved": relevant_retrieved,
        "not_relevant_retrieved": not_relevant_retrieved,
        "unknown_retrieved": unknown_retrieved,
        "retrieval_latency_seconds": latency,
        **metrics,
        "first_relevant_rank": first_relevant_rank,
        "mrr": mrr,
    }


def main():
    catalog = load_recommendation_data()

    all_results = []

    for case in TEST_CASES:
        result = evaluate_case(catalog, case)
        all_results.append(result)

    print("\n" + "=" * 90)
    print("FINAL QUERY-SPECIFIC EVALUATION SUMMARY")
    print("=" * 90)

    for result in all_results:
        print(
            f'{result["test_id"]} | '
            f'P@5={result["precision_at_5"]:.2%} | '
            f'R@5={result["recall_at_5"]:.2%} | '
            f'P@10={result["precision_at_10"]:.2%} | '
            f'R@10={result["recall_at_10"]:.2%} | '
            f'MRR={result["mrr"]:.4f} | '
            f'Latency={result["retrieval_latency_seconds"]:.3f}s'
        )

    output_path = Path("outputs/query_specific_evaluation.csv")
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

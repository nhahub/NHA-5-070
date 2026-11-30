
import json
from pathlib import Path
from time import perf_counter

import pandas as pd

from souqsmart.retrieval.retriever import retrieve_products


PROJECT_ROOT = Path(__file__).resolve().parents[3]

TEST_CASES_PATH = (
    PROJECT_ROOT
    / "tests"
    / "rag_test_cases.json"
)

OUTPUT_PATH = (
    PROJECT_ROOT
    / "outputs"
    / "rag_evaluation_results.csv"
)


def load_test_cases() -> list[dict]:
    """Load and validate RAG evaluation test cases."""

    if not TEST_CASES_PATH.exists():
        raise FileNotFoundError(
            f"Test cases file not found: {TEST_CASES_PATH}"
        )

    with TEST_CASES_PATH.open("r", encoding="utf-8") as file:
        test_cases = json.load(file)

    if not isinstance(test_cases, list) or not test_cases:
        raise ValueError("Test cases must be a non-empty list.")

    required_fields = {
        "test_id",
        "query",
        "top_k",
        "filters",
        "relevant_product_ids",
    }

    for case in test_cases:
        missing = required_fields - set(case)

        if missing:
            raise ValueError(
                f"{case.get('test_id', 'Unknown')}: "
                f"Missing fields: {sorted(missing)}"
            )

        if not isinstance(case["top_k"], int) or case["top_k"] < 1:
            raise ValueError(
                f"{case['test_id']}: top_k must be a positive integer."
            )

        if not isinstance(case["filters"], dict):
            raise ValueError(
                f"{case['test_id']}: filters must be a dictionary."
            )

        if not case["relevant_product_ids"]:
            raise ValueError(
                f"{case['test_id']}: Ground truth cannot be empty."
            )

        if len(case["relevant_product_ids"]) != len(
            set(case["relevant_product_ids"])
        ):
            raise ValueError(
                f"{case['test_id']}: Duplicate relevant product IDs."
            )

    return test_cases


def calculate_metrics(
    retrieved_ids: list[str],
    relevant_ids: list[str],
    k: int,
) -> dict:
    """Calculate Precision@K, returned precision, Recall@K and MRR."""

    relevant_set = set(relevant_ids)

    top_k_ids = retrieved_ids[:k]

    relevant_hits = [
        product_id
        for product_id in top_k_ids
        if product_id in relevant_set
    ]

    # Standard Precision@K uses K as the denominator.
    precision_at_k = len(relevant_hits) / k

    # Precision among the products actually returned.
    returned_precision = (
        len(relevant_hits) / len(top_k_ids)
        if top_k_ids
        else 0.0
    )

    recall_at_k = (
        len(relevant_hits) / len(relevant_set)
    )

    reciprocal_rank = 0.0

    for rank, product_id in enumerate(
        top_k_ids,
        start=1,
    ):
        if product_id in relevant_set:
            reciprocal_rank = 1 / rank
            break

    return {
        "precision_at_k": precision_at_k,
        "returned_precision": returned_precision,
        "recall_at_k": recall_at_k,
        "mrr": reciprocal_rank,
        "relevant_hits": len(relevant_hits),
    }


def evaluate_test_case(case: dict) -> dict:
    """Run retrieval and evaluate one test case."""

    start_time = perf_counter()

    results = retrieve_products(
        query=case["query"],
        top_k=case["top_k"],
        **case["filters"],
    )

    elapsed_seconds = perf_counter() - start_time

    retrieved_ids = [
        item["metadata"]["canonical_product_id"]
        for item in results
    ]

    relevant_ids = case["relevant_product_ids"]

    metrics = calculate_metrics(
        retrieved_ids=retrieved_ids,
        relevant_ids=relevant_ids,
        k=case["top_k"],
    )

    return {
        "test_id": case["test_id"],
        "query": case["query"],
        "top_k": case["top_k"],
        "retrieved_count": len(retrieved_ids),
        "expected_count": len(relevant_ids),
        "relevant_hits": metrics["relevant_hits"],
        "precision_at_k": metrics["precision_at_k"],
        "returned_precision": metrics["returned_precision"],
        "recall_at_k": metrics["recall_at_k"],
        "mrr": metrics["mrr"],
        "response_time_seconds": elapsed_seconds,
        "retrieved_product_ids": ", ".join(retrieved_ids),
    }


def evaluate_rag() -> pd.DataFrame:
    """Evaluate all test cases and save detailed results."""

    test_cases = load_test_cases()

    evaluation_results = []

    for case in test_cases:
        print(f"\nRunning {case['test_id']}...")

        result = evaluate_test_case(case)

        evaluation_results.append(result)

        print(
            f"Precision@{result['top_k']}: "
            f"{result['precision_at_k']:.4f}"
        )

        print(
            f"Precision among returned: "
            f"{result['returned_precision']:.4f}"
        )

        print(
            f"Recall@{result['top_k']}: "
            f"{result['recall_at_k']:.4f}"
        )

        print(f"MRR: {result['mrr']:.4f}")

        print(
            f"Response time: "
            f"{result['response_time_seconds']:.3f}s"
        )

    results_df = pd.DataFrame(evaluation_results)

    OUTPUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    results_df.to_csv(
        OUTPUT_PATH,
        index=False,
        encoding="utf-8-sig",
    )

    print("\n" + "=" * 55)
    print("RAG EVALUATION SUMMARY")
    print("=" * 55)

    print(
        f"Number of test cases: {len(results_df)}"
    )

    print(
        f"Average Precision@K: "
        f"{results_df['precision_at_k'].mean():.4f}"
    )

    print(
        f"Average Precision among returned: "
        f"{results_df['returned_precision'].mean():.4f}"
    )

    print(
        f"Average Recall@K: "
        f"{results_df['recall_at_k'].mean():.4f}"
    )

    print(
        f"Mean Reciprocal Rank: "
        f"{results_df['mrr'].mean():.4f}"
    )

    print(
        f"Average response time: "
        f"{results_df['response_time_seconds'].mean():.3f}s"
    )

    print(f"\nDetailed results saved to: {OUTPUT_PATH}")

    return results_df


if __name__ == "__main__":
    evaluate_rag()

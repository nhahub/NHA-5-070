
import csv
import time
from pathlib import Path

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.retrieval.retriever import retrieve_products
from souqsmart.retrieval.reranker import rerank_products

from run_reranker_comparison import (
    TEST_CASES,
    TOP_K_VALUES,
    build_catalog_grades,
    build_reranker_criteria,
    calculate_metrics,
)


CANDIDATE_LIMITS = [10, 20, 44]


def evaluate_candidate_pool(catalog, case, candidate_limit):

    catalog_grades = build_catalog_grades(catalog, case)
    criteria = build_reranker_criteria(case)

    # ----------------------------------------------
    # 1. Baseline retrieval
    # ----------------------------------------------

    start = time.perf_counter()

    baseline_results = retrieve_products(
        query=case["query"],
        top_k=candidate_limit,
    )

    retrieval_latency = time.perf_counter() - start

    baseline_ids = [
        item["metadata"].get("canonical_product_id")
        for item in baseline_results
    ]

    # ----------------------------------------------
    # 2. Reranking the same candidate pool
    # ----------------------------------------------

    start = time.perf_counter()

    reranked_results = rerank_products(
        products=baseline_results,
        criteria=criteria,
    )

    reranker_latency = time.perf_counter() - start

    reranked_ids = [
        item["metadata"].get("canonical_product_id")
        for item in reranked_results
    ]

    # ----------------------------------------------
    # 3. Evaluate both methods
    # ----------------------------------------------

    methods = [
        ("BASELINE", baseline_ids),
        ("RERANKER", reranked_ids),
    ]

    rows = []

    for method, product_ids in methods:

        row = {
            "test_id": case["id"],
            "candidate_limit": candidate_limit,
            "method": method,
            "retrieved_count": len(product_ids),
            "retrieval_latency_seconds": retrieval_latency,
            "reranker_latency_seconds": (
                reranker_latency if method == "RERANKER" else 0.0
            ),
        }

        for k in TOP_K_VALUES:
            row.update(
                calculate_metrics(
                    retrieved_ids=product_ids,
                    catalog_grades=catalog_grades,
                    k=k,
                )
            )

        rows.append(row)

    # ----------------------------------------------
    # 4. Print query-level results
    # ----------------------------------------------

    print(
        f"\n{case['id']} | Candidate pool: {candidate_limit}"
    )

    print(
        f"Retrieved: {len(baseline_results)} | "
        f"After reranking: {len(reranked_results)} | "
        f"Retrieval: {retrieval_latency:.4f}s | "
        f"Reranking: {reranker_latency:.6f}s"
    )

    for k in TOP_K_VALUES:

        print(f"\nMetrics @ {k}")

        for row in rows:

            print(
                f"{row['method']:<10} | "
                f"Precision={row[f'precision_at_{k}']:.4f} | "
                f"Recall={row[f'recall_at_{k}']:.4f} | "
                f"NDCG={row[f'ndcg_at_{k}']:.4f} | "
                f"Violations={row[f'violations_at_{k}']} | "
                f"Unknown={row[f'unknown_at_{k}']}"
            )

    return rows


def print_final_summary(all_results):

    print("\n" + "=" * 100)
    print("CANDIDATE POOL EXPERIMENT - FINAL SUMMARY")
    print("=" * 100)

    for candidate_limit in CANDIDATE_LIMITS:

        print(f"\nCandidate pool = {candidate_limit}")

        subset = [
            row
            for row in all_results
            if row["candidate_limit"] == candidate_limit
        ]

        for k in TOP_K_VALUES:

            print(f"\nMetrics @ {k}")

            for method in ["BASELINE", "RERANKER"]:

                method_rows = [
                    row
                    for row in subset
                    if row["method"] == method
                ]

                if not method_rows:
                    continue

                print(
                    f"{method:<10} | "
                    f"Precision={sum(r[f'precision_at_{k}'] for r in method_rows) / len(method_rows):.4f} | "
                    f"Recall={sum(r[f'recall_at_{k}'] for r in method_rows) / len(method_rows):.4f} | "
                    f"NDCG={sum(r[f'ndcg_at_{k}'] for r in method_rows) / len(method_rows):.4f} | "
                    f"Violations={sum(r[f'violations_at_{k}'] for r in method_rows) / len(method_rows):.2f}"
                )


def main():

    catalog = load_recommendation_data()

    all_results = []

    for candidate_limit in CANDIDATE_LIMITS:

        print("\n" + "#" * 100)
        print(f"RUNNING EXPERIMENT: CANDIDATE LIMIT = {candidate_limit}")
        print("#" * 100)

        for case in TEST_CASES:

            rows = evaluate_candidate_pool(
                catalog=catalog,
                case=case,
                candidate_limit=candidate_limit,
            )

            all_results.extend(rows)

    print_final_summary(all_results)

    # ----------------------------------------------
    # Save results
    # ----------------------------------------------

    output_path = Path(
        "outputs/candidate_pool_experiment.csv"
    )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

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

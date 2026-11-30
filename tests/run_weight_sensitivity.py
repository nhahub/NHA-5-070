
import time
from pathlib import Path

import pandas as pd

import souqsmart.retrieval.reranker as reranker_module
from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.retrieval.retriever import retrieve_products

from run_reranker_comparison import (
    TEST_CASES,
    CANDIDATE_POOL_SIZES,
    TOP_K_VALUES,
    build_catalog_grades,
    build_reranker_criteria,
    calculate_metrics,
    extract_product_ids,
)


WEIGHT_CONFIGS = [
    {"experiment": "W1", "semantic": 0.90, "preference": 0.10},
    {"experiment": "W2", "semantic": 0.80, "preference": 0.20},
    {"experiment": "W3", "semantic": 0.70, "preference": 0.30},
    {"experiment": "W4", "semantic": 0.60, "preference": 0.40},
]

OUTPUT_PATH = Path("outputs/weight_sensitivity_results.csv")


def evaluate_weight(case, catalog_grades, candidates, pool_size, config):
    pool = candidates[:pool_size]

    reranker_module.SEMANTIC_WEIGHT = config["semantic"]
    reranker_module.PREFERENCE_WEIGHT = config["preference"]

    start = time.perf_counter()

    results = reranker_module.rerank_products(
        products=pool,
        criteria=build_reranker_criteria(case),
        preferences=case["preferences"],
    )

    processing_time = time.perf_counter() - start
    product_ids = extract_product_ids(results)

    row = {
        "test_id": case["id"],
        "experiment": config["experiment"],
        "semantic_weight": config["semantic"],
        "preference_weight": config["preference"],
        "candidate_pool_size": pool_size,
        "retrieved_products": len(product_ids),
        "processing_latency_seconds": processing_time,
    }

    for k in TOP_K_VALUES:
        row.update(
            calculate_metrics(
                retrieved_ids=product_ids,
                catalog_grades=catalog_grades,
                k=k,
            )
        )

    return row


def main():
    catalog = load_recommendation_data()
    all_rows = []

    for case in TEST_CASES:
        print(f"\nEvaluating {case['id']}: {case['query']}")

        catalog_grades = build_catalog_grades(catalog, case)

        candidates = retrieve_products(
            query=case["query"],
            top_k=max(CANDIDATE_POOL_SIZES),
        )

        print(f"Retrieved candidates: {len(candidates)}")

        for pool_size in CANDIDATE_POOL_SIZES:
            for config in WEIGHT_CONFIGS:
                row = evaluate_weight(
                    case=case,
                    catalog_grades=catalog_grades,
                    candidates=candidates,
                    pool_size=pool_size,
                    config=config,
                )

                all_rows.append(row)

                print(
                    f"{config['experiment']} | "
                    f"Pool={pool_size} | "
                    f"NDCG@10={row['ndcg_at_10']:.4f}"
                )

    results_df = pd.DataFrame(all_rows)

    summary_df = (
        results_df
        .groupby(
            ["experiment", "semantic_weight",
             "preference_weight", "candidate_pool_size"],
            as_index=False,
        )[
            [
                "ndcg_at_5",
                "ndcg_at_10",
                "precision_at_10",
                "recall_at_10",
                "violations_at_10",
                "processing_latency_seconds",
            ]
        ]
        .mean()
    )

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    results_df.to_csv(
        OUTPUT_PATH,
        index=False,
        encoding="utf-8-sig",
    )

    summary_path = OUTPUT_PATH.with_name(
        "weight_sensitivity_summary.csv"
    )

    summary_df.to_csv(
        summary_path,
        index=False,
        encoding="utf-8-sig",
    )

    print("\nWEIGHT SENSITIVITY COMPLETED")
    print(summary_df.to_string(index=False))
    print(f"\nDetailed results: {OUTPUT_PATH}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()

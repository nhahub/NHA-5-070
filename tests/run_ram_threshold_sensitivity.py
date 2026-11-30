
import time
from pathlib import Path

import pandas as pd

import souqsmart.retrieval.reranker as reranker_module
import run_reranker_comparison as comparison

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.retrieval.retriever import retrieve_products


# --------------------------------------------------
# Experiment configuration
# --------------------------------------------------

RAM_THRESHOLDS = [8.0, 12.0, 16.0]

WEIGHT_CONFIGS = [
    {"experiment": "W1", "semantic": 0.90, "preference": 0.10},
    {"experiment": "W2", "semantic": 0.80, "preference": 0.20},
    {"experiment": "W3", "semantic": 0.70, "preference": 0.30},
    {"experiment": "W4", "semantic": 0.60, "preference": 0.40},
]

OUTPUT_PATH = Path("outputs/ram_threshold_sensitivity_results.csv")


def evaluate_configuration(
    case,
    catalog_grades,
    candidates,
    pool_size,
    weight_config,
):
    pool = candidates[:pool_size]

    reranker_module.SEMANTIC_WEIGHT = weight_config["semantic"]
    reranker_module.PREFERENCE_WEIGHT = weight_config["preference"]

    start = time.perf_counter()

    results = reranker_module.rerank_products(
        products=pool,
        criteria=comparison.build_reranker_criteria(case),
        preferences=case["preferences"],
    )

    processing_time = time.perf_counter() - start

    product_ids = comparison.extract_product_ids(results)

    row = {
        "test_id": case["id"],
        "ram_threshold": comparison.RAM_PREFERENCE_THRESHOLD,
        "experiment": weight_config["experiment"],
        "semantic_weight": weight_config["semantic"],
        "preference_weight": weight_config["preference"],
        "candidate_pool_size": pool_size,
        "retrieved_products": len(product_ids),
        "processing_latency_seconds": processing_time,
    }

    for k in comparison.TOP_K_VALUES:
        row.update(
            comparison.calculate_metrics(
                retrieved_ids=product_ids,
                catalog_grades=catalog_grades,
                k=k,
            )
        )

    return row


def main():
    catalog = load_recommendation_data()

    all_rows = []

    original_threshold = comparison.RAM_PREFERENCE_THRESHOLD
    original_semantic_weight = reranker_module.SEMANTIC_WEIGHT
    original_preference_weight = reranker_module.PREFERENCE_WEIGHT

    try:
        for threshold in RAM_THRESHOLDS:

            comparison.RAM_PREFERENCE_THRESHOLD = threshold

            print(f"\n{'=' * 55}")
            print(f"RAM PREFERENCE THRESHOLD: {threshold} GB")
            print(f"{'=' * 55}")

            for case in comparison.TEST_CASES:

                print(f"\nEvaluating {case['id']}: {case['query']}")

                # Rebuild Ground Truth for this threshold
                catalog_grades = comparison.build_catalog_grades(
                    catalog,
                    case,
                )

                # Retrieve candidates only once per query
                candidates = retrieve_products(
                    query=case["query"],
                    top_k=max(comparison.CANDIDATE_POOL_SIZES),
                )

                print(f"Retrieved candidates: {len(candidates)}")

                for pool_size in comparison.CANDIDATE_POOL_SIZES:

                    for weight_config in WEIGHT_CONFIGS:

                        row = evaluate_configuration(
                            case=case,
                            catalog_grades=catalog_grades,
                            candidates=candidates,
                            pool_size=pool_size,
                            weight_config=weight_config,
                        )

                        all_rows.append(row)

                        print(
                            f"Threshold={threshold:.0f} | "
                            f"{weight_config['experiment']} | "
                            f"Pool={pool_size} | "
                            f"NDCG@10={row['ndcg_at_10']:.4f}"
                        )

    finally:
        # Restore original module-level configuration
        comparison.RAM_PREFERENCE_THRESHOLD = original_threshold

        reranker_module.SEMANTIC_WEIGHT = original_semantic_weight
        reranker_module.PREFERENCE_WEIGHT = original_preference_weight

    results_df = pd.DataFrame(all_rows)

    summary_df = (
        results_df
        .groupby(
            [
                "ram_threshold",
                "experiment",
                "semantic_weight",
                "preference_weight",
                "candidate_pool_size",
            ],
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
        "ram_threshold_sensitivity_summary.csv"
    )

    summary_df.to_csv(
        summary_path,
        index=False,
        encoding="utf-8-sig",
    )

    print("\nRAM THRESHOLD SENSITIVITY COMPLETED")
    print(summary_df.to_string(index=False))

    print(f"\nDetailed results: {OUTPUT_PATH}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()

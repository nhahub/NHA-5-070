
import json
import math
import time
from pathlib import Path

import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.retrieval.retriever import retrieve_products
from souqsmart.retrieval.reranker import rerank_products


# --------------------------------------------------
# Configuration
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[1]

JUDGMENTS_PATH = (
    BASE_DIR / "tests" / "preference_judgments.json"
)

CANDIDATE_POOL_SIZES = [10, 20, 44]
TOP_K_VALUES = [5, 10]

OUTPUT_PATH = (
    BASE_DIR / "outputs" / "independent_reranker_evaluation.csv"
)

EXPECTED_QUERY_IDS = {"Q1", "Q2", "Q3", "Q4", "Q5"}

METHODS = [
    "BASELINE",
    "CONSTRAINT_ONLY",
    "SCORE_BASED",
]


# --------------------------------------------------
# Normalization
# --------------------------------------------------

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


# --------------------------------------------------
# Load reference judgments
# --------------------------------------------------

def load_reference_judgments():

    if not JUDGMENTS_PATH.exists():
        raise FileNotFoundError(
            f"Reference judgments not found: {JUDGMENTS_PATH}"
        )

    with open(JUDGMENTS_PATH, "r", encoding="utf-8") as file:
        judgments = json.load(file)

    if not isinstance(judgments, dict):
        raise ValueError(
            "The reference judgments JSON must be an object."
        )

    actual_ids = set(judgments.keys())

    if actual_ids != EXPECTED_QUERY_IDS:
        raise ValueError(
            "Query IDs mismatch. "
            f"Missing={sorted(EXPECTED_QUERY_IDS - actual_ids)}, "
            f"Unexpected={sorted(actual_ids - EXPECTED_QUERY_IDS)}"
        )

    return judgments


# --------------------------------------------------
# Load catalog
# --------------------------------------------------

def load_catalog():

    catalog = load_recommendation_data()

    required_columns = {
        "canonical_product_id",
        "name",
        "ram_gb",
        "storage_gb",
        "network",
    }

    missing_columns = required_columns - set(catalog.columns)

    if missing_columns:
        raise ValueError(
            f"Catalog is missing columns: {sorted(missing_columns)}"
        )

    catalog = (
        catalog
        .drop_duplicates(subset="canonical_product_id")
        .copy()
    )

    catalog["canonical_product_id"] = (
        catalog["canonical_product_id"].astype(str)
    )

    catalog["ram_gb"] = pd.to_numeric(
        catalog["ram_gb"], errors="coerce"
    )

    catalog["storage_gb"] = pd.to_numeric(
        catalog["storage_gb"], errors="coerce"
    )

    catalog["network"] = catalog["network"].apply(
        normalize_network
    )

    if catalog["canonical_product_id"].duplicated().any():
        raise ValueError(
            "Catalog contains duplicate canonical product IDs."
        )

    return catalog


# --------------------------------------------------
# Hard-constraint validation
# --------------------------------------------------

def check_hard_constraints(product, constraints):
    """
    Returns:
        True  = all known hard constraints are satisfied
        False = at least one known hard constraint is violated
        None  = insufficient information to determine eligibility

    A known violation takes priority over unknown fields.
    """

    unknown = False

    min_ram = constraints.get("min_ram_gb")

    if min_ram is not None:

        actual_ram = numeric_value(product.get("ram_gb"))

        if actual_ram is None:
            unknown = True

        elif actual_ram < float(min_ram):
            return False

    min_storage = constraints.get("min_storage_gb")

    if min_storage is not None:

        actual_storage = numeric_value(
            product.get("storage_gb")
        )

        if actual_storage is None:
            unknown = True

        elif actual_storage < float(min_storage):
            return False

    required_network = constraints.get("network")

    if required_network is not None:

        actual_network = normalize_network(
            product.get("network")
        )

        if actual_network is None:
            unknown = True

        elif actual_network != normalize_network(required_network):
            return False

    if unknown:
        return None

    return True


# --------------------------------------------------
# Independent Ground Truth
# --------------------------------------------------

def build_reference_grades(catalog, query_id, query_data):
    """
    Ground Truth source:
        preference_judgments.json

    Catalog data is used only to identify:
        - Known hard-constraint violations: grade 0
        - Products with insufficient data: UNKNOWN

    Positive relevance grades are never calculated
    using the reranker's scoring formula.
    """

    constraints = query_data.get("hard_constraints", {})
    judgments = query_data.get("judgments", [])

    judgment_map = {}

    for item in judgments:

        product_id = str(item["product_id"])
        grade = item["grade"]

        if product_id in judgment_map:
            raise ValueError(
                f"{query_id}: duplicate judgment for {product_id}"
            )

        if isinstance(grade, bool) or grade not in {1, 2, 3}:
            raise ValueError(
                f"{query_id}: invalid reference grade "
                f"for {product_id}: {grade}"
            )

        judgment_map[product_id] = float(grade)

    catalog_records = catalog.to_dict("records")

    catalog_ids = {
        str(product["canonical_product_id"])
        for product in catalog_records
    }

    judgment_ids = set(judgment_map.keys())

    unknown_judgment_ids = judgment_ids - catalog_ids

    if unknown_judgment_ids:
        raise ValueError(
            f"{query_id}: judgment IDs not found in catalog: "
            f"{sorted(unknown_judgment_ids)}"
        )

    catalog_grades = {}

    for product in catalog_records:

        product_id = str(product["canonical_product_id"])

        eligibility = check_hard_constraints(
            product,
            constraints,
        )

        if eligibility is False:

            # Known hard-constraint violation.
            catalog_grades[product_id] = 0.0

        elif eligibility is None:

            # Cannot determine eligibility.
            if product_id in judgment_map:
                raise ValueError(
                    f"{query_id}: {product_id} has a judgment "
                    "but its hard-constraint data is incomplete."
                )

            catalog_grades[product_id] = None

        else:

            # Eligible products must have an explicit reference label.
            if product_id not in judgment_map:
                raise ValueError(
                    f"{query_id}: eligible product {product_id} "
                    "has no reference judgment."
                )

            catalog_grades[product_id] = judgment_map[product_id]

    return catalog_grades


# --------------------------------------------------
# Ranking metrics
# --------------------------------------------------

def dcg_at_k(grades, k):

    score = 0.0

    for rank, grade in enumerate(grades[:k], start=1):

        if grade is None:
            grade = 0.0

        gain = (2 ** grade) - 1

        score += gain / math.log2(rank + 1)

    return score


def ndcg_at_k(retrieved_ids, catalog_grades, k):

    actual_grades = [
        catalog_grades.get(product_id)
        for product_id in retrieved_ids
    ]

    actual_dcg = dcg_at_k(actual_grades, k)

    # Unknown catalog products are excluded from the ideal ranking.
    known_grades = [
        grade
        for grade in catalog_grades.values()
        if grade is not None
    ]

    ideal_grades = sorted(
        known_grades,
        reverse=True,
    )

    ideal_dcg = dcg_at_k(
        ideal_grades,
        k,
    )

    if ideal_dcg == 0:
        return 0.0

    return actual_dcg / ideal_dcg


def calculate_metrics(retrieved_ids, catalog_grades, k):

    top_ids = retrieved_ids[:k]

    top_grades = [
        catalog_grades.get(product_id)
        for product_id in top_ids
    ]

    relevant_count = sum(
        1
        for grade in top_grades
        if grade is not None and grade > 0
    )

    violation_count = sum(
        1
        for grade in top_grades
        if grade == 0.0
    )

    unknown_count = sum(
        1
        for grade in top_grades
        if grade is None
    )

    total_relevant = sum(
        1
        for grade in catalog_grades.values()
        if grade is not None and grade > 0
    )

    precision_at_k = relevant_count / k

    returned_precision = (
        relevant_count / len(top_ids)
        if top_ids
        else 0.0
    )

    recall_at_k = (
        relevant_count / total_relevant
        if total_relevant
        else 0.0
    )

    first_relevant_rank = next(
        (
            rank
            for rank, grade in enumerate(top_grades, start=1)
            if grade is not None and grade > 0
        ),
        None,
    )

    reciprocal_rank = (
        1 / first_relevant_rank
        if first_relevant_rank is not None
        else 0.0
    )

    return {
        f"precision_at_{k}": precision_at_k,
        f"returned_precision_at_{k}": returned_precision,
        f"recall_at_{k}": recall_at_k,
        f"ndcg_at_{k}": ndcg_at_k(
            retrieved_ids,
            catalog_grades,
            k,
        ),
        f"violations_at_{k}": violation_count,
        f"unknown_at_{k}": unknown_count,
        f"relevant_at_{k}": relevant_count,
        f"reciprocal_rank_at_{k}": reciprocal_rank,
    }


# --------------------------------------------------
# Reranker inputs
# --------------------------------------------------

def build_reranker_criteria(query_data):

    return dict(query_data.get("hard_constraints", {}))


def build_reranker_preferences(query_data):

    reference_preferences = query_data.get(
        "preferences", {}
    )

    preferences = {}

    # Reference JSON uses "ram".
    # The existing reranker expects "ram_gb".
    if reference_preferences.get("ram") is not None:
        preferences["ram_gb"] = reference_preferences["ram"]

    if reference_preferences.get("network") is not None:
        preferences["network"] = reference_preferences["network"]

    return preferences


# --------------------------------------------------
# Utilities
# --------------------------------------------------

def extract_product_ids(products):

    product_ids = []

    for item in products:

        metadata = item.get("metadata", {})

        product_id = metadata.get("canonical_product_id")

        if product_id is None:
            raise ValueError(
                "Retrieved product is missing canonical_product_id."
            )

        product_ids.append(str(product_id))

    if len(product_ids) != len(set(product_ids)):
        raise ValueError(
            "Retrieved results contain duplicate canonical product IDs."
        )

    return product_ids


# --------------------------------------------------
# Evaluate one method
# --------------------------------------------------

def evaluate_method(
    query_id,
    query_data,
    catalog_grades,
    pool,
    pool_size,
    method_name,
    criteria,
    preferences,
    retrieval_latency,
):
    start = time.perf_counter()

    if method_name == "BASELINE":

        results = pool

    elif method_name == "CONSTRAINT_ONLY":

        results = rerank_products(
            products=pool,
            criteria=criteria,
            preferences={},
        )

    elif method_name == "SCORE_BASED":

        results = rerank_products(
            products=pool,
            criteria=criteria,
            preferences=preferences,
        )

    else:
        raise ValueError(
            f"Unknown method: {method_name}"
        )

    processing_latency = time.perf_counter() - start

    product_ids = extract_product_ids(results)

    row = {
        "test_id": query_id,
        "query": query_data["query"],
        "candidate_pool_size": pool_size,
        "method": method_name,
        "retrieved_products": len(product_ids),
        "retrieval_latency_seconds": retrieval_latency,
        "processing_latency_seconds": processing_latency,
        "total_pipeline_latency_seconds": (
            retrieval_latency + processing_latency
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

    return row, results


# --------------------------------------------------
# Evaluate one query
# --------------------------------------------------

def evaluate_query(catalog, query_id, query_data):

    print("\n" + "=" * 110)
    print(f"{query_id}: {query_data['query']}")
    print("=" * 110)

    catalog_grades = build_reference_grades(
        catalog,
        query_id,
        query_data,
    )

    start = time.perf_counter()

    retrieved_candidates = retrieve_products(
        query=query_data["query"],
        top_k=max(CANDIDATE_POOL_SIZES),
    )

    retrieval_latency = time.perf_counter() - start

    criteria = build_reranker_criteria(query_data)

    preferences = build_reranker_preferences(query_data)

    grade_distribution = {}

    for grade in catalog_grades.values():

        label = (
            "UNKNOWN"
            if grade is None
            else grade
        )

        grade_distribution[label] = (
            grade_distribution.get(label, 0) + 1
        )

    print(f"Catalog products: {len(catalog_grades)}")
    print(f"Retrieved candidates: {len(retrieved_candidates)}")
    print(f"Retrieval latency: {retrieval_latency:.4f}s")
    print(f"Hard constraints: {criteria}")
    print(f"Preferences: {preferences}")
    print(f"Reference grade distribution: {grade_distribution}")

    if len(retrieved_candidates) < max(CANDIDATE_POOL_SIZES):

        print(
            "WARNING: Retriever returned fewer candidates "
            "than the largest configured pool."
        )

    rows = []

    for pool_size in CANDIDATE_POOL_SIZES:

        pool = retrieved_candidates[:pool_size]

        print("\n" + "-" * 100)
        print(f"CANDIDATE POOL SIZE = {pool_size}")
        print("-" * 100)

        for method_name in METHODS:

            row, results = evaluate_method(
                query_id=query_id,
                query_data=query_data,
                catalog_grades=catalog_grades,
                pool=pool,
                pool_size=pool_size,
                method_name=method_name,
                criteria=criteria,
                preferences=preferences,
                retrieval_latency=retrieval_latency,
            )

            rows.append(row)

            print(
                f'{method_name:<17} | '
                f'NDCG@5={row["ndcg_at_5"]:.4f} | '
                f'NDCG@10={row["ndcg_at_10"]:.4f} | '
                f'P@5={row["precision_at_5"]:.4f} | '
                f'P@10={row["precision_at_10"]:.4f} | '
                f'R@10={row["recall_at_10"]:.4f} | '
                f'Violations@10={row["violations_at_10"]}'
            )

            if method_name == "SCORE_BASED" and pool_size == 20:

                print("\nTop 5 score-based products:")

                for rank, item in enumerate(results[:5], start=1):

                    metadata = item["metadata"]

                    product_id = str(
                        metadata.get("canonical_product_id")
                    )

                    print(
                        f'{rank}. {metadata.get("name")} | '
                        f'ID={product_id} | '
                        f'RAM={metadata.get("ram_gb")} | '
                        f'Storage={metadata.get("storage_gb")} | '
                        f'Network={metadata.get("network")} | '
                        f'Reference Grade={catalog_grades.get(product_id)} | '
                        f'Semantic={item.get("semantic_score", 0):.4f} | '
                        f'Preference={item.get("preference_score", 0):.4f} | '
                        f'Final={item.get("reranking_score", 0):.4f}'
                    )

    return rows


# --------------------------------------------------
# Summary
# --------------------------------------------------

def print_summary(results_df):

    print("\n" + "=" * 110)
    print("INDEPENDENT RERANKER EVALUATION SUMMARY")
    print("=" * 110)

    summary_columns = [
        "ndcg_at_5",
        "ndcg_at_10",
        "precision_at_5",
        "precision_at_10",
        "recall_at_10",
        "violations_at_10",
        "unknown_at_10",
        "processing_latency_seconds",
    ]

    summary = (
        results_df
        .groupby(
            ["candidate_pool_size", "method"],
            as_index=False,
        )[summary_columns]
        .mean()
    )

    for pool_size in CANDIDATE_POOL_SIZES:

        print(f"\nCandidate Pool = {pool_size}")

        pool_summary = summary[
            summary["candidate_pool_size"] == pool_size
        ]

        print(
            pool_summary
            .drop(columns=["candidate_pool_size"])
            .to_string(
                index=False,
                float_format=lambda value: f"{value:.4f}",
            )
        )

    return summary


# --------------------------------------------------
# Main
# --------------------------------------------------

def main():

    print("\nINDEPENDENT RERANKER EVALUATION")
    print("=" * 110)

    judgments = load_reference_judgments()

    catalog = load_catalog()

    print(f"Catalog products: {len(catalog)}")
    print(f"Reference queries: {len(judgments)}")

    all_results = []

    for query_id in sorted(EXPECTED_QUERY_IDS):

        query_results = evaluate_query(
            catalog=catalog,
            query_id=query_id,
            query_data=judgments[query_id],
        )

        all_results.extend(query_results)

    results_df = pd.DataFrame(all_results)

    summary_df = print_summary(results_df)

    OUTPUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    results_df.to_csv(
        OUTPUT_PATH,
        index=False,
        encoding="utf-8-sig",
    )

    summary_path = OUTPUT_PATH.with_name(
        "independent_reranker_summary.csv"
    )

    summary_df.to_csv(
        summary_path,
        index=False,
        encoding="utf-8-sig",
    )

    print("\n" + "=" * 110)
    print("INDEPENDENT EVALUATION COMPLETED")
    print("=" * 110)

    print(f"Detailed results: {OUTPUT_PATH}")
    print(f"Summary results: {summary_path}")
    print(f"Total evaluation rows: {len(results_df)}")


if __name__ == "__main__":
    main()

"""Run the reproducible SouqSmart retrieval evaluation matrix.

Uses the checked-in RAG relevance set and reports Precision@K, Recall@K,
HitRate@K and MRR. This evaluates retrieval quality, not user satisfaction
or live merchant-price correctness.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from souqsmart.retrieval.retriever import retrieve_products


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=str(ROOT / "tests" / "rag_test_cases.json"))
    parser.add_argument("--output", default=str(ROOT / "outputs" / "evaluation_matrix_results.csv"))
    args = parser.parse_args()
    cases = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    rows = []
    for case in cases:
        relevant = set(case.get("relevant_product_ids", []))
        filters = case.get("filters", {})
        products = retrieve_products(
            query=case["query"], top_k=int(case.get("top_k", 10)),
            brand=filters.get("brand"), model=filters.get("model"),
            category=filters.get("category"), network=filters.get("network"),
            min_ram_gb=filters.get("min_ram_gb"), exact_ram_gb=filters.get("exact_ram_gb"),
            min_storage_gb=filters.get("min_storage_gb"), exact_storage_gb=filters.get("exact_storage_gb"),
            min_price_egp=filters.get("min_price_egp"), max_price_egp=filters.get("max_price_egp"),
        )
        ids = [str(p.get("canonical_product_id")) for p in products if p.get("canonical_product_id")]
        hits = [pid for pid in ids if pid in relevant]
        k = max(int(case.get("top_k", 10)), 1)
        first_rank = next((i + 1 for i, pid in enumerate(ids) if pid in relevant), None)
        rows.append({
            "test_id": case.get("test_id"), "agent": "search", "query": case["query"],
            "k": k, "retrieved": len(ids), "relevant_available": len(relevant),
            "relevant_retrieved": len(hits),
            "precision_at_k": len(hits) / len(ids) if ids else 0.0,
            "recall_at_k": len(hits) / len(relevant) if relevant else 0.0,
            "hit_rate_at_k": 1 if hits else 0,
            "mrr": 1 / first_rank if first_rank else 0.0,
            "status": "PASS" if hits else "NO_RELEVANT_HIT",
        })
    df = pd.DataFrame(rows)
    output = Path(args.output); output.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output, index=False)
    metrics = {key: round(float(df[key].mean()), 4) for key in
               ["precision_at_k", "recall_at_k", "hit_rate_at_k", "mrr"]}
    summary = {"dataset": str(Path(args.dataset).name), "cases": len(df),
               "metrics": metrics, "passed_cases": int((df.status == "PASS").sum()),
               "results_csv": str(output)}
    (output.parent / "evaluation_matrix_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

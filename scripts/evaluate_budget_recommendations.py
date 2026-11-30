"""Evaluate SouqSmart budget recommendations against an independent baseline.

Run from the project root:
    python scripts/evaluate_budget_recommendations.py

The script evaluates ten budget thresholds derived from independently eligible
catalog products. It does not alter catalog data or recommendation behavior.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from souqsmart.data.catalog_service import load_recommendation_data  # noqa: E402
from souqsmart.data.offer_quality import evaluate_offer_quality  # noqa: E402
from souqsmart.data.merchant_verification import refresh_merchant_verification_audit  # noqa: E402
from souqsmart.recommendation.scoring import recommend_products  # noqa: E402


def independent_value_index(frame: pd.DataFrame) -> pd.Series:
    """Recalculate the documented RAM/storage/network value index."""
    ram = pd.to_numeric(frame["ram_gb"], errors="coerce").clip(upper=12).fillna(0)
    storage = pd.to_numeric(frame["storage_gb"], errors="coerce").clip(upper=512).fillna(0)
    network = (
        frame["network"].fillna("").astype(str).str.upper()
        .map({"5G": 100, "4G": 70}).fillna(0)
    )
    spec_score = (ram / 12 * 100 * 0.40) + (storage / 512 * 100 * 0.40) + (network * 0.20)
    return spec_score / pd.to_numeric(frame["price"], errors="coerce")


def main(refresh_merchant_pages: bool = True) -> int:
    if refresh_merchant_pages:
        print("Refreshing independent merchant-page evidence...")
        try:
            merchant_audit = refresh_merchant_verification_audit()
            verified_count = int(merchant_audit["verification_status"].eq("verified").sum()) if not merchant_audit.empty else 0
            print(f"Merchant pages checked: {len(merchant_audit)} | Independently verified: {verified_count}")
        except Exception as exc:
            # Fail closed: evaluation continues using existing evidence only.
            print(f"Merchant refresh unavailable; existing evidence retained ({type(exc).__name__}: {exc})")

    offers = load_recommendation_data()
    if offers.empty:
        print("FAIL: recommendation catalog is empty")
        return 2

    evaluated = evaluate_offer_quality(offers)

    # Always export row-level diagnostics, including when no offer is eligible.
    # Keep the aggregate evaluation report separate from this audit detail.
    output_dir = PROJECT_ROOT / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    diagnostics = evaluated.copy()
    if "exclusion_reasons" in diagnostics.columns:
        diagnostics["exclusion_reasons"] = diagnostics["exclusion_reasons"].apply(
            lambda value: ";".join(map(str, value))
            if isinstance(value, (list, tuple, set))
            else ("" if pd.isna(value) else str(value))
        )
    diagnostics_path = output_dir / "final_budget_offer_diagnostics.csv"
    diagnostics.to_csv(diagnostics_path, index=False)

    eligible = evaluated[evaluated["eligible"]].copy()
    eligible["price"] = pd.to_numeric(eligible["price"], errors="coerce")
    eligible = eligible[
        eligible["price"].notna()
        & np.isfinite(eligible["price"])
        & (eligible["price"] > 0)
    ].copy()

    if eligible.empty:
        output_dir = PROJECT_ROOT / "outputs"
        output_dir.mkdir(parents=True, exist_ok=True)
        report_path = output_dir / "final_budget_evaluation.csv"
        reason_counts = (
            evaluated["exclusion_reasons"]
            .explode()
            .dropna()
            .value_counts()
        )
        blocked_report = pd.DataFrame([{
            "status": "BLOCKED_NO_ELIGIBLE_DATA",
            "raw_offer_rows": int(len(offers)),
            "eligible_offer_rows": 0,
            "eligible_canonical_products": 0,
            "exclusion_summary": ";".join(
                f"{reason}:{int(count)}"
                for reason, count in reason_counts.items()
            ),
        }])
        blocked_report.to_csv(report_path, index=False)

        print("SouqSmart final budget recommendation evaluation")
        print("=" * 52)
        print("STATUS: BLOCKED_NO_ELIGIBLE_DATA")
        print(f"Raw offer rows: {len(offers)}")
        print("Commercially eligible offer rows: 0")
        print("Recommendation-quality score: NOT EVALUATED")
        print("Reason: no offer currently satisfies all commercial quality rules")
        print("Exclusion summary:")
        print(reason_counts.to_string())
        print(f"Summary report: {report_path.relative_to(PROJECT_ROOT)}")
        print(f"Offer-level diagnostics: {diagnostics_path.relative_to(PROJECT_ROOT)}")
        return 2

    # Use the cheapest independently eligible offer for each canonical product.
    product_prices = (
        eligible.sort_values("price")
        .drop_duplicates("canonical_product_id")
        .copy()
    )
    budgets = np.quantile(
        product_prices["price"].to_numpy(dtype=float),
        np.linspace(0.10, 1.00, 10),
    )

    rows: list[dict] = []
    for case_no, budget in enumerate(budgets, start=1):
        expected = product_prices[product_prices["price"] <= float(budget)].copy()
        if expected.empty:
            rows.append({"case": case_no, "budget": round(float(budget), 2), "status": "SKIP_NO_CANDIDATE"})
            continue

        expected["independent_value_index"] = independent_value_index(expected)
        best_score = expected["independent_value_index"].max()
        expected_best_ids = set(
            expected.loc[
                np.isclose(expected["independent_value_index"], best_score),
                "canonical_product_id",
            ].astype(str)
        )

        result = recommend_products(
            offers=offers,
            budget=float(budget),
            top_n=5,
        )

        issues: list[str] = []
        if result.empty:
            issues.append("no_recommendations")
        else:
            if (pd.to_numeric(result["price"], errors="coerce") > float(budget)).any():
                issues.append("over_budget_result")
            if not set(result["canonical_product_id"].astype(str)).issubset(
                set(expected["canonical_product_id"].astype(str))
            ):
                issues.append("ineligible_or_unexpected_product")
            if result["canonical_product_id"].astype(str).duplicated().any():
                issues.append("duplicate_canonical_product")
            returned_best_id = str(result.iloc[0]["canonical_product_id"])
            if returned_best_id not in expected_best_ids:
                issues.append("top_result_not_independent_best_value")
            scores = pd.to_numeric(result["value_score"], errors="coerce")
            if not scores.is_monotonic_decreasing:
                issues.append("ranking_not_descending")

        rows.append({
            "case": case_no,
            "budget": round(float(budget), 2),
            "eligible_products": int(len(expected)),
            "returned_products": int(len(result)),
            "top_product": (str(result.iloc[0]["canonical_product_id"]) if not result.empty else ""),
            "expected_best_product_ids": ";".join(sorted(expected_best_ids)),
            "status": "PASS" if not issues else "FAIL",
            "issues": ";".join(issues),
        })

    report = pd.DataFrame(rows)
    output_dir = PROJECT_ROOT / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "final_budget_evaluation.csv"
    report.to_csv(report_path, index=False)

    passed = int(report["status"].eq("PASS").sum())
    failed = int(report["status"].eq("FAIL").sum())
    skipped = int(report["status"].eq("SKIP_NO_CANDIDATE").sum())

    print("SouqSmart final budget recommendation evaluation")
    print("=" * 52)
    print(f"Raw offer rows: {len(offers)}")
    print(f"Commercially eligible offer rows: {len(eligible)}")
    print(f"Eligible canonical products: {len(product_prices)}")
    print(f"Passed: {passed}/10 | Failed: {failed} | Skipped: {skipped}")
    print(f"Report: {report_path.relative_to(PROJECT_ROOT)}")
    print(f"Offer-level diagnostics: {diagnostics_path.relative_to(PROJECT_ROOT)}")
    print("\nPer-case results:")
    print(report.to_string(index=False))

    return 0 if failed == 0 and passed >= 8 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate SouqSmart recommendations and refresh merchant evidence.")
    parser.add_argument(
        "--skip-merchant-refresh",
        action="store_true",
        help="Use the existing merchant verification audit without fetching product pages.",
    )
    args = parser.parse_args()
    raise SystemExit(main(refresh_merchant_pages=not args.skip_merchant_refresh))

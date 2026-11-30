from datetime import datetime
import math

import pandas as pd


REQUIRED_COLUMNS = {
    "price",
    "price_checked_at",
    "availability",
    "final_verification_status",
}

OUTPUT_COLUMNS = {
    "price_age_days",
    "freshness_status",
    "eligible",
    "exclusion_reasons",
}


def evaluate_offer_quality(
    offers: pd.DataFrame,
    now: datetime | pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Evaluate whether offers are safe to use for current-price decisions.

    Fresh: 0-3 days inclusive.
    Aging: >3 and <=7 days (eligible, but requires price reconfirmation).
    Stale: >7 days (excluded).

    An offer is eligible only when its price is numeric, finite, and positive;
    its verification status is verified; its timestamp is valid, timezone-aware,
    and not in the future; and its availability is explicitly available.
    Historical-only prices are always excluded.
    """

    result = offers.copy()

    if result.empty:
        for column in OUTPUT_COLUMNS:
            if column == "exclusion_reasons":
                result[column] = pd.Series(dtype=object)
            elif column == "freshness_status":
                result[column] = pd.Series(dtype=str)
            elif column == "eligible":
                result[column] = pd.Series(dtype=bool)
            else:
                result[column] = pd.Series(dtype=float)
        return result

    missing_columns = REQUIRED_COLUMNS - set(result.columns)
    if missing_columns:
        raise ValueError(
            f"Missing required columns: {sorted(missing_columns)}"
        )

    reference_time = (
        pd.Timestamp.now(tz="UTC")
        if now is None
        else pd.Timestamp(now)
    )

    if pd.isna(reference_time) or reference_time.tzinfo is None:
        raise ValueError("now must be a valid timezone-aware datetime.")

    reference_time = reference_time.tz_convert("UTC")

    def evaluate_row(row: pd.Series) -> pd.Series:
        reasons: list[str] = []

        # 0. Price validity: reject missing, non-numeric, non-finite,
        # zero, and negative prices before any commercial use.
        try:
            numeric_price = pd.to_numeric(row["price"], errors="coerce")
            valid_price = (
                not pd.isna(numeric_price)
                and math.isfinite(float(numeric_price))
                and float(numeric_price) > 0
            )
        except (TypeError, ValueError, OverflowError):
            valid_price = False

        if not valid_price:
            reasons.append("invalid_price")

        # 1. Historical snapshots are never eligible for current-price decisions.
        price_validity = str(row.get("price_validity", "")).strip().upper()
        if price_validity == "HISTORICAL_ONLY":
            reasons.append("historical_price_only")

        # 2. Verification
        verification = str(
            row["final_verification_status"]
        ).strip().lower()
        if verification == "aggregator_matched":
            reasons.append("aggregator_only_verification")
        elif verification == "pending_source_verification":
            reasons.append("source_verification_missing")
        elif verification != "verified":
            reasons.append("unverified")

        # 3. Price timestamp and freshness
        timestamp = row["price_checked_at"]
        price_age_days = None
        freshness_status = "Invalid"

        try:
            checked_at = pd.Timestamp(timestamp)
            if pd.isna(checked_at) or checked_at.tzinfo is None:
                raise ValueError("Invalid or timezone-naive timestamp.")

            checked_at = checked_at.tz_convert("UTC")
            age = reference_time - checked_at

            if age < pd.Timedelta(0):
                raise ValueError("Future timestamp.")

            price_age_days = age.total_seconds() / 86400

            if age <= pd.Timedelta(days=3):
                freshness_status = "Fresh"
            elif age <= pd.Timedelta(days=7):
                freshness_status = "Aging"
            else:
                freshness_status = "Stale"
                reasons.append("stale_price")

        except (TypeError, ValueError, OverflowError):
            reasons.append("invalid_price_timestamp")

        # 4. Availability
        availability = str(row["availability"]).strip().lower()
        if availability == "out_of_stock":
            reasons.append("out_of_stock")
        elif availability != "available":
            reasons.append("availability_unknown")

        return pd.Series(
            {
                "price_age_days": price_age_days,
                "freshness_status": freshness_status,
                "eligible": len(reasons) == 0,
                "exclusion_reasons": reasons,
            }
        )

    evaluated = result.apply(evaluate_row, axis=1)
    for column in evaluated.columns:
        result[column] = evaluated[column]

    result["eligible"] = result["eligible"].astype(bool)
    return result

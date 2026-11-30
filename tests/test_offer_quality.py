import pandas as pd
import pytest

from souqsmart.data.offer_quality import evaluate_offer_quality


REFERENCE_TIME = pd.Timestamp("2026-11-21T12:00:00+02:00")


def make_offer(**overrides):
    offer = {
        "price": 15000,
        "price_checked_at": "2026-11-20T12:00:00+02:00",
        "availability": "available",
        "final_verification_status": "verified",
    }
    offer.update(overrides)
    return offer


def evaluate_one(offer):
    result = evaluate_offer_quality(
        pd.DataFrame([offer]),
        now=REFERENCE_TIME,
    )
    return result.iloc[0]


def test_fresh_offer_is_eligible():
    result = evaluate_one(make_offer(
        price_checked_at="2026-11-18T12:00:00+02:00"
    ))

    assert result["freshness_status"] == "Fresh"
    assert result["eligible"] is True or result["eligible"] == True
    assert result["exclusion_reasons"] == []


def test_offer_just_over_three_days_is_aging():
    result = evaluate_one(make_offer(
        price_checked_at="2026-11-18T11:59:59+02:00"
    ))

    assert result["freshness_status"] == "Aging"
    assert result["eligible"] == True


def test_offer_exactly_seven_days_old_is_aging():
    result = evaluate_one(make_offer(
        price_checked_at="2026-11-14T12:00:00+02:00"
    ))

    assert result["freshness_status"] == "Aging"
    assert result["eligible"] == True


def test_offer_over_seven_days_old_is_excluded():
    result = evaluate_one(make_offer(
        price_checked_at="2026-11-14T11:59:59+02:00"
    ))

    assert result["freshness_status"] == "Stale"
    assert result["eligible"] == False
    assert "stale_price" in result["exclusion_reasons"]


@pytest.mark.parametrize("availability", ["unknown", "out_of_stock"])
def test_unavailable_offer_is_excluded(availability):
    result = evaluate_one(make_offer(availability=availability))

    assert result["eligible"] == False


def test_pending_offer_is_excluded():
    result = evaluate_one(make_offer(
        final_verification_status="pending"
    ))

    assert result["eligible"] == False
    assert "unverified" in result["exclusion_reasons"]


def test_missing_timestamp_is_excluded():
    result = evaluate_one(make_offer(price_checked_at=None))

    assert result["eligible"] == False
    assert result["freshness_status"] == "Invalid"


def test_future_timestamp_is_excluded():
    result = evaluate_one(make_offer(
        price_checked_at="2026-11-22T12:00:00+02:00"
    ))

    assert result["eligible"] == False
    assert result["freshness_status"] == "Invalid"


def test_invalid_timestamp_is_excluded():
    result = evaluate_one(make_offer(
        price_checked_at="not-a-date"
    ))

    assert result["eligible"] == False
    assert result["freshness_status"] == "Invalid"


def test_empty_dataframe_returns_expected_columns():
    result = evaluate_offer_quality(
        pd.DataFrame(),
        now=REFERENCE_TIME,
    )

    assert "eligible" in result.columns
    assert "freshness_status" in result.columns
    assert "price_age_days" in result.columns
    assert "exclusion_reasons" in result.columns


def test_aggregator_match_is_not_commercially_eligible():
    result = evaluate_one(make_offer(
        final_verification_status="aggregator_matched"
    ))

    assert result["eligible"] == False
    assert "aggregator_only_verification" in result["exclusion_reasons"]


def test_missing_merchant_provenance_is_not_commercially_eligible():
    result = evaluate_one(make_offer(
        final_verification_status="pending_source_verification"
    ))

    assert result["eligible"] == False
    assert "source_verification_missing" in result["exclusion_reasons"]

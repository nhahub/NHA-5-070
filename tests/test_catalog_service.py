
import pandas as pd

from souqsmart.data.catalog_service import load_recommendation_data
from souqsmart.data.offer_quality import evaluate_offer_quality


def test_catalog_service_loads_expected_data():
    df = load_recommendation_data()

    assert isinstance(df, pd.DataFrame)
    assert not df.empty

    required_columns = {
        "original_product_id",
        "canonical_product_id",
        "name",
        "price",
        "source",
        "final_verification_status",
    }

    assert required_columns.issubset(df.columns)
    assert "catalog" in df["source"].values
    assert "Waffari" in df["source"].values
    assert df["canonical_product_id"].notna().all()


def test_waffari_candidates_require_independent_merchant_verification():
    df = load_recommendation_data()
    waffari = df[df["source"] == "Waffari"].copy()

    assert len(waffari) == 15
    assert waffari["match_status"].eq("MATCH_CANDIDATE").all()

    verified = waffari[
        waffari["final_verification_status"].eq("verified")
    ]

    # Only independently verified merchant offers can be promoted.
    assert len(verified) == 1

    row = verified.iloc[0]
    assert row["verification_source_type"] == "merchant_offer_page"
    assert row["verification_url_status"] == "merchant_offer_verified"
    assert row["verification_scope"] == "merchant_offer"
    assert str(row["merchant_final_url"]).startswith("https://")
    assert str(row["merchant_evidence_name"]).strip() != ""


def test_waffari_commercial_eligibility_requires_merchant_verification():
    df = load_recommendation_data()
    waffari = df[df["source"] == "Waffari"].copy()

    evaluated = evaluate_offer_quality(waffari)
    eligible = evaluated[evaluated["eligible"]]

    assert len(eligible) == 1

    row = eligible.iloc[0]
    assert row["source_product_id"] == "kimostore-9188371235072"
    assert row["final_verification_status"] == "verified"
    assert row["verification_source_type"] == "merchant_offer_page"
    assert row["verification_url_status"] == "merchant_offer_verified"

    # Every other Waffari candidate must remain commercially ineligible.
    assert (~evaluated["eligible"]).sum() == 14


def test_catalog_and_waffari_sources_are_separated():
    df = load_recommendation_data()

    catalog = df[df["source"] == "catalog"]
    waffari = df[df["source"] == "Waffari"]

    assert len(catalog) == 50
    assert len(waffari) == 15

    assert catalog["source"].eq("catalog").all()
    assert waffari["source"].eq("Waffari").all()


def test_aggregator_page_matches_are_not_merchant_verified():
    df = load_recommendation_data()

    catalog = df[df["source"] == "catalog"]
    aggregator_verified = catalog[
        catalog["verification_status"].eq("verified")
        & catalog["verification_source_type"].eq("aggregator_product_page")
    ]

    assert len(aggregator_verified) == 6
    assert aggregator_verified["final_verification_status"].eq(
        "aggregator_matched"
    ).all()
    assert aggregator_verified["verification_scope"].eq(
        "aggregator_only"
    ).all()
    assert not catalog["final_verification_status"].eq("verified").any()


def test_merchant_verification_requires_explicit_merchant_provenance():
    from souqsmart.data.catalog_service import _resolve_final_verification_status

    assert _resolve_final_verification_status(
        "verified", "merchant_offer_page", "merchant_offer_verified"
    ) == "verified"

    assert _resolve_final_verification_status(
        "verified", "aggregator_product_page", "product_page_requires_offer_check"
    ) == "aggregator_matched"

    assert _resolve_final_verification_status(
        "verified", "unknown_source", "requires_manual_review"
    ) == "pending_source_verification"

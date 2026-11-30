
from datetime import datetime, timezone
from urllib.error import URLError

from souqsmart.data.merchant_verification import verify_offer


PRODUCT_HTML = '''
<html><head>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "Product",
  "name": "Samsung Galaxy A17 4G 4GB RAM 128GB",
  "brand": {"@type": "Brand", "name": "Samsung"},
  "description": "Samsung Galaxy A17 4G smartphone with 4GB RAM and 128GB storage",
  "offers": {
    "@type": "Offer",
    "price": "13750",
    "priceCurrency": "EGP",
    "availability": "https://schema.org/InStock"
  }
}
</script></head><body></body></html>
'''


def make_offer(**overrides):
    row = {
        "source_product_id": "jumia-test-001",
        "source_url": "https://www.jumia.com.eg/samsung-galaxy-a17.html?utm_source=waffari",
        "store": "Ø¬ÙˆÙ…ÙŠØ§",
        "product_name": "Samsung Galaxy A17",
        "brand": "Samsung",
        "ram_gb": 4,
        "storage_gb": 128,
        "network": "4G",
    }
    row.update(overrides)
    return row


def fixed_fetcher(
    html=PRODUCT_HTML,
    final_url="https://www.jumia.com.eg/samsung-galaxy-a17.html",
):
    return lambda _url: (html, final_url)


def test_direct_merchant_page_with_matching_product_price_and_stock_is_verified():
    result = verify_offer(
        make_offer(),
        fetcher=fixed_fetcher(),
        now=datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc),
    )

    assert result.verification_status == "verified"
    assert result.verification_source_type == "merchant_offer_page"
    assert result.verification_url_status == "merchant_offer_verified"
    assert result.verification_scope == "merchant_offer"
    assert result.observed_price == 13750
    assert result.observed_currency == "EGP"
    assert result.observed_availability == "available"


def test_aggregator_url_can_never_become_merchant_verified():
    result = verify_offer(
        make_offer(
            source_url="https://www.waffari.com/product/a17"
        ),
        fetcher=fixed_fetcher(),
    )

    assert result.verification_status == "pending"
    assert result.verification_source_type == "unknown_source"
    assert result.verification_reason == "aggregator_url_not_merchant_page"


def test_wrong_product_specification_is_not_verified():
    html = PRODUCT_HTML.replace("128GB", "256GB")

    result = verify_offer(
        make_offer(),
        fetcher=fixed_fetcher(html=html),
    )

    assert result.verification_status == "pending"
    assert "storage_specification_mismatch" in result.verification_reason


def test_out_of_stock_merchant_offer_is_not_verified():
    html = PRODUCT_HTML.replace(
        "https://schema.org/InStock",
        "https://schema.org/OutOfStock",
    )

    result = verify_offer(
        make_offer(),
        fetcher=fixed_fetcher(html=html),
    )

    assert result.verification_status == "out_of_stock"
    assert result.observed_availability == "out_of_stock"


def test_missing_structured_offer_data_fails_closed():
    html = '''
    <script type="application/ld+json">
    {"@type":"Product","name":"Samsung Galaxy A17"}
    </script>
    '''

    result = verify_offer(
        make_offer(),
        fetcher=fixed_fetcher(html=html),
    )

    assert result.verification_status == "pending"
    assert result.verification_reason == "structured_offer_evidence_missing"


def test_merchant_domain_must_match_expected_store():
    result = verify_offer(
        make_offer(
            source_url="https://www.noon.com/egypt-en/samsung-a17"
        ),
        fetcher=fixed_fetcher(
            final_url="https://www.noon.com/egypt-en/samsung-a17"
        ),
    )

    assert result.verification_status == "pending"
    assert result.verification_reason == "merchant_domain_does_not_match_store"


def test_merchant_fetch_failure_is_classified_without_verifying_offer():
    def failing_fetcher(_url):
        raise URLError("Connection failed")

    result = verify_offer(
        make_offer(),
        fetcher=failing_fetcher,
    )

    assert result.verification_status == "pending"
    assert result.verification_source_type == "merchant_offer_page"
    assert result.verification_url_status == "merchant_offer_fetch_failed"
    assert result.verification_scope == "not_verified"
    assert result.observed_price is None
    assert result.observed_availability == "unknown"
    assert result.verification_reason == "merchant_page_fetch_failed:URLError"


def test_catalog_service_uses_only_exact_matching_merchant_audit(
    tmp_path,
    monkeypatch,
):
    import shutil
    from pathlib import Path

    import pandas as pd

    from souqsmart.data import catalog_service

    source_dir = catalog_service.PROCESSED_DIR

    for filename in [
        "canonical_product_mapping.csv",
        "kolasaar_verification.csv",
    ]:
        shutil.copy2(
            source_dir / filename,
            tmp_path / filename,
        )

    waffari_sources = sorted(
        source_dir.glob("waffari_normalized_audit_*.csv")
    )

    shutil.copy2(
        waffari_sources[-1],
        tmp_path / waffari_sources[-1].name,
    )

    monkeypatch.setattr(
        catalog_service,
        "PROCESSED_DIR",
        tmp_path,
    )

    waffari = pd.read_csv(
        tmp_path / waffari_sources[-1].name
    )

    candidate = waffari.loc[
        waffari["match_status"].eq("MATCH_CANDIDATE")
    ].iloc[0]

    merchant_audit = pd.DataFrame([{
        "source_product_id": candidate["source_product_id"],
        "source_url": candidate["source_url"],
        "verification_status": "verified",
        "verification_source_type": "merchant_offer_page",
        "verification_url_status": "merchant_offer_verified",
        "verification_scope": "merchant_offer",
        "checked_at": "2026-11-30T08:00:00+00:00",
        "observed_price": 12345.0,
        "observed_currency": "EGP",
        "observed_availability": "available",
        "verification_reason": "test evidence",
        "evidence_name": "Samsung Galaxy A17",
        "final_url": candidate["source_url"],
    }])

    merchant_audit.to_csv(
        tmp_path / "merchant_verification_audit.csv",
        index=False,
    )

    loaded = catalog_service.load_recommendation_data()

    selected = loaded.loc[
        loaded["source_product_id"].astype(str).eq(
            str(candidate["source_product_id"])
        )
        & loaded["source"].eq("Waffari")
    ].iloc[0]

    assert selected["final_verification_status"] == "verified"
    assert float(selected["price"]) == 12345.0
    assert selected["price_checked_at"] == "2026-11-30T08:00:00+00:00"
    assert selected["availability"] == "available"


def test_catalog_service_does_not_apply_audit_to_wrong_source_url(
    tmp_path,
    monkeypatch,
):
    import shutil

    import pandas as pd

    from souqsmart.data import catalog_service

    source_dir = catalog_service.PROCESSED_DIR

    for filename in [
        "canonical_product_mapping.csv",
        "kolasaar_verification.csv",
    ]:
        shutil.copy2(
            source_dir / filename,
            tmp_path / filename,
        )

    waffari_sources = sorted(
        source_dir.glob("waffari_normalized_audit_*.csv")
    )

    shutil.copy2(
        waffari_sources[-1],
        tmp_path / waffari_sources[-1].name,
    )

    monkeypatch.setattr(
        catalog_service,
        "PROCESSED_DIR",
        tmp_path,
    )

    waffari = pd.read_csv(
        tmp_path / waffari_sources[-1].name
    )

    candidate = waffari.loc[
        waffari["match_status"].eq("MATCH_CANDIDATE")
    ].iloc[0]

    pd.DataFrame([{
        "source_product_id": candidate["source_product_id"],
        "source_url": "https://attacker.example/another-product",
        "verification_status": "verified",
        "verification_source_type": "merchant_offer_page",
        "verification_url_status": "merchant_offer_verified",
        "verification_scope": "merchant_offer",
        "checked_at": "2026-11-30T08:00:00+00:00",
        "observed_price": 1.0,
        "observed_currency": "EGP",
        "observed_availability": "available",
        "verification_reason": "wrong URL test",
        "evidence_name": "Samsung Galaxy A17",
        "final_url": "https://attacker.example/another-product",
    }]).to_csv(
        tmp_path / "merchant_verification_audit.csv",
        index=False,
    )

    loaded = catalog_service.load_recommendation_data()

    selected = loaded.loc[
        loaded["source_product_id"].astype(str).eq(
            str(candidate["source_product_id"])
        )
        & loaded["source"].eq("Waffari")
    ].iloc[0]

    assert selected["final_verification_status"] == "unverified"
    assert float(selected["price"]) == float(candidate["price"])

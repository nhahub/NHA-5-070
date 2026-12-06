from souqsmart.data.free_price_provider import normalize_scraper_payload, _extract_json


def test_normalize_direct_retailer_listing():
    payload = {
        "listings": [{
            "source": "noon", "store": "Noon",
            "title": "Samsung Galaxy A17 4G 8GB 256GB",
            "price": 8999, "url": "https://www.noon.com/eg-en/product/abc",
            "via": "direct", "sold": "In stock",
        }],
        "sources": [{"source": "noon", "status": "found"}],
    }
    result = normalize_scraper_payload(payload)
    assert len(result["listings"]) == 1
    offer = result["listings"][0]
    assert offer["price"] == 8999.0
    assert offer["currency"] == "EGP"
    assert offer["commercial_status"] == "unverified_discovery"
    assert result["price_status"] == "unverified_discovery"


def test_aggregator_fallback_is_excluded():
    payload = {"listings": [
        {"store": "Noon", "title": "Phone", "price": 1000,
         "url": "https://pricena.com/item/1", "via": "pricena"}
    ]}
    result = normalize_scraper_payload(payload)
    assert result["listings"] == []
    assert result["price_status"] == "no_direct_listings"


def test_invalid_price_and_non_https_url_are_excluded():
    payload = {"listings": [
        {"store": "Shop", "title": "Phone", "price": 0,
         "url": "https://shop.example/p/1", "via": "direct"},
        {"store": "Shop", "title": "Phone", "price": 1000,
         "url": "http://shop.example/p/1", "via": "direct"},
    ]}
    assert normalize_scraper_payload(payload)["listings"] == []


def test_extract_json_with_cli_banner():
    raw = 'Scraper starting...\n{"listings": [], "sources": []}\nDone'
    assert _extract_json(raw) == {"listings": [], "sources": []}

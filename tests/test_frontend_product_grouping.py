from frontend.product_grouping import group_search_products


def test_same_variant_retailer_cards_are_grouped_and_offers_combined():
    rows = [
        {"name": "Samsung Galaxy A17 Dual SIM - 4G LTE", "ram_gb": 4, "storage_gb": 128, "network": "4G",
         "market_price_discovery": [{"store": "Raya Shop", "price": 12499, "url": "https://raya.example/a17"}]},
        {"name": "Samsung Galaxy A17 Dual SIM, 128GB, 4GB RAM / 4G LTE - Light Blue", "ram_gb": 4, "storage_gb": 128, "network": "4G", "color": "Light Blue",
         "market_price_discovery": [{"store": "Noon", "price": 13499, "url": "https://noon.example/a17"}]},
        {"name": "Samsung Galaxy A17 4GB RAM 128GB Light Blue 4G", "ram_gb": 4, "storage_gb": 128, "network": "4G", "color": "Light Blue",
         "market_price_discovery": [{"store": "Noon", "price": 13499, "url": "https://noon.example/a17"}]},
    ]
    grouped = group_search_products(rows)
    assert len(grouped) == 1
    assert {offer["store"] for offer in grouped[0]["market_price_discovery"]} == {"Raya Shop", "Noon"}
    assert len(grouped[0]["market_price_discovery"]) == 2


def test_different_colors_remain_separate_variants():
    rows = [
        {"name": "Samsung Galaxy A17 4GB RAM 128GB Light Blue 4G", "ram_gb": 4, "storage_gb": 128, "network": "4G", "color": "Light Blue"},
        {"name": "Samsung Galaxy A17 4GB RAM 128GB Black 4G", "ram_gb": 4, "storage_gb": 128, "network": "4G", "color": "Black"},
    ]
    assert len(group_search_products(rows)) == 2


def test_different_storage_variants_remain_separate():
    rows = [
        {"name": "Samsung Galaxy A17 4GB RAM 128GB 4G", "ram_gb": 4, "storage_gb": 128, "network": "4G"},
        {"name": "Samsung Galaxy A17 4GB RAM 256GB 4G", "ram_gb": 4, "storage_gb": 256, "network": "4G"},
    ]
    assert len(group_search_products(rows)) == 2

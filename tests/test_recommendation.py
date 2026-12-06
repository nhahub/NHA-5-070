
def test_recommendation_respects_budget(recommendation_data):
    from souqsmart.recommendation.scoring import recommend_products

    result = recommend_products(
        recommendation_data,
        budget=15000,
        top_n=10
    )

    assert (result["price"] <= 15000).all()


def test_recommendation_respects_minimum_specs(recommendation_data):
    from souqsmart.recommendation.scoring import recommend_products

    result = recommend_products(
        recommendation_data,
        budget=15000,
        min_ram_gb=8,
        min_storage_gb=256,
        top_n=10
    )

    assert (result["ram_gb"] >= 8).all()
    assert (result["storage_gb"] >= 256).all()


def test_recommendation_uses_verified_offers(recommendation_data):
    from souqsmart.recommendation.scoring import recommend_products

    result = recommend_products(
        recommendation_data,
        budget=17000,
        top_n=10
    )

    assert len(result) > 0
    assert result["canonical_product_id"].is_unique



def test_recommendation_respects_explicit_brand(recommendation_data):
    from souqsmart.recommendation.scoring import recommend_products

    result = recommend_products(
        recommendation_data,
        budget=15000,
        top_n=10,
        brand="Samsung",
    )

    assert (result["brand"].str.casefold() == "samsung").all()

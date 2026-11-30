from souqsmart.data.catalog import load_catalog


def test_load_catalog():
    products = load_catalog()

    assert isinstance(products, list)
    assert len(products) > 0

    product_ids = [product.product_id for product in products]

    assert len(product_ids) == len(set(product_ids))
    assert any(product.offers for product in products)
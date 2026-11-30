from urllib.parse import urlparse


def classify_source_url(source_url: str) -> dict:
    """
    Classify the source URL structure.
    This checks the URL type, not the accuracy of the product offer.
    """

    parsed_url = urlparse(str(source_url))
    domain = parsed_url.netloc.lower().split(":")[0]
    path = parsed_url.path.rstrip("/").lower()

    is_priceteq = (
        domain == "priceteq.com"
        or domain.endswith(".priceteq.com")
    )

    is_kolasaar = (
        domain == "kolasaar.com"
        or domain.endswith(".kolasaar.com")
    )

    if is_priceteq and path == "/eg/phones":
        return {
            "source_type": "aggregator_listing_page",
            "url_status": "not_product_specific",
        }

    if is_kolasaar and path.startswith("/eg/en/phones/"):
        return {
            "source_type": "aggregator_product_page",
            "url_status": "product_page_requires_offer_check",
        }

    return {
        "source_type": "unknown_source",
        "url_status": "requires_manual_review",
    }


def audit_catalog(products):
    results = []

    for product in products:
        for offer in product.offers:
            source_info = classify_source_url(offer.source_url)

            results.append({
                "product_id": product.product_id,
                "product_name": product.name,
                "brand": product.brand,
                "store": offer.store,
                "price": float(offer.price),
                "source_url": str(offer.source_url),
                "source_type": source_info["source_type"],
                "url_status": source_info["url_status"],
            })

    return results
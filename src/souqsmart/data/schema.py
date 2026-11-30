
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl


class ProductReview(BaseModel):
    review_text: str
    source: str
    source_url: HttpUrl | None = None


class ProductOffer(BaseModel):
    store: str
    price: Decimal = Field(gt=0)
    currency: str = "EGP"
    source_url: HttpUrl
    price_checked_at: datetime
    availability: Literal[
        "available",
        "out_of_stock",
        "unknown"
    ] = "unknown"


class HistoricalOfferSnapshot(BaseModel):
    """A historical marketplace price; never eligible as a current offer."""

    canonical_product_id: str
    store: str
    price: Decimal = Field(gt=0)
    currency: str = "EGP"
    source_updated_at: datetime
    source_product_url: HttpUrl
    validity: Literal["HISTORICAL_ONLY"] = "HISTORICAL_ONLY"


class Product(BaseModel):
    product_id: str
    name: str
    brand: str
    category: str
    description: str

    specifications: dict[str, Any] = Field(default_factory=dict)

    offers: list[ProductOffer] = Field(default_factory=list)
    reviews: list[ProductReview] = Field(default_factory=list)

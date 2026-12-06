"""Short-lived in-process registry for direct retailer discovery results."""
from __future__ import annotations

import time
from typing import Any

_DISCOVERED_PRODUCTS: dict[str, tuple[float, dict[str, Any]]] = {}
TTL_SECONDS = 30 * 60


def register_discovered_product(product_id: str, product: dict[str, Any]) -> None:
    _DISCOVERED_PRODUCTS[str(product_id)] = (time.monotonic(), dict(product))


def get_discovered_products(product_ids: list[str]) -> list[dict[str, Any]]:
    now = time.monotonic()
    resolved: list[dict[str, Any]] = []
    expired: list[str] = []
    for product_id in product_ids:
        cached = _DISCOVERED_PRODUCTS.get(str(product_id))
        if cached is None:
            continue
        if now - cached[0] > TTL_SECONDS:
            expired.append(str(product_id))
            continue
        resolved.append(dict(cached[1]))
    for product_id in expired:
        _DISCOVERED_PRODUCTS.pop(product_id, None)
    return resolved

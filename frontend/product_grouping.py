"""Group duplicate retailer search cards by product identity for the Streamlit UI.

This is presentation-only: it does not change search, ranking, eligibility, or prices.
"""
from __future__ import annotations

import re
from collections import OrderedDict
from typing import Any

_COLOR_WORDS = {
    "black", "white", "blue", "light blue", "dark blue", "navy", "silver",
    "gray", "grey", "green", "red", "gold", "purple", "pink", "lavender",
    "graphite", "mint", "cream", "beige", "midnight", "starlight",
}
_SPEC_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:gb|tb|mb)\b", re.I)
_NOISE = {
    "dual", "sim", "lte", "4g", "5g", "3g", "wifi", "wi-fi", "unlocked",
    "global", "version", "middle", "east", "edition", "inch", "inches",
    "ram", "rom", "storage", "memory", "display", "screen", "new",
}


def _text(product: dict[str, Any]) -> str:
    return str(product.get("name") or product.get("title") or "").strip().lower()


def _color(product: dict[str, Any], title: str) -> str:
    explicit = product.get("color") or product.get("colour")
    if explicit:
        return re.sub(r"\s+", " ", str(explicit).strip().lower())
    # Longest phrases first so "light blue" is not reduced to "blue".
    for color in sorted(_COLOR_WORDS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(color)}\b", title):
            return color
    return ""


def _number(product: dict[str, Any], field: str, title: str, pattern: str) -> str:
    value = product.get(field)
    if value not in (None, ""):
        try:
            return str(int(float(value)))
        except (TypeError, ValueError):
            return str(value).strip().lower()
    match = re.search(pattern, title, re.I)
    return str(int(float(match.group(1)))) if match else ""


def _identity(product: dict[str, Any]) -> tuple[str, str, str, str, str]:
    title = _text(product)
    ram = _number(product, "ram_gb", title, r"\b(\d+(?:\.\d+)?)\s*gb\s*ram\b")
    storage = _number(product, "storage_gb", title, r"\b(\d+(?:\.\d+)?)\s*gb\s*(?:rom|storage)\b")
    if not storage:
        # In titles such as "4GB RAM 128GB", use the non-RAM GB capacity.
        capacities = re.findall(r"\b(\d+(?:\.\d+)?)\s*gb\b", title, re.I)
        ram_match = re.search(r"\b(\d+(?:\.\d+)?)\s*gb\s*ram\b", title, re.I)
        ram_value = ram_match.group(1) if ram_match else None
        remaining = [x for x in capacities if x != ram_value]
        if remaining:
            storage = str(int(float(remaining[-1])))
    network = str(product.get("network") or "").strip().lower()
    if not network:
        network = "5g" if re.search(r"\b5g\b", title) else "4g" if re.search(r"\b4g|lte\b", title) else ""
    color = _color(product, title)

    # Remove specs, colors and common merchandising words, leaving model identity.
    model = _SPEC_RE.sub(" ", title)
    model = re.sub(r"\b\d+(?:\.\d+)?\s*(?:inch|inches)\b", " ", model)
    model = re.sub(r"\b(?:" + "|".join(map(re.escape, sorted(_COLOR_WORDS, key=len, reverse=True))) + r")\b", " ", model)
    model = re.sub(r"\b(?:" + "|".join(map(re.escape, _NOISE)) + r")\b", " ", model)
    model = re.sub(r"[^a-z0-9]+", " ", model)
    model = re.sub(r"\s+", " ", model).strip()
    # A title with only a generic label should not cause unrelated products to merge.
    product_id = str(product.get("canonical_product_id") or product.get("product_id") or "")
    if len(model) < 3:
        model = product_id.lower() or title
    return model, ram, storage, network, color


def _offer_key(offer: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(offer.get("store") or "").strip().lower(),
        str(offer.get("url") or "").strip().lower(),
        str(offer.get("price") or "").strip(),
    )


def group_search_products(products: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge repeated cards while retaining distinct specs and color variants."""
    groups: OrderedDict[tuple[str, str, str, str, str], dict[str, Any]] = OrderedDict()
    valid_products = [row for row in products if isinstance(row, dict)]
    color_variants: dict[tuple[str, str, str, str], set[str]] = {}
    for row in valid_products:
        identity = _identity(row)
        base = identity[:4]
        if identity[4]:
            color_variants.setdefault(base, set()).add(identity[4])
    for original in valid_products:
        if not isinstance(original, dict):
            continue
        product = dict(original)
        key = _identity(product)
        # If one listing omits color and all matching listings agree on a single
        # color, attach it to that variant. If multiple colors exist, keep the
        # color-unknown listing separate rather than guessing.
        if not key[4] and len(color_variants.get(key[:4], set())) == 1:
            key = key[:4] + (next(iter(color_variants[key[:4]])),)
        if key not in groups:
            product["market_price_discovery"] = list(product.get("market_price_discovery") or [])
            groups[key] = product
            continue
        current = groups[key]
        # Prefer the record with more populated specification fields as card metadata.
        fields = ("name", "title", "product_id", "canonical_product_id", "ram_gb", "storage_gb", "network", "color", "price_status")
        score = lambda row: sum(row.get(field) not in (None, "", "Not specified") for field in fields)
        if score(product) > score(current):
            merged = dict(product)
            merged["market_price_discovery"] = list(current.get("market_price_discovery") or [])
            current.update(merged)
        existing = {_offer_key(x) for x in current.get("market_price_discovery", []) if isinstance(x, dict)}
        for offer in product.get("market_price_discovery") or []:
            if isinstance(offer, dict) and _offer_key(offer) not in existing:
                current.setdefault("market_price_discovery", []).append(dict(offer))
                existing.add(_offer_key(offer))
    return list(groups.values())

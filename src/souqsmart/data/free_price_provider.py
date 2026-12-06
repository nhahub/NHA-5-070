"""Free, self-hosted Egyptian retailer price discovery adapter.

This adapter calls the MIT-licensed egypt-price-scraper project as a local
Node CLI. It deliberately disables Pricena fallback so every returned listing
is sourced from a retailer directly. Results are discovery evidence only:
they are not promoted into the verified commercial-offer dataset or used for
budget eligibility/value scoring.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SCRAPER_DIR = PROJECT_ROOT / "integrations" / "egypt-price-scraper"
DEFAULT_SHOPS = (
    "btech,noon,amazon,jumia,compumarts,dream2000,raya,raneen,"
    "hyperone,kimostore,elnekhely,elbadr,maximumhardware,egyptlaptop"
)
_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
CACHE_TTL_SECONDS = 15 * 60


def _scraper_dir() -> Path:
    configured = os.getenv("SOUQSMART_PRICE_SCRAPER_DIR", "").strip()
    return Path(configured).expanduser() if configured else DEFAULT_SCRAPER_DIR


def _extract_json(stdout: str) -> dict[str, Any] | None:
    """Parse JSON output, tolerating harmless CLI banners around the payload."""
    text = stdout.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    starts = [position for position in (text.find("{\"listings\""), text.find("{\n")) if position >= 0]
    for start in starts:
        try:
            parsed, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


def normalize_scraper_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize CLI payload while excluding aggregator-relayed listings."""
    raw_listings = payload.get("listings", [])
    raw_sources = payload.get("sources", [])
    listings: list[dict[str, Any]] = []
    for item in raw_listings if isinstance(raw_listings, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            price = float(item.get("price"))
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        url = str(item.get("url") or "").strip()
        if not url.startswith("https://"):
            continue
        # The CLI's `via` field identifies fallback/aggregator results.
        via = str(item.get("via") or "direct").strip().lower()
        if via not in {"direct", "shop", "retailer", ""}:
            continue
        listings.append({
            "store": str(item.get("store") or item.get("source") or "Unknown store"),
            "source": str(item.get("source") or item.get("store") or "unknown"),
            "title": str(item.get("title") or "").strip(),
            "price": price,
            "currency": "EGP",
            "url": url,
            "rating": item.get("rating"),
            "rating_count": item.get("ratingCount"),
            "stock_note": item.get("sold"),
            "image": item.get("image"),
            "evidence_type": "direct_retailer_search_listing",
            "commercial_status": "unverified_discovery",
            "usage_note": (
                "Price discovered on a retailer page; verify the product, seller, "
                "stock and checkout price on the store before purchase. "
                "Not used for budget eligibility or recommendation scoring."
            ),
        })
    return {
        "listings": listings,
        "sources": raw_sources if isinstance(raw_sources, list) else [],
        "provider": "egypt-price-scraper",
        "price_status": "unverified_discovery" if listings else "no_direct_listings",
    }


def search_free_retail_prices(query: str, timeout_seconds: int = 35) -> dict[str, Any]:
    """Search direct Egyptian retailer pages through the local open-source CLI.

    Returns a structured unavailable status if Node/the scraper is not installed
    or if the network/provider fails. It never silently treats failures as zero
    results and never enables the Pricena aggregator fallback.
    """
    query = re.sub(r"\s+", " ", str(query or "")).strip()
    if not query:
        return {"listings": [], "sources": [], "provider": "egypt-price-scraper", "price_status": "empty_query"}

    shops = os.getenv("SOUQSMART_PRICE_SHOPS", DEFAULT_SHOPS).strip()
    cache_key = (query.casefold(), shops)
    now = time.monotonic()
    cached = _CACHE.get(cache_key)
    if cached and now - cached[0] < CACHE_TTL_SECONDS:
        result = dict(cached[1])
        result["cache_hit"] = True
        return result

    scraper_dir = _scraper_dir()
    cli = scraper_dir / "src" / "cli.ts"
    npm_exec = shutil.which("npx")
    if not cli.exists() or not npm_exec:
        return {
            "listings": [], "sources": [], "provider": "egypt-price-scraper",
            "price_status": "provider_not_installed",
            "message": "Install the free scraper integration using scripts/setup_free_price_provider.sh.",
        }

    command = [
        npm_exec, "--no-install", "tsx", str(cli),
        "--json", "--no-pricena", "--timeout", str(timeout_seconds),
        "--shops", shops, query,
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=scraper_dir,
            capture_output=True,
            text=True,
            timeout=max(timeout_seconds * 2, 60),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"listings": [], "sources": [], "provider": "egypt-price-scraper", "price_status": "provider_timeout"}
    except OSError as exc:
        return {"listings": [], "sources": [], "provider": "egypt-price-scraper", "price_status": "provider_execution_error", "message": str(exc)}

    payload = _extract_json(completed.stdout)
    if completed.returncode != 0 or payload is None:
        return {
            "listings": [], "sources": [], "provider": "egypt-price-scraper",
            "price_status": "provider_error",
            "message": (completed.stderr or completed.stdout or "No JSON response")[-1200:],
        }

    normalized = normalize_scraper_payload(payload)
    normalized["cache_hit"] = False
    _CACHE[cache_key] = (now, normalized)
    return normalized

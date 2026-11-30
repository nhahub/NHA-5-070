
"""Independent merchant-page verification for discovered shopping offers.

Only structured Product/Offer evidence from a direct merchant product page can
promote an offer to commercially verified. Aggregator snapshots are discovery
hints only and never become verification evidence.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
WAFFARI_AUDIT_GLOB = "waffari_normalized_audit_*.csv"
OUTPUT_PATH = PROCESSED_DIR / "merchant_verification_audit.csv"

AGGREGATOR_HOSTS = {
    "waffari.com", "www.waffari.com", "priceteq.com", "www.priceteq.com",
    "kolasaar.com", "www.kolasaar.com",
}

STORE_ALIASES = {
    "Ø¬ÙˆÙ…ÙŠØ§": ("jumia",),
    "jumia": ("jumia",),
    "Ù†ÙˆÙ†": ("noon",),
    "noon": ("noon",),
    "cairo cart": ("cairocart",),
    "cairocart": ("cairocart",),
    "imediastores.com": ("imediastores",),
    "imedia stores": ("imediastores",),
}

# Store names are normalized to lowercase before lookup. Normalize the alias
# keys in the same way so non-ASCII/misdecoded legacy labels still match.
NORMALIZED_STORE_ALIASES = {
    re.sub(r"\s+", " ", str(key).strip().lower()): value
    for key, value in STORE_ALIASES.items()
}


class _StructuredDataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_jsonld = False
        self._script_chunks: list[str] = []
        self._current: list[str] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag.lower() == "script":
            attr_map = {
                key.lower(): (value or "")
                for key, value in attrs
            }
            if "ld+json" in attr_map.get("type", "").lower():
                self._in_jsonld = True
                self._current = []

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._current.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_jsonld:
            self._script_chunks.append("".join(self._current))
            self._current = []
            self._in_jsonld = False

    @property
    def documents(self) -> list[Any]:
        parsed: list[Any] = []

        for chunk in self._script_chunks:
            try:
                parsed.append(json.loads(chunk))
            except (json.JSONDecodeError, TypeError):
                continue

        return parsed


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().strip(".")


def _is_aggregator(host: str) -> bool:
    return any(
        host == item or host.endswith("." + item)
        for item in AGGREGATOR_HOSTS
    )


def _same_site(first: str, second: str) -> bool:
    def canonical(host: str) -> str:
        return host.lower().removeprefix("www.")

    return canonical(first) == canonical(second)


def _store_matches(store: str, host: str) -> bool:
    store_key = re.sub(
        r"\s+",
        " ",
        str(store or "").strip().lower(),
    )

    aliases = NORMALIZED_STORE_ALIASES.get(store_key)

    if aliases is None:
        aliases = (
            re.sub(r"[^a-z0-9]", "", store_key),
        )

    compact_host = re.sub(r"[^a-z0-9]", "", host)

    return any(
        alias and alias in compact_host
        for alias in aliases
    )


def _walk_products(value: Any):
    if isinstance(value, dict):
        types = value.get("@type", [])

        if isinstance(types, str):
            types = [types]

        if any(
            str(item).lower().endswith("product")
            for item in types
        ):
            yield value

        for child in value.values():
            yield from _walk_products(child)

    elif isinstance(value, list):
        for child in value:
            yield from _walk_products(child)


def _offer_objects(product: dict[str, Any]) -> list[dict[str, Any]]:
    offers = product.get("offers", [])

    if isinstance(offers, dict):
        offers = [offers]

    if not isinstance(offers, list):
        return []

    return [
        item
        for item in offers
        if isinstance(item, dict)
    ]


def _flatten_text(value: Any) -> str:
    if isinstance(value, dict):
        return " ".join(
            _flatten_text(v)
            for v in value.values()
        )

    if isinstance(value, list):
        return " ".join(
            _flatten_text(v)
            for v in value
        )

    return str(value or "")


def _normal(value: str) -> str:
    return re.sub(
        r"[^a-z0-9]+",
        " ",
        str(value or "").lower(),
    ).strip()


def _spec_present(text: str, value: Any, unit: str) -> bool:
    if value is None or (
        isinstance(value, float) and math.isnan(value)
    ):
        return True

    number = (
        str(int(float(value)))
        if str(value).replace(".", "", 1).isdigit()
        else str(value)
    )

    compact = re.sub(r"\s+", "", text.lower())

    return (
        f"{number}{unit.lower()}" in compact
        or f"{number} {unit.lower()}" in text.lower()
    )


def _network_present(text: str, network: Any) -> bool:
    if network is None or (
        isinstance(network, float) and math.isnan(network)
    ):
        return True

    wanted = str(network).strip().upper()

    found = {
        item.upper()
        for item in re.findall(
            r"\b[2345]\s*G\b",
            text,
            flags=re.I,
        )
    }

    found = {
        re.sub(r"\s+", "", item)
        for item in found
    }

    return wanted in found


def _availability(value: Any) -> str:
    text = str(value or "").lower()

    if "instock" in text or "limitedavailability" in text:
        return "available"

    if "outofstock" in text or "soldout" in text:
        return "out_of_stock"

    return "unknown"


def _parse_price(value: Any) -> float | None:
    try:
        cleaned = re.sub(r"[^0-9.]", "", str(value))
        number = float(cleaned)

        return (
            number
            if math.isfinite(number) and number > 0
            else None
        )

    except (TypeError, ValueError):
        return None


def fetch_merchant_page(
    url: str,
    timeout: int = 10,
) -> tuple[str, str]:
    """Fetch a direct product page; return HTML and final URL."""

    parsed = urlparse(url)

    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("invalid_product_url")

    if _is_aggregator(_host(url)):
        raise ValueError("aggregator_url_not_merchant_page")

    request = Request(
        url,
        headers={
            "User-Agent": (
                "SouqSmartOfferVerifier/1.0 "
                "(+product-price-validation)"
            ),
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
        },
    )

    with urlopen(request, timeout=timeout) as response:
        final_url = response.geturl()

        if not _same_site(_host(final_url), _host(url)):
            raise ValueError("cross_domain_redirect")

        charset = (
            response.headers.get_content_charset()
            or "utf-8"
        )

        body = response.read(3_000_000)

        return body.decode(charset, errors="replace"), final_url


@dataclass
class VerificationResult:
    source_product_id: str
    source_url: str
    verification_status: str
    verification_source_type: str
    verification_url_status: str
    verification_scope: str
    checked_at: str
    observed_price: float | None
    observed_currency: str | None
    observed_availability: str
    evidence_name: str | None
    final_url: str | None
    verification_reason: str


def verify_offer(
    offer: dict[str, Any],
    fetcher: Callable[[str], tuple[str, str]] = fetch_merchant_page,
    now: datetime | None = None,
) -> VerificationResult:
    """Verify a discovered offer against structured data on its merchant page."""

    source_id = str(offer.get("source_product_id") or "")
    url = str(offer.get("source_url") or "")

    checked_at = (
        now or datetime.now(timezone.utc)
    ).astimezone(timezone.utc).isoformat()

    base = dict(
        source_product_id=source_id,
        source_url=url,
        verification_status="pending",
        verification_source_type="unknown_source",
        verification_url_status="requires_manual_review",
        verification_scope="not_verified",
        checked_at=checked_at,
        observed_price=None,
        observed_currency=None,
        observed_availability="unknown",
        evidence_name=None,
        final_url=None,
        verification_reason="verification_not_completed",
    )

    try:
        host = _host(url)

        if not host or _is_aggregator(host):
            raise ValueError("aggregator_url_not_merchant_page")

        if not _store_matches(str(offer.get("store", "")), host):
            raise ValueError("merchant_domain_does_not_match_store")

        # The URL belongs to the expected merchant.
        # Classify the source before attempting the network request.
        base.update(
            verification_source_type="merchant_offer_page",
            verification_url_status="merchant_offer_fetch_failed",
        )

        html, final_url = fetcher(url)

        if not _same_site(_host(final_url), host):
            raise ValueError("cross_domain_redirect")

        # The merchant page was fetched successfully.
        # Further checks will determine whether the offer is verifiable.
        base["verification_url_status"] = (
            "merchant_offer_check_incomplete"
        )

        final_path = _normal(
            unquote(urlparse(final_url).path)
        )

        if not final_path or final_path in {
            "",
            "home",
            "shop",
            "search",
            "category",
            "categories",
        }:
            raise ValueError("not_a_direct_product_page")

        parser = _StructuredDataParser()
        parser.feed(html)

        products = [
            product
            for doc in parser.documents
            for product in _walk_products(doc)
        ]

        if not products:
            raise ValueError("structured_product_evidence_missing")

        expected_name = str(
            offer.get("product_name")
            or offer.get("name")
            or ""
        )

        brand = str(offer.get("brand") or "")

        expected_tokens = [
            token
            for token in _normal(expected_name).split()
            if token not in {
                "smartphone",
                "mobile",
                "phone",
            }
        ]

        expected_text = _normal(
            brand + " " + expected_name
        )

        matching = []

        for product in products:
            product_text = _normal(
                _flatten_text(product)
            )

            if (
                expected_tokens
                and all(
                    token in product_text
                    for token in expected_tokens
                )
            ):
                matching.append((product, product_text))

        if not matching:
            raise ValueError("product_identity_mismatch")

        # Reject generic catalog/search pages even if they expose product cards.
        # At least one model-specific token must appear in the final URL slug.
        model_tokens = [
            token
            for token in expected_tokens
            if token not in {
                "samsung",
                "apple",
                "xiaomi",
                "oppo",
                "honor",
                "vivo",
                "realme",
                "tecno",
                "infinix",
                "motorola",
                "nokia",
            }
        ]

        if (
            model_tokens
            and not any(
                token in final_path.split()
                for token in model_tokens
            )
        ):
            raise ValueError("url_does_not_identify_product_page")

        product, product_text = matching[0]

        offers = _offer_objects(product)

        if not offers:
            raise ValueError("structured_offer_evidence_missing")

        evidence_text = _flatten_text(product)

        if not _spec_present(
            evidence_text,
            offer.get("ram_gb"),
            "gb",
        ):
            raise ValueError(
                "ram_specification_mismatch_or_missing"
            )

        if not _spec_present(
            evidence_text,
            offer.get("storage_gb"),
            "gb",
        ):
            raise ValueError(
                "storage_specification_mismatch_or_missing"
            )

        if not _network_present(
            evidence_text,
            offer.get("network"),
        ):
            raise ValueError(
                "network_specification_mismatch_or_missing"
            )

        candidates = []

        for item in offers:
            price = _parse_price(item.get("price"))
            currency = str(
                item.get("priceCurrency") or ""
            ).upper()

            availability = _availability(
                item.get("availability")
            )

            if price is not None:
                candidates.append(
                    (
                        item,
                        price,
                        currency,
                        availability,
                    )
                )

        if not candidates:
            raise ValueError("current_price_missing")

        # Prefer an explicitly in-stock offer; otherwise preserve the first
        # structured offer so the result can correctly report out-of-stock.
        selected = next(
            (
                item
                for item in candidates
                if item[3] == "available"
            ),
            candidates[0],
        )

        offer_obj, price, currency, availability = selected

        base.update(
            verification_source_type="merchant_offer_page",
            verification_url_status="merchant_offer_check_incomplete",
            evidence_name=str(product.get("name") or ""),
            final_url=final_url,
            observed_price=price,
            observed_currency=currency,
            observed_availability=availability,
        )

        if currency != "EGP":
            raise ValueError("unsupported_or_missing_currency")

        if availability == "out_of_stock":
            base.update(
                verification_status="out_of_stock",
                verification_url_status="merchant_offer_out_of_stock",
                verification_reason="merchant_page_reports_out_of_stock",
            )

            return VerificationResult(**base)

        if availability != "available":
            raise ValueError("merchant_availability_not_confirmed")

        base.update(
            verification_status="verified",
            verification_url_status="merchant_offer_verified",
            verification_scope="merchant_offer",
            verification_reason=(
                "product_specs_price_currency_and_stock_confirmed_on_merchant_page"
            ),
        )

        return VerificationResult(**base)

    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        base["verification_reason"] = (
            f"merchant_page_fetch_failed:{type(exc).__name__}"
        )

    except Exception as exc:
        base["verification_reason"] = (
            str(exc) or type(exc).__name__
        )

        if base.get("verification_source_type") == "merchant_offer_page":
            base["verification_url_status"] = (
                "merchant_offer_check_incomplete"
            )

    return VerificationResult(**base)


def _latest_waffari_audit() -> Path:
    paths = sorted(
        PROCESSED_DIR.glob(WAFFARI_AUDIT_GLOB)
    )

    if not paths:
        raise FileNotFoundError(
            f"No Waffari audit found in {PROCESSED_DIR}"
        )

    return paths[-1]


def refresh_merchant_verification_audit(
    audit_path: Path | None = None,
    output_path: Path = OUTPUT_PATH,
    max_workers: int = 5,
) -> pd.DataFrame:
    """Refresh independent merchant evidence for all identity-matched candidates."""

    source_path = audit_path or _latest_waffari_audit()
    frame = pd.read_csv(source_path)

    candidates = frame.loc[
        frame["match_status"]
        .astype(str)
        .str.upper()
        .eq("MATCH_CANDIDATE")
    ].copy()

    results: list[dict[str, Any]] = []
    records = candidates.to_dict(orient="records")

    # Enrich candidates with canonical catalog specifications.
    # Waffari's normalized audit intentionally contains discovery metadata,
    # not trusted technical specifications.
    mapping_path = (
        PROCESSED_DIR / "canonical_product_mapping.csv"
    )

    if mapping_path.exists():
        mapping = pd.read_csv(mapping_path)

        original_to_canonical = dict(
            zip(
                mapping["original_product_id"].astype(str),
                mapping["canonical_product_id"].astype(str),
            )
        )

        from souqsmart.data.catalog import load_catalog

        products = load_catalog()
        product_by_canonical: dict[str, Any] = {}

        for product in products:
            canonical_id = original_to_canonical.get(
                str(product.product_id)
            )

            if canonical_id and (
                canonical_id not in product_by_canonical
                or str(product.product_id) == canonical_id
            ):
                product_by_canonical[canonical_id] = product

        for record in records:
            product = product_by_canonical.get(
                str(record.get("canonical_product_id", ""))
            )

            if product is not None:
                specs = product.specifications or {}

                record["brand"] = product.brand
                record["product_name"] = product.name
                record["ram_gb"] = specs.get("ram_gb")
                record["storage_gb"] = specs.get("storage_gb")
                record["network"] = specs.get("network")

    with ThreadPoolExecutor(
        max_workers=max(1, max_workers)
    ) as executor:

        futures = {
            executor.submit(verify_offer, record): record
            for record in records
        }

        for future in as_completed(futures):
            result = future.result()
            results.append(asdict(result))

    output = pd.DataFrame(results)

    if not output.empty:
        output = (
            output.sort_values("source_product_id")
            .reset_index(drop=True)
        )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output.to_csv(output_path, index=False)

    return output

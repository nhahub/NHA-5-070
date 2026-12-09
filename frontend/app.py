"""SouqSmart - Streamlit front end (v2).

Backend contract (unchanged):
  POST   {API}/api/v1/chat            -> {reply, session_id, tool_results, request_id, agent_type}
  GET    {API}/api/v1/health
  GET    {API}/api/v1/analytics
  POST   {API}/api/v1/feedback
  DELETE {API}/api/v1/sessions/{id}
"""

import html
import inspect
import logging
import os
from typing import Any

import httpx
import streamlit as st
import streamlit.components.v1 as components

logger = logging.getLogger("souqsmart.ui")

API_BASE_URL = os.getenv("SOUQSMART_API_URL", "http://127.0.0.1:8000").rstrip("/")
CHAT_ENDPOINT = f"{API_BASE_URL}/api/v1/chat"
HEALTH_ENDPOINT = f"{API_BASE_URL}/api/v1/health"
ANALYTICS_ENDPOINT = f"{API_BASE_URL}/api/v1/analytics"
FEEDBACK_ENDPOINT = f"{API_BASE_URL}/api/v1/feedback"
CHAT_TIMEOUT = httpx.Timeout(120.0, connect=5.0)

VIEWS = ("Chat", "Compare", "History", "Analytics")
EXAMPLE_PROMPTS = (
    "Find Samsung Galaxy A17 4G and show me the available options and prices.",
    "Show phones with 8 GB RAM and 256 GB storage under 15,000 EGP.",
    "Compare the Galaxy A17 with similar phones.",
)

st.set_page_config(
    page_title="SouqSmart",
    page_icon="🛍️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Streamlit replaced `use_container_width` with `width="stretch"`; support both.
_STRETCH = (
    {"width": "stretch"}
    if "width" in inspect.signature(st.button).parameters
    else {"use_container_width": True}
)


# ---------- Helpers ----------
def esc(value: Any) -> str:
    """Escape any API-provided value before it goes into raw HTML."""
    return html.escape(str(value), quote=True)


def as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def money(value: Any, currency: str = "EGP") -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:,.0f} {currency}"
    return str(value) if value not in (None, "") else "Not available"


def spec_text(value: Any, suffix: str = "") -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:g}{suffix}"
    return "—"


def product_name(product: dict) -> str:
    return product.get("name") or product.get("title") or "Catalog product"


def product_key(product: dict) -> str | None:
    key = product.get("product_id") or product.get("canonical_product_id")
    return str(key) if key else None


def product_specifications(product: dict) -> list[tuple[str, str]]:
    """Return only meaningful, category-appropriate specifications."""
    title = product_name(product).lower()
    category = str(product.get("category") or "").lower()
    if category in {"washing_machine", "washing machine", "washer"} or any(
        token in title for token in ("washing machine", "washer", "غسالة")
    ):
        fields = (
            ("Capacity", product.get("capacity_kg"), " kg"),
            ("Dryer capacity", product.get("dryer_capacity_kg"), " kg"),
            ("Loading type", product.get("loading_type"), ""),
            ("Spin speed", product.get("spin_speed_rpm"), " RPM"),
        )
    elif category in {"smartphone", "phone", "mobile"} or any(
        token in title for token in ("phone", "smartphone", "iphone", "galaxy")
    ):
        fields = (
            ("RAM", product.get("ram_gb"), " GB"),
            ("Storage", product.get("storage_gb"), " GB"),
            ("Network", product.get("network"), ""),
        )
    else:
        fields = tuple(
            (label, product.get(key), suffix)
            for label, key, suffix in (
                ("RAM", "ram_gb", " GB"),
                ("Storage", "storage_gb", " GB"),
                ("Network", "network", ""),
            )
        )

    result = []
    for label, value, suffix in fields:
        if value in (None, "", "Not specified"):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            rendered = f"{value:g}{suffix}"
        else:
            rendered = f"{value}{suffix}"
        result.append((label, rendered))
    return result


def count_products(tool_results: list[dict]) -> int:
    return sum(
        len(item.get("results") or [])
        for item in tool_results
        if isinstance(item, dict) and item.get("tool") == "search_products"
        and isinstance(item.get("results"), list)
    )


# ---------- Visual system ----------
# A calm, ledger-like workspace. Deep teal for actions, one amber signal reserved
# for "no verified price", tabular figures so prices line up.
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700&family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700&display=swap');

    :root {
      --ink: #12222e; --ink-soft: #4a5b68; --ink-faint: #6b7a86;
      --teal: #0b6e75; --teal-deep: #08545a; --teal-wash: #e6f2f2;
      --amber: #a35f00; --amber-wash: #fdf4e3;
      --canvas: #f2f5f5; --surface: #ffffff; --line: #dde5e8;
      --radius-lg: 14px; --radius-sm: 8px;
    }

    html, body, [class*="css"] { font-family: 'Figtree', system-ui, sans-serif; }
    .stApp { background: var(--canvas); color: var(--ink); }
    [data-testid="stHeader"] { background: transparent; }
    .block-container { padding-top: 2rem; padding-bottom: 7rem; max-width: 1280px; }

    [data-testid="stBottom"] > div { background: var(--canvas); }
    [data-testid="stBottomBlockContainer"] {
      max-width: 1280px; padding-top: .75rem; padding-bottom: 1.25rem; padding-right: 27%;
    }
    @media (max-width: 1100px) { [data-testid="stBottomBlockContainer"] { padding-right: 1rem; } }
    footer { visibility: hidden; }
    hr { border-color: var(--line); margin: 1rem 0; }
    a { color: var(--teal); }

    /* Sidebar */
    [data-testid="stSidebar"] { background: var(--surface); border-right: 1px solid var(--line); }
    [data-testid="stSidebar"] > div { padding: 1.4rem 1rem 1rem; }
    .brand { display: flex; align-items: center; gap: 11px; margin-bottom: .4rem; }
    .brand-mark { width: 40px; height: 40px; border-radius: 10px; background: var(--teal);
      display: grid; place-items: center; font-size: 20px; }
    .brand-name { font: 700 20px 'Bricolage Grotesque', sans-serif; letter-spacing: -.3px; line-height: 1.1; }
    .brand-tag { color: var(--ink-faint); font-size: 12px; }
    .nav-label { color: var(--ink-faint); font-size: 12px; font-weight: 600; margin: .9rem 0 .2rem .2rem; }

    /* Header */
    .page-title { font: 700 30px 'Bricolage Grotesque', sans-serif; letter-spacing: -.6px; margin: 0; }
    .page-sub { color: var(--ink-soft); font-size: 15px; margin-top: 4px; max-width: 62ch; }

    /* Buttons */
    div.stButton > button, div.stFormSubmitButton > button, div.stDownloadButton > button {
      border-radius: var(--radius-sm); min-height: 40px; font-weight: 600;
      border: 1px solid var(--line); background: var(--surface); color: var(--ink);
      transition: border-color .12s ease, color .12s ease;
    }
    div.stButton > button:hover, div.stDownloadButton > button:hover { border-color: var(--teal); color: var(--teal); }
    div.stButton > button:focus-visible, div.stDownloadButton > button:focus-visible {
      outline: 2px solid var(--teal); outline-offset: 2px;
    }
    div.stButton > button[kind="primary"] { background: var(--teal); border-color: var(--teal); color: #fff; }
    div.stButton > button[kind="primary"]:hover { background: var(--teal-deep); border-color: var(--teal-deep); color: #fff; }

    /* Containers */
    [data-testid="stVerticalBlockBorderWrapper"] { border-radius: var(--radius-lg); background: var(--surface); }
    [data-testid="stChatInput"] { border: 1px solid var(--line); border-radius: var(--radius-lg);
      background: var(--surface); box-shadow: 0 2px 10px rgba(18,34,46,.06); }
    [data-testid="stChatInput"]:focus-within { border-color: var(--teal); box-shadow: 0 0 0 3px var(--teal-wash); }
    [data-testid="stChatInput"] textarea { font-family: 'Figtree', sans-serif; font-size: 15px; }
    [data-testid="stChatInputSubmitButton"] { background: var(--teal); color: #fff; border-radius: var(--radius-sm); }
    [data-testid="stChatInputSubmitButton"]:hover { background: var(--teal-deep); }
    [data-testid="stChatMessage"] { border: 1px solid var(--line); border-radius: var(--radius-lg);
      background: var(--surface); padding: 14px 16px; margin-bottom: 10px; }
    [data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) { background: var(--teal-wash); border-color: #cfe5e6; }
    [data-testid="stExpander"] { border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--surface); }

    /* Welcome */
    .welcome { background: var(--surface); border: 1px solid var(--line); border-left: 4px solid var(--teal);
      border-radius: var(--radius-lg); padding: 20px 22px; margin: 6px 0 14px; }
    .welcome h3 { font: 700 20px 'Bricolage Grotesque', sans-serif; margin: 0 0 6px; }
    .welcome p { color: var(--ink-soft); font-size: 14px; line-height: 1.6; margin: 0; max-width: 64ch; }
    .try-label { color: var(--ink-faint); font-size: 12px; font-weight: 600; margin: 4px 0 6px; }

    /* Product card */
    .p-name { font: 700 18px 'Bricolage Grotesque', sans-serif; letter-spacing: -.2px; }
    .p-id { color: var(--ink-faint); font-size: 12px; margin-top: 2px; }
    .specs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 14px 0; }
    .spec { background: var(--canvas); border-radius: var(--radius-sm); padding: 9px 12px; }
    .spec-k { color: var(--ink-faint); font-size: 12px; }
    .spec-v { font-weight: 600; font-size: 15px; font-variant-numeric: tabular-nums; margin-top: 1px; }

    .price { display: flex; align-items: baseline; justify-content: space-between; gap: 12px;
      border-radius: var(--radius-sm); padding: 12px 14px; margin-top: 4px; }
    .price-live { background: var(--teal-wash); border-left: 4px solid var(--teal); }
    .price-none { background: var(--amber-wash); border-left: 4px solid var(--amber); }
    .price-label { font-size: 13px; font-weight: 600; }
    .price-live .price-label { color: var(--teal-deep); }
    .price-none .price-label { color: var(--amber); }
    .price-value { font: 700 22px 'Bricolage Grotesque', sans-serif; font-variant-numeric: tabular-nums; color: var(--ink); }
    .price-status { color: var(--ink-soft); font-size: 12px; margin: 8px 2px 0; }

    .offer { display: flex; justify-content: space-between; align-items: center; gap: 12px;
      padding: 9px 2px; border-bottom: 1px solid var(--line); font-size: 13px; }
    .offer:last-child { border-bottom: 0; }
    .offer-store { font-weight: 600; color: var(--ink); }
    .offer-date { color: var(--ink-faint); font-size: 12px; margin-top: 1px; }
    .offer-price { font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .offer-note { color: var(--ink-soft); font-size: 12px; padding: 0 2px 8px; }
    .disc-title { font-weight: 700; font-size: 13px; margin: 14px 0 2px; color: var(--ink); }

    .section-title { font-weight: 700; font-size: 14px; margin: 6px 0 10px; color: var(--ink-soft); }

    /* Side panel */
    .side-title { font: 700 15px 'Bricolage Grotesque', sans-serif; margin-bottom: 10px; }
    .kv { display: flex; justify-content: space-between; padding: 7px 0; border-bottom: 1px solid var(--line); font-size: 13px; }
    .kv:last-of-type { border-bottom: 0; }
    .kv span:first-child { color: var(--ink-faint); }
    .kv span:last-child { font-weight: 600; font-variant-numeric: tabular-nums; }
    .note { color: var(--ink-soft); font-size: 12.5px; line-height: 1.6; }
    .empty { text-align: center; padding: 30px 18px; background: var(--surface);
      border: 1px dashed var(--line); border-radius: var(--radius-lg); color: var(--ink-soft); font-size: 14px; }
    .empty b { display: block; color: var(--ink); margin-bottom: 4px; font-size: 15px; }
    .status { display: inline-flex; align-items: center; gap: 7px; font-size: 13px; font-weight: 600; }
    .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
    .dot-on { background: #1f9d6b; } .dot-off { background: #c24a3d; }

    @media (max-width: 760px) { .specs { grid-template-columns: 1fr; } }
    @media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------- State and API ----------
def init_state() -> None:
    defaults = {
        "messages": [],
        "session_id": None,
        "active_view": "Chat",
        "latest_products": [],
        "latest_comparison": [],
        "pending_prompt": None,
        "awaiting_reply": False,
        "flash": None,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


@st.cache_data(ttl=10, show_spinner=False)
def backend_status() -> bool:
    try:
        httpx.get(HEALTH_ENDPOINT, timeout=3.0).raise_for_status()
        return True
    except httpx.HTTPError:
        return False


@st.cache_data(ttl=5, show_spinner=False)
def fetch_analytics() -> dict[str, Any]:
    """Aggregate analytics from the backend (cached briefly; Refresh clears it)."""
    try:
        response = httpx.get(ANALYTICS_ENDPOINT, timeout=5.0)
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else {}
    except (httpx.HTTPError, ValueError):
        logger.exception("Failed to fetch analytics")
        return {}


def go_to(view: str) -> None:
    st.session_state.active_view = view
    st.rerun()


def queue_prompt(prompt: str) -> None:
    st.session_state.pending_prompt = prompt
    st.session_state.active_view = "Chat"
    st.rerun()


def new_chat() -> None:
    session_id = st.session_state.get("session_id")
    if session_id:
        try:
            httpx.delete(f"{API_BASE_URL}/api/v1/sessions/{session_id}", timeout=3.0)
        except httpx.HTTPError:
            pass
    st.session_state.update(
        messages=[], session_id=None, latest_products=[], latest_comparison=[],
        active_view="Chat", pending_prompt=None, awaiting_reply=False, flash=None,
    )


def absorb_tool_results(tool_results: list[dict]) -> None:
    for item in tool_results:
        if not isinstance(item, dict):
            continue
        records = item.get("results") or []
        if not isinstance(records, list):
            continue
        if item.get("tool") == "search_products":
            st.session_state.latest_products = records
            # A new search changes the product set; drop the stale comparison.
            st.session_state.latest_comparison = []
        elif item.get("tool") == "compare_products":
            st.session_state.latest_comparison = records


def _assistant_error(text: str) -> None:
    st.session_state.messages.append(
        {"role": "assistant", "content": text, "tool_results": [], "error": True}
    )


def ask_agent(message: str, _retry_on_expired: bool = True) -> None:
    payload: dict[str, Any] = {"message": message}
    session_id = st.session_state.session_id
    if session_id:
        payload["session_id"] = session_id

    try:
        response = httpx.post(CHAT_ENDPOINT, json=payload, timeout=CHAT_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        reply = data.get("reply")
        new_session_id = data.get("session_id")
        if not isinstance(reply, str) or not new_session_id:
            raise ValueError("The API response is missing session_id or reply.")

        tool_results = data.get("tool_results") or []
        st.session_state.session_id = new_session_id
        absorb_tool_results(tool_results)
        st.session_state.messages.append({
            "role": "assistant", "content": reply, "tool_results": tool_results,
            "request_id": data.get("request_id"),
            "agent_type": data.get("agent_type", "supervisor"),
            "feedback_submitted": False,
        })
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        # Session expired on the backend (e.g. restart): start a fresh one once.
        if status in (404, 410) and session_id and _retry_on_expired:
            st.session_state.session_id = None
            return ask_agent(message, _retry_on_expired=False)
        logger.error("API error %s: %s", status, exc.response.text)
        _assistant_error(f"The service returned an error (code {status}). Try again in a moment.")
    except httpx.TimeoutException:
        _assistant_error("The request took too long. Try again, or narrow the search.")
    except httpx.HTTPError as exc:
        logger.error("Connection error: %s", exc)
        _assistant_error(
            f"Can't reach the SouqSmart service at {API_BASE_URL}. "
            "Check that the backend is running, then try again."
        )
    except (ValueError, TypeError) as exc:
        logger.error("Bad API response: %s", exc)
        _assistant_error("The service sent a response this app couldn't read. Try again.")


# ---------- Reusable UI ----------
def render_product_card(product: dict) -> None:
    pid = product_key(product) or "Not specified"
    price = product.get("price")
    specs = product_specifications(product)
    specs_html = (
        '<div class="specs">' + "".join(
            f'<div class="spec"><div class="spec-k">{esc(label)}</div>'
            f'<div class="spec-v">{esc(value)}</div></div>'
            for label, value in specs
        ) + "</div>"
        if specs else ""
    )

    with st.container(border=True):
        st.markdown(
            f'<div class="p-name">{esc(product_name(product))}</div>'
            f'<div class="p-id">Product ID: {esc(pid)}</div>'
            f'{specs_html}',
            unsafe_allow_html=True,
        )

        if price is None:
            st.markdown(
                '<div class="price price-none"><span class="price-label">No verified current price</span></div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f'<div class="price price-live"><span class="price-label">Current eligible price</span>'
                f'<span class="price-value">{esc(money(price))}</span></div>',
                unsafe_allow_html=True,
            )
        if product.get("price_status"):
            st.markdown(f'<div class="price-status">{esc(product["price_status"])}</div>', unsafe_allow_html=True)

        discoveries = [o for o in (product.get("market_price_discovery") or []) if isinstance(o, dict)]
        if discoveries:
            rows = []
            for offer in discoveries:
                store = esc(offer.get("store") or "Retailer")
                amount = esc(money(offer.get("price"), offer.get("currency") or "EGP"))
                url = str(offer.get("url") or "")
                label = (
                    f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{store} ↗</a>'
                    if url.startswith("https://") else store
                )
                rows.append(
                    f'<div class="offer"><div class="offer-store">{label}</div>'
                    f'<div class="offer-price">{amount}</div></div>'
                )
            st.markdown(
                '<div class="disc-title">Retailer price discoveries (unverified)</div>' + "".join(rows),
                unsafe_allow_html=True,
            )
            st.caption(
                "Discovery results, not verified checkout prices. Confirm variant, seller, "
                "stock and final price with the retailer."
            )

        historical = product.get("historical_prices") or product.get("historical_offers") or []
        if isinstance(historical, list) and historical:
            with st.expander(f"Historical price references ({len(historical)}) — not current offers"):
                for offer in historical:
                    if not isinstance(offer, dict):
                        continue
                    note = offer.get("price_usage_note")
                    st.markdown(
                        f'<div class="offer"><div>'
                        f'<div class="offer-store">{esc(offer.get("store") or "Store not specified")}</div>'
                        f'<div class="offer-date">{esc(offer.get("source_updated_at") or "Date not specified")}</div>'
                        f'</div><div class="offer-price">'
                        f'{esc(money(offer.get("price"), offer.get("currency") or "EGP"))}</div></div>'
                        + (f'<div class="offer-note">{esc(note)}</div>' if note else ""),
                        unsafe_allow_html=True,
                    )


def render_tool_results(tool_results: list[dict]) -> None:
    for item in tool_results:
        if not isinstance(item, dict):
            continue
        tool_name = item.get("tool")
        records = item.get("results") or []
        if tool_name == "search_products":
            st.markdown('<div class="section-title">Product search results</div>', unsafe_allow_html=True)
            cards = [p for p in records if isinstance(p, dict)] if isinstance(records, list) else []
            if cards:
                for product in cards:
                    render_product_card(product)
            else:
                st.info("No retailer listings or catalog matches were found for this search.")
        elif tool_name == "compare_products":
            st.markdown('<div class="section-title">Product comparison</div>', unsafe_allow_html=True)
            if isinstance(records, list) and records and all(isinstance(r, dict) for r in records):
                st.dataframe(records, hide_index=True, **_STRETCH)
            else:
                st.info("No comparison rows were returned.")


def render_feedback(message: dict, index: int) -> None:
    """One explicit feedback response per assistant turn, tucked into an expander."""
    request_id = message.get("request_id")
    session_id = st.session_state.get("session_id")
    if not request_id or not session_id or message.get("error"):
        return
    if message.get("feedback_submitted"):
        st.caption("✓ Feedback recorded. Thank you.")
        return

    reasons = {
        "relevance": "Result relevance", "price_accuracy": "Price accuracy",
        "comparison_quality": "Comparison quality", "other": "Other",
    }
    with st.expander("Rate this answer"):
        reason = st.selectbox(
            "What is your feedback about?", list(reasons), format_func=reasons.__getitem__,
            key=f"feedback_reason_{index}",
        )
        cols = st.columns(3)
        for col, (rating, label) in zip(
            cols, [("good", "👍 Good"), ("partial", "😐 Partly"), ("bad", "👎 Not helpful")]
        ):
            if col.button(label, key=f"feedback_{rating}_{index}", **_STRETCH):
                product_ids = sorted({
                    key
                    for item in (message.get("tool_results") or []) if isinstance(item, dict)
                    for row in (item.get("results") or []) if isinstance(row, dict)
                    if (key := product_key(row))
                })
                payload = {
                    "session_id": session_id, "request_id": request_id,
                    "agent_type": message.get("agent_type", "supervisor"),
                    "rating": rating, "reason": reason, "product_ids": product_ids,
                }
                try:
                    httpx.post(FEEDBACK_ENDPOINT, json=payload, timeout=8.0).raise_for_status()
                    message["feedback_submitted"] = True
                    st.rerun()
                except httpx.HTTPError as exc:
                    logger.error("Feedback submission failed: %s", exc)
                    st.error("Could not save feedback. Please try again.")


def render_summary() -> None:
    products = [p for p in st.session_state.latest_products if isinstance(p, dict)]
    with st.container(border=True):
        st.markdown('<div class="side-title">Top match</div>', unsafe_allow_html=True)
        if not products:
            st.markdown(
                '<div class="note">No product yet. The best match from your latest search appears here.</div>',
                unsafe_allow_html=True,
            )
        else:
            product = products[0]
            st.markdown(f'<b>{esc(product_name(product))}</b>', unsafe_allow_html=True)
            st.caption(product_key(product) or "Product")
            summary_specs = product_specifications(product)
            if summary_specs:
                st.markdown(
                    "".join(
                        f'<div class="kv"><span>{esc(label)}</span><span>{esc(value)}</span></div>'
                        for label, value in summary_specs
                    ),
                    unsafe_allow_html=True,
                )
            st.write("")
            discoveries = [
                offer for offer in (product.get("market_price_discovery") or [])
                if isinstance(offer, dict) and offer.get("price") not in (None, "")
            ]
            if product.get("price") is None:
                st.warning("No verified current offer")
                if discoveries:
                    st.caption("Unverified retailer price discovery found; checkout price and stock are not confirmed.")
            else:
                st.success(money(product.get("price")))
            if len(products) > 1:
                st.caption(f"+{len(products) - 1} more in your latest search")

    with st.container(border=True):
        st.markdown('<div class="side-title">Quick actions</div>', unsafe_allow_html=True)
        if st.button("Compare these products", key="qa_compare", **_STRETCH):
            if len(products) >= 2:
                queue_prompt("Compare the products from my latest search side by side.")
            else:
                st.session_state.flash = "Search for at least two products first, then compare them."
                go_to("Chat")
        if st.button("Find within a budget", key="qa_budget", **_STRETCH):
            queue_prompt("Find products within my budget. Ask me for my budget if it is not known.")
        if st.button("Show alternatives", key="qa_alt", disabled=not products, **_STRETCH):
            queue_prompt("Show me alternatives to the product I just searched for.")

    with st.container(border=True):
        st.markdown('<div class="side-title">How prices are shown</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="note">Verified current offers and historical price snapshots are kept separate. '
            "Historical prices are references only, never live-price claims. If a price is stale or "
            "unverified, SouqSmart says so.</div>",
            unsafe_allow_html=True,
        )


def transcript_text() -> str:
    lines = []
    for m in st.session_state.messages:
        who = "You" if m["role"] == "user" else "SouqSmart"
        lines.append(f"{who}:\n{m['content']}\n")
    return "\n".join(lines)


# ---------- Views ----------
def view_chat() -> None:
    if st.session_state.flash:
        st.info(st.session_state.flash)
        st.session_state.flash = None

    # Quick actions queue a prompt; turn it into a normal user turn.
    pending = st.session_state.pending_prompt
    if pending:
        st.session_state.pending_prompt = None
        st.session_state.messages.append({"role": "user", "content": pending})
        st.session_state.awaiting_reply = True

    messages = st.session_state.messages
    if not messages:
        st.markdown(
            '<div class="welcome"><h3>Tell us what you need</h3>'
            "<p>Add a budget, brand, RAM, storage, or network preference and SouqSmart will search the catalog.</p></div>"
            '<div class="try-label">Try one of these</div>',
            unsafe_allow_html=True,
        )
        for i, example in enumerate(EXAMPLE_PROMPTS):
            if st.button(example, key=f"example_{i}", **_STRETCH):
                queue_prompt(example)

    last_assistant = max(
        (i for i, m in enumerate(messages) if m["role"] == "assistant"), default=-1
    )
    for idx, message in enumerate(messages):
        with st.chat_message(message["role"], avatar="🛍️" if message["role"] == "assistant" else "👤"):
            st.markdown(message["content"])
            if message["role"] != "assistant":
                continue
            tool_results = message.get("tool_results") or []
            if idx == last_assistant:
                render_tool_results(tool_results)
            elif count_products(tool_results) or tool_results:
                # Older turns collapse so the conversation stays scannable.
                with st.expander("Show results from this turn"):
                    render_tool_results(tool_results)
            if message.get("error") and idx == len(messages) - 1:
                if st.button("↻ Try again", key=f"retry_{idx}"):
                    messages.pop()
                    st.session_state.awaiting_reply = True
                    st.rerun()
            render_feedback(message, idx)

    # The user's message is already on screen; show progress in the reply bubble.
    if st.session_state.awaiting_reply and messages and messages[-1]["role"] == "user":
        with st.chat_message("assistant", avatar="🛍️"):
            with st.spinner("Searching the catalog…"):
                ask_agent(messages[-1]["content"])
        st.session_state.awaiting_reply = False
        st.rerun()

    if messages:  # keep the newest message in view
        try:
            components.html(
                "<script>const d=window.parent.document;"
                "const s=d.querySelector('[data-testid=\"stMain\"]')||d.querySelector('section.main');"
                "if(s){s.scrollTo({top:s.scrollHeight});}</script>",
                height=0,
            )
        except Exception:
            pass


def view_compare() -> None:
    st.markdown("### Compare products")
    st.markdown('<div class="page-sub">Side-by-side results returned by SouqSmart.</div>', unsafe_allow_html=True)
    st.write("")
    products = [p for p in st.session_state.latest_products if isinstance(p, dict)]
    if st.session_state.latest_comparison:
        st.dataframe(st.session_state.latest_comparison, hide_index=True, **_STRETCH)
    elif len(products) >= 2:
        st.info("Products were found, but there is no comparison yet.")
        if st.button("Compare these products", key="compare_now", type="primary"):
            queue_prompt("Compare the products from my latest search side by side.")
        for product in products:
            render_product_card(product)
    elif products:
        st.info("Only one product was found. Search for another to compare.")
        render_product_card(products[0])
    else:
        st.markdown(
            '<div class="empty"><b>Nothing to compare yet</b>Search for two or more products in Chat, '
            "then ask SouqSmart to compare them.</div>",
            unsafe_allow_html=True,
        )


def view_history() -> None:
    st.markdown("### Conversation history")
    messages = st.session_state.messages
    if not messages:
        st.markdown(
            '<div class="empty"><b>No messages yet</b>Your conversation will appear here.</div>',
            unsafe_allow_html=True,
        )
        return
    st.download_button(
        "Download transcript", transcript_text(), file_name="souqsmart-chat.txt",
        mime="text/plain", key="dl_transcript",
    )
    for message in messages:
        role = "You" if message["role"] == "user" else "SouqSmart"
        preview = message["content"].replace("\n", " ")[:70]
        with st.expander(f"{role}: {preview}"):
            st.markdown(message["content"])


def view_analytics() -> None:
    st.markdown("### SouqSmart Analytics")
    st.markdown(
        '<div class="page-sub">Usage activity and query-embedding cache performance.</div>',
        unsafe_allow_html=True,
    )
    refresh_col, status_col = st.columns([1, 4], vertical_alignment="center")
    if refresh_col.button("Refresh", key="refresh_analytics", **_STRETCH):
        fetch_analytics.clear()
        st.rerun()
    status_col.caption("Values are fetched from the running API.")

    stats = fetch_analytics()
    if not stats:
        st.error(
            "Analytics could not be loaded. Check that the backend is running "
            "and that /api/v1/analytics is available."
        )
        return

    fb = stats.get("feedback") if isinstance(stats.get("feedback"), dict) else {}
    st.markdown("#### User feedback")
    f1, f2, f3 = st.columns(3)
    f1.metric("Feedback responses", f"{as_int(fb.get('total_feedback')):,}")
    f2.metric("Positive rate", f"{as_float(fb.get('positive_feedback_rate')):.1f}%")
    f3.metric("Good + relevance", f"{as_float(fb.get('good_relevance_rate')):.1f}%")
    st.caption("Feedback is an explicit user signal, not a substitute for ground-truth accuracy evaluation.")
    with st.expander("Feedback breakdown"):
        for title, key in (("By rating", "ratings"), ("By reason", "reasons"), ("By agent", "by_agent")):
            st.write(title, fb.get(key) or {})
        if fb.get("daily_trend"):
            st.dataframe(fb["daily_trend"], hide_index=True, **_STRETCH)

    st.markdown("#### Shopping activity")
    c1, c2, c3 = st.columns(3)
    c1.metric("Total searches", f"{as_int(stats.get('total_searches')):,}")
    c2.metric("Total comparisons", f"{as_int(stats.get('total_comparisons')):,}")
    c3.metric("Products returned", f"{as_int(stats.get('products_returned')):,}")

    st.markdown("---")
    st.markdown("#### Query-embedding cache")
    hit_rate = min(max(as_float(stats.get("cache_hit_rate")), 0.0), 100.0)
    h1, h2, h3 = st.columns(3)
    h1.metric("Cache hits", f"{as_int(stats.get('cache_hits')):,}")
    h2.metric("Cache misses", f"{as_int(stats.get('cache_misses')):,}")
    h3.metric("Cache hit rate", f"{hit_rate:.2f}%")
    st.progress(hit_rate / 100.0)
    st.caption(
        f"Cache entries: {as_int(stats.get('cache_size'))} / {as_int(stats.get('cache_capacity'))}"
    )
    st.info(
        "These are in-memory aggregate counters and reset when the backend restarts. "
        "Cache hit rate measures query-embedding reuse; it does not represent cached "
        "product-search results or total application response speed."
    )


# ---------- Page ----------
init_state()
is_online = backend_status()

with st.sidebar:
    st.markdown(
        '<div class="brand"><div class="brand-mark">🛍️</div>'
        '<div><div class="brand-name">SouqSmart</div><div class="brand-tag">AI shopping assistant</div></div></div>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="nav-label">Workspace</div>', unsafe_allow_html=True)
    for view_name in VIEWS:
        if st.button(
            view_name, key=f"nav_{view_name}",
            type="primary" if st.session_state.active_view == view_name else "secondary",
            **_STRETCH,
        ):
            go_to(view_name)

    st.markdown("---")
    dot, label = ("dot-on", "Backend connected") if is_online else ("dot-off", "Backend unavailable")
    st.markdown(f'<span class="status"><span class="dot {dot}"></span>{label}</span>', unsafe_allow_html=True)
    st.caption(f"API: {API_BASE_URL}")
    if st.button("Start new chat", key="sidebar_new_chat", **_STRETCH):
        new_chat()
        st.rerun()
    st.markdown("---")
    st.caption("Search smarter. Compare clearly. Buy confidently.")

st.markdown(
    '<div class="page-title">Find the right product</div>'
    '<div class="page-sub">Search the catalog, compare specifications, and check prices with clear freshness labels.</div>',
    unsafe_allow_html=True,
)
st.markdown("---")

if not is_online:
    st.warning(f"The backend at {API_BASE_URL} isn't responding. You can browse, but searches will fail until it's back.")

workspace, insights = st.columns([3.15, 1.1], gap="large")
with workspace:
    {"Chat": view_chat, "Compare": view_compare,
     "History": view_history, "Analytics": view_analytics}[st.session_state.active_view]()
with insights:
    render_summary()

# Chat input lives at the top level so Streamlit pins it to the bottom of the screen.
if st.session_state.active_view == "Chat":
    prompt = st.chat_input(
        "Ask about a product, budget, or comparison",
        disabled=st.session_state.awaiting_reply,
    )
    if prompt and prompt.strip():
        st.session_state.messages.append({"role": "user", "content": prompt.strip()})
        st.session_state.awaiting_reply = True
        st.rerun()

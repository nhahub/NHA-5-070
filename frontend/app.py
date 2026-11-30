"""SouqSmart - Streamlit front end.

Same backend contract as before:
  POST   {API}/api/v1/chat            -> {reply, session_id, tool_results}
  GET    {API}/api/v1/health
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


def esc(value: Any) -> str:
    """Escape any API-provided value before it goes into raw HTML."""
    return html.escape(str(value), quote=True)


# ---------- Visual system ----------
# Direction: a calm, ledger-like workspace. Deep teal for actions, a single
# amber signal reserved for "no verified price", and tabular figures so prices
# line up. The price block is the one distinctive element; everything else
# stays quiet.
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700&family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700&display=swap');

    :root {
      --ink: #12222e;
      --ink-soft: #4a5b68;
      --ink-faint: #7b8a96;
      --teal: #0b6e75;
      --teal-deep: #08545a;
      --teal-wash: #e6f2f2;
      --amber: #b86e00;
      --amber-wash: #fdf4e3;
      --canvas: #f2f5f5;
      --surface: #ffffff;
      --line: #dde5e8;
      --radius-lg: 14px;
      --radius-sm: 8px;
    }

    html, body, [class*="css"] { font-family: 'Figtree', system-ui, sans-serif; }
    .stApp { background: var(--canvas); color: var(--ink); }
    [data-testid="stHeader"] { background: transparent; }
    .block-container { padding-top: 2rem; padding-bottom: 7rem; max-width: 1280px; }

    /* Pinned chat bar: solid canvas behind it, aligned with the chat column */
    [data-testid="stBottom"] > div { background: var(--canvas); }
    [data-testid="stBottomBlockContainer"] {
      max-width: 1280px; padding-top: .75rem; padding-bottom: 1.25rem;
      padding-right: 27%;
    }
    @media (max-width: 1100px) { [data-testid="stBottomBlockContainer"] { padding-right: 1rem; } }
    footer { visibility: hidden; }
    hr { border-color: var(--line); margin: 1rem 0; }

    /* Sidebar */
    [data-testid="stSidebar"] { background: var(--surface); border-right: 1px solid var(--line); }
    [data-testid="stSidebar"] > div { padding: 1.4rem 1rem 1rem; }
    .brand { display: flex; align-items: center; gap: 11px; margin-bottom: .4rem; }
    .brand-mark {
      width: 40px; height: 40px; border-radius: 10px; background: var(--teal);
      display: grid; place-items: center; font-size: 20px;
    }
    .brand-name { font: 700 20px 'Bricolage Grotesque', sans-serif; letter-spacing: -.3px; line-height: 1.1; }
    .brand-tag { color: var(--ink-faint); font-size: 12px; }
    .nav-label { color: var(--ink-faint); font-size: 12px; font-weight: 600; margin: .9rem 0 .2rem .2rem; }

    /* Page header */
    .page-title { font: 700 30px 'Bricolage Grotesque', sans-serif; letter-spacing: -.6px; margin: 0; }
    .page-sub { color: var(--ink-soft); font-size: 15px; margin-top: 4px; max-width: 62ch; }

    /* Buttons */
    div.stButton > button, div.stFormSubmitButton > button {
      border-radius: var(--radius-sm); min-height: 40px; font-weight: 600;
      border: 1px solid var(--line); background: var(--surface); color: var(--ink);
      transition: border-color .12s ease, color .12s ease;
    }
    div.stButton > button:hover { border-color: var(--teal); color: var(--teal); }
    div.stButton > button:focus-visible, div.stFormSubmitButton > button:focus-visible {
      outline: 2px solid var(--teal); outline-offset: 2px;
    }
    div.stButton > button[kind="primary"], div.stFormSubmitButton > button[kind="primary"],
    div.stFormSubmitButton > button[kind="primaryFormSubmit"] {
      background: var(--teal); border-color: var(--teal); color: #fff;
    }
    div.stButton > button[kind="primary"]:hover,
    div.stFormSubmitButton > button:hover { background: var(--teal-deep); border-color: var(--teal-deep); color: #fff; }

    /* Containers */
    [data-testid="stVerticalBlockBorderWrapper"] { border-radius: var(--radius-lg); background: var(--surface); }
    div[data-testid="stForm"] {
      border: 1px solid var(--line); border-radius: var(--radius-lg);
      background: var(--surface); padding: 10px 12px 2px;
    }
    [data-testid="stChatInput"] {
      border: 1px solid var(--line); border-radius: var(--radius-lg);
      background: var(--surface); box-shadow: 0 2px 10px rgba(18,34,46,.06);
    }
    [data-testid="stChatInput"]:focus-within {
      border-color: var(--teal); box-shadow: 0 0 0 3px var(--teal-wash);
    }
    [data-testid="stChatInput"] textarea { font-family: 'Figtree', sans-serif; font-size: 15px; }
    [data-testid="stChatInputSubmitButton"] { background: var(--teal); color: #fff; border-radius: var(--radius-sm); }
    [data-testid="stChatInputSubmitButton"]:hover { background: var(--teal-deep); }
    [data-testid="stChatMessage"] {
      border: 1px solid var(--line); border-radius: var(--radius-lg);
      background: var(--surface); padding: 14px 16px; margin-bottom: 10px;
    }
    [data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) {
      background: var(--teal-wash); border-color: #cfe5e6;
    }
    [data-testid="stExpander"] { border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--surface); }

    /* Welcome */
    .welcome {
      background: var(--surface); border: 1px solid var(--line); border-left: 4px solid var(--teal);
      border-radius: var(--radius-lg); padding: 20px 22px; margin: 6px 0 18px;
    }
    .welcome h3 { font: 700 20px 'Bricolage Grotesque', sans-serif; margin: 0 0 6px; }
    .welcome p { color: var(--ink-soft); font-size: 14px; line-height: 1.6; margin: 0; max-width: 64ch; }
    .welcome .try { margin-top: 12px; color: var(--teal-deep); font-size: 13px; font-weight: 500; }

    /* Product card */
    .p-name { font: 700 18px 'Bricolage Grotesque', sans-serif; letter-spacing: -.2px; }
    .p-id { color: var(--ink-faint); font-size: 12px; margin-top: 2px; }
    .specs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 14px 0; }
    .spec { background: var(--canvas); border-radius: var(--radius-sm); padding: 9px 12px; }
    .spec-k { color: var(--ink-faint); font-size: 12px; }
    .spec-v { font-weight: 600; font-size: 15px; font-variant-numeric: tabular-nums; margin-top: 1px; }

    .price {
      display: flex; align-items: baseline; justify-content: space-between; gap: 12px;
      border-radius: var(--radius-sm); padding: 12px 14px; margin-top: 4px;
    }
    .price-live { background: var(--teal-wash); border-left: 4px solid var(--teal); }
    .price-none { background: var(--amber-wash); border-left: 4px solid var(--amber); }
    .price-label { font-size: 13px; font-weight: 600; }
    .price-live .price-label { color: var(--teal-deep); }
    .price-none .price-label { color: var(--amber); }
    .price-value { font: 700 22px 'Bricolage Grotesque', sans-serif; font-variant-numeric: tabular-nums; color: var(--ink); }
    .price-status { color: var(--ink-soft); font-size: 12px; margin: 8px 2px 0; }

    .offer {
      display: flex; justify-content: space-between; align-items: center; gap: 12px;
      padding: 9px 2px; border-bottom: 1px solid var(--line); font-size: 13px;
    }
    .offer:last-child { border-bottom: 0; }
    .offer-store { font-weight: 600; color: var(--ink); }
    .offer-date { color: var(--ink-faint); font-size: 12px; margin-top: 1px; }
    .offer-price { font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .offer-note { color: var(--ink-soft); font-size: 12px; padding: 0 2px 8px; }

    .section-title { font-weight: 700; font-size: 14px; margin: 6px 0 10px; color: var(--ink-soft); }

    /* Side panel */
    .side-title { font: 700 15px 'Bricolage Grotesque', sans-serif; margin-bottom: 10px; }
    .kv { display: flex; justify-content: space-between; padding: 7px 0; border-bottom: 1px solid var(--line); font-size: 13px; }
    .kv:last-of-type { border-bottom: 0; }
    .kv span:first-child { color: var(--ink-faint); }
    .kv span:last-child { font-weight: 600; font-variant-numeric: tabular-nums; }
    .note { color: var(--ink-soft); font-size: 12.5px; line-height: 1.6; }
    .empty {
      text-align: center; padding: 30px 18px; background: var(--surface);
      border: 1px dashed var(--line); border-radius: var(--radius-lg); color: var(--ink-soft); font-size: 14px;
    }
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


def new_chat() -> None:
    session_id = st.session_state.get("session_id")
    if session_id:
        try:
            httpx.delete(f"{API_BASE_URL}/api/v1/sessions/{session_id}", timeout=3.0)
        except httpx.HTTPError:
            pass
    st.session_state.messages = []
    st.session_state.session_id = None
    st.session_state.latest_products = []
    st.session_state.latest_comparison = []
    st.session_state.active_view = "Chat"
    st.session_state.pending_prompt = None
    st.session_state.awaiting_reply = False


def absorb_tool_results(tool_results: list[dict]) -> None:
    for item in tool_results:
        if not isinstance(item, dict):
            continue
        records = item.get("results") or []
        if item.get("tool") == "search_products" and isinstance(records, list):
            st.session_state.latest_products = records
            # A new search changes the product set; do not leave an older
            # comparison visible as if it belonged to the new search.
            st.session_state.latest_comparison = []
        elif item.get("tool") == "compare_products" and isinstance(records, list):
            st.session_state.latest_comparison = records


def _assistant_error(text: str) -> None:
    st.session_state.messages.append({"role": "assistant", "content": text, "tool_results": []})


def ask_agent(message: str) -> None:
    payload: dict[str, Any] = {"message": message}
    if st.session_state.session_id:
        payload["session_id"] = st.session_state.session_id

    try:
        response = httpx.post(CHAT_ENDPOINT, json=payload, timeout=120.0)
        response.raise_for_status()
        data = response.json()
        reply = data.get("reply")
        session_id = data.get("session_id")
        if not isinstance(reply, str) or not session_id:
            raise ValueError("The API response is missing session_id or reply.")

        tool_results = data.get("tool_results") or []
        st.session_state.session_id = session_id
        absorb_tool_results(tool_results)
        st.session_state.messages.append(
            {"role": "assistant", "content": reply, "tool_results": tool_results}
        )
    except httpx.HTTPStatusError as exc:
        logger.error("API error %s: %s", exc.response.status_code, exc.response.text)
        _assistant_error(
            f"The service returned an error (code {exc.response.status_code}). Try again in a moment."
        )
    except httpx.HTTPError as exc:
        logger.error("Connection error: %s", exc)
        _assistant_error(
            f"Can't reach the SouqSmart service at {API_BASE_URL}. Check that the backend is running, then try again."
        )
    except (ValueError, TypeError) as exc:
        logger.error("Bad API response: %s", exc)
        _assistant_error("The service sent a response this app couldn't read. Try again.")


def money(value: Any, currency: str = "EGP") -> str:
    if isinstance(value, (int, float)):
        return f"{value:,.0f} {currency}"
    return str(value) if value not in (None, "") else "Not available"


def spec_text(value: Any, suffix: str = "") -> str:
    return f"{value:g}{suffix}" if isinstance(value, (int, float)) else "—"


# ---------- Reusable UI ----------
def render_product_card(product: dict) -> None:
    name = product.get("name") or product.get("title") or "Catalog product"
    product_id = product.get("canonical_product_id") or product.get("product_id") or "Not specified"
    network = product.get("network") or "Not specified"
    price = product.get("price")

    with st.container(border=True):
        st.markdown(
            f'<div class="p-name">{esc(name)}</div><div class="p-id">Catalog ID: {esc(product_id)}</div>'
            f'<div class="specs">'
            f'<div class="spec"><div class="spec-k">RAM</div><div class="spec-v">{esc(spec_text(product.get("ram_gb"), " GB"))}</div></div>'
            f'<div class="spec"><div class="spec-k">Storage</div><div class="spec-v">{esc(spec_text(product.get("storage_gb"), " GB"))}</div></div>'
            f'<div class="spec"><div class="spec-k">Network</div><div class="spec-v">{esc(network)}</div></div>'
            f"</div>",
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

        historical = product.get("historical_prices") or product.get("historical_offers") or []
        if historical:
            with st.expander(f"Historical price references from {len(historical)} stores"):
                for offer in historical:
                    if not isinstance(offer, dict):
                        continue
                    store = offer.get("store") or "Store not specified"
                    date = offer.get("source_updated_at") or "Date not specified"
                    amount = money(offer.get("price"), offer.get("currency") or "EGP")
                    note = offer.get("price_usage_note")
                    st.markdown(
                        f'<div class="offer"><div><div class="offer-store">{esc(store)}</div>'
                        f'<div class="offer-date">{esc(date)}</div></div>'
                        f'<div class="offer-price">{esc(amount)}</div></div>'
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
            st.markdown('<div class="section-title">Matched catalog products</div>', unsafe_allow_html=True)
            if records:
                for product in records:
                    if isinstance(product, dict):
                        render_product_card(product)
            else:
                st.info("The catalog search didn't return any products.")
        elif tool_name == "compare_products":
            st.markdown('<div class="section-title">Product comparison</div>', unsafe_allow_html=True)
            if records and all(isinstance(row, dict) for row in records):
                st.dataframe(records, hide_index=True, **_STRETCH)
            else:
                st.info("No comparison rows were returned.")


def render_summary() -> None:
    products = [p for p in st.session_state.latest_products if isinstance(p, dict)]
    with st.container(border=True):
        st.markdown('<div class="side-title">Your selection</div>', unsafe_allow_html=True)
        if not products:
            st.markdown(
                '<div class="note">No product selected yet. Your latest catalog match appears here.</div>',
                unsafe_allow_html=True,
            )
        else:
            product = products[-1]
            st.markdown(f"**{product.get('name') or product.get('title') or 'Selected product'}**")
            st.caption(product.get("canonical_product_id") or "Catalog product")
            st.markdown(
                f'<div class="kv"><span>RAM</span><span>{esc(spec_text(product.get("ram_gb"), " GB"))}</span></div>'
                f'<div class="kv"><span>Storage</span><span>{esc(spec_text(product.get("storage_gb"), " GB"))}</span></div>'
                f'<div class="kv"><span>Network</span><span>{esc(product.get("network") or "—")}</span></div>',
                unsafe_allow_html=True,
            )
            st.write("")
            if product.get("price") is None:
                st.warning("Current offer unavailable")
            else:
                st.success(money(product.get("price")))

    with st.container(border=True):
        st.markdown('<div class="side-title">Quick actions</div>', unsafe_allow_html=True)
        if st.button("Compare products", key="qa_compare", **_STRETCH):
            st.session_state.active_view = "Compare"
            st.rerun()
        if st.button("Find within a budget", key="qa_budget", **_STRETCH):
            st.session_state.pending_prompt = (
                "Find products within my budget. Ask me for my budget if it is not known."
            )
            st.session_state.active_view = "Chat"
            st.rerun()
        if st.button("Show alternatives", key="qa_alt", **_STRETCH):
            st.session_state.pending_prompt = "Show me alternatives to the product I just searched for."
            st.session_state.active_view = "Chat"
            st.rerun()

    with st.container(border=True):
        st.markdown('<div class="side-title">How prices are shown</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="note">Verified current offers and historical price snapshots are kept separate. '
            "Historical prices are references only, never live-price claims. If a price is stale or "
            "unverified, SouqSmart says so.</div>",
            unsafe_allow_html=True,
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
    for view_name in ("Chat", "Compare", "History"):
        if st.button(
            view_name,
            key=f"nav_{view_name}",
            type="primary" if st.session_state.active_view == view_name else "secondary",
            **_STRETCH,
        ):
            st.session_state.active_view = view_name
            st.rerun()

    st.markdown("---")
    dot, label = ("dot-on", "Backend connected") if is_online else ("dot-off", "Backend unavailable")
    st.markdown(f'<span class="status"><span class="dot {dot}"></span>{label}</span>', unsafe_allow_html=True)
    st.caption(f"API: {API_BASE_URL}")
    if st.button("Start new chat", key="sidebar_new_chat", **_STRETCH):
        new_chat()
        st.rerun()
    st.markdown("---")
    st.caption("Search smarter. Compare clearly. Buy confidently.")

head, action = st.columns([5, 1.2], vertical_alignment="center")
with head:
    st.markdown(
        '<div class="page-title">Find the right product</div>'
        '<div class="page-sub">Search the catalog, compare specifications, and check prices with clear freshness labels.</div>',
        unsafe_allow_html=True,
    )
with action:
    if st.button("New chat", key="header_new_chat", **_STRETCH):
        new_chat()
        st.rerun()

st.markdown("---")

workspace, insights = st.columns([3.15, 1.1], gap="large")

with workspace:
    view = st.session_state.active_view

    if view == "Chat":
        if not st.session_state.messages:
            st.markdown(
                '<div class="welcome"><h3>Tell us what you need</h3>'
                "<p>Add a budget, brand, RAM, storage, or network preference and SouqSmart will search the catalog.</p>"
                '<div class="try">Try: “Find Samsung Galaxy A17 4G and show me the available options and prices.”</div></div>',
                unsafe_allow_html=True,
            )

        # Quick actions queue a prompt; turn it into a normal user turn.
        pending = st.session_state.get("pending_prompt")
        if pending:
            st.session_state.pending_prompt = None
            st.session_state.messages.append({"role": "user", "content": pending})
            st.session_state.awaiting_reply = True

        for message in st.session_state.messages:
            with st.chat_message(message["role"], avatar="🛍️" if message["role"] == "assistant" else "👤"):
                st.markdown(message["content"])
                if message["role"] == "assistant":
                    render_tool_results(message.get("tool_results") or [])

        # The user's message is already on screen; show progress in the reply bubble.
        if st.session_state.awaiting_reply and st.session_state.messages:
            with st.chat_message("assistant", avatar="🛍️"):
                with st.spinner("Searching the catalog…"):
                    ask_agent(st.session_state.messages[-1]["content"])
            st.session_state.awaiting_reply = False
            st.rerun()

        # Keep the newest message in view after each turn.
        if st.session_state.messages:
            try:
                components.html(
                    "<script>const d=window.parent.document;"
                    "const s=d.querySelector('[data-testid=\"stMain\"]')||d.querySelector('section.main');"
                    "if(s){s.scrollTo({top:s.scrollHeight});}</script>",
                    height=0,
                )
            except Exception:
                pass

    elif view == "Compare":
        st.markdown("### Compare products")
        st.markdown(
            '<div class="page-sub">Side-by-side results returned by SouqSmart.</div>', unsafe_allow_html=True
        )
        st.write("")
        if st.session_state.latest_comparison:
            st.dataframe(st.session_state.latest_comparison, hide_index=True, **_STRETCH)
        elif st.session_state.latest_products:
            st.info("Products were found, but there's no comparison yet. Ask SouqSmart to compare them in Chat.")
            for product in st.session_state.latest_products:
                if isinstance(product, dict):
                    render_product_card(product)
        else:
            st.markdown(
                '<div class="empty"><b>Nothing to compare yet</b>Search for two or more products in Chat, '
                "then ask SouqSmart to compare them.</div>",
                unsafe_allow_html=True,
            )

    elif view == "History":
        st.markdown("### Conversation history")
        if not st.session_state.messages:
            st.markdown(
                '<div class="empty"><b>No messages yet</b>Your conversation will appear here.</div>',
                unsafe_allow_html=True,
            )
        else:
            for idx, message in enumerate(st.session_state.messages, start=1):
                role = "You" if message["role"] == "user" else "SouqSmart"
                preview = message["content"].replace("\n", " ")[:70]
                with st.expander(f"{role}: {preview}"):
                    st.markdown(message["content"])

with insights:
    render_summary()

# Chat input lives at the top level (outside columns) so Streamlit pins it to the
# bottom of the screen. Enter sends, Shift+Enter adds a new line.
if st.session_state.active_view == "Chat":
    prompt = st.chat_input("Ask about a product, budget, or comparison")
    if prompt and prompt.strip():
        st.session_state.messages.append({"role": "user", "content": prompt.strip()})
        st.session_state.awaiting_reply = True
        st.rerun()

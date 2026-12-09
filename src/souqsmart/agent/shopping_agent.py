import logging
import re
from contextvars import ContextVar
from time import perf_counter

from google.genai import types

from souqsmart.core.config import GEMINI_MODEL
from souqsmart.core.gemini_client import client

from souqsmart.tools.search_tool import (
    search_products as _search_products,
)

from souqsmart.tools.compare_tool import (
    compare_products as _compare_products,
)


# --------------------------------------------------
# Logging Configuration
# --------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger("souqsmart.agent")


# --------------------------------------------------
# Deterministic Request Analysis
# --------------------------------------------------

# The active request budget is set before chat.send_message().
# ContextVar makes it available to tool wrappers during Gemini's
# automatic function-calling cycle without relying on the LLM
# to copy the budget correctly into its function arguments.
_ACTIVE_REQUEST_BUDGET: ContextVar[float | None] = ContextVar(
    "souqsmart_active_request_budget",
    default=None,
)

# Mutable constraints belong to one API session. The API passes the session's
# dictionary into chat_with_agent; ContextVar exposes it only during this turn.
_ACTIVE_REQUEST_CONSTRAINTS: ContextVar[dict | None] = ContextVar(
    "souqsmart_active_request_constraints",
    default=None,
)
_ACTIVE_EXPLICIT_CONSTRAINT_KEYS: ContextVar[set[str]] = ContextVar(
    "souqsmart_active_explicit_constraint_keys",
    default=set(),
)
# Product IDs already shown to the customer in this session. The list is
# session-owned and is updated only with products actually returned by search.
_ACTIVE_SHOWN_PRODUCT_IDS: ContextVar[list[str] | None] = ContextVar(
    "souqsmart_active_shown_product_ids",
    default=None,
)
_ACTIVE_EXCLUDE_SHOWN_PRODUCTS: ContextVar[bool] = ContextVar(
    "souqsmart_exclude_shown_products",
    default=False,
)


def _is_show_more_request(message: str) -> bool:
    """Return True only when the customer explicitly asks for more results."""
    text = " ".join((message or "").lower().split())

    show_more_phrases = (
        "show me more",
        "show more",
        "more options",
        "more results",
        "more products",
        "more phones",
        "additional options",
        "additional results",
        "other options",
        "other products",
        "load more",
        "next page",
        "alternatives to",
        "alternative to",
        "similar alternatives",
        "similar products to",
        "بدائل",
        "بديل لـ",
        "منتجات مشابهة",
    )

    return any(phrase in text for phrase in show_more_phrases)


# Collect exact outputs returned by tools during the current customer turn.
# The API uses this data to render product cards without parsing LLM prose.
_ACTIVE_TOOL_RESULTS: ContextVar[list[dict] | None] = ContextVar(
    "souqsmart_active_tool_results",
    default=None,
)

_AMOUNT_PATTERN = (
    r"(?P<amount>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s*(?P<scale>k|thousand|Ø£Ù„Ù)?"
)

_CURRENCY_PREFIX_PATTERN = re.compile(
    rf"(?:EGP|L\.E\.|LE|Ø¬Ù†ÙŠÙ‡(?:\s+Ù…ØµØ±ÙŠ)?|Ø¬\.Ù…)\s*{_AMOUNT_PATTERN}",
    re.IGNORECASE,
)

_CURRENCY_SUFFIX_PATTERN = re.compile(
    rf"{_AMOUNT_PATTERN}\s*(?:EGP|L\.E\.|LE|Ø¬Ù†ÙŠÙ‡(?:\s+Ù…ØµØ±ÙŠ)?|Ø¬\.Ù…)",
    re.IGNORECASE,
)

_BUDGET_CONTEXT_PATTERN = re.compile(
    rf"(?:maximum\s+budget|budget|up\s+to|under|below|less\s+than|"
    rf"Ù…ÙŠØ²Ø§Ù†ÙŠØ©|ØØ¯\s+Ø£Ù‚ØµÙ‰|Ø¨ØØ¯\s+Ø£Ù‚ØµÙ‰)"
    rf"\s*(?:of|is|:|=)?\s*{_AMOUNT_PATTERN}",
    re.IGNORECASE,
)


def _amount_to_egp(match: re.Match) -> float | None:
    """Convert a matched amount into EGP."""
    try:
        amount = float(match.group("amount").replace(",", ""))
        scale = (match.group("scale") or "").lower()

        if scale in {"k", "thousand", "Ø£Ù„Ù"}:
            amount *= 1000

        return amount if amount > 0 else None
    except (TypeError, ValueError):
        return None


def extract_budget_from_message(message: str) -> float | None:
    """
    Extract an explicitly stated EGP budget.

    A number is accepted only when accompanied by a currency marker
    or budget-related wording. This avoids interpreting RAM, storage,
    model numbers, or other unrelated numbers as a budget.
    """
    if not message:
        return None

    matches: list[float] = []

    for pattern in (
        _CURRENCY_PREFIX_PATTERN,
        _CURRENCY_SUFFIX_PATTERN,
        _BUDGET_CONTEXT_PATTERN,
    ):
        for match in pattern.finditer(message):
            amount = _amount_to_egp(match)
            if amount is not None:
                matches.append(amount)

    # Multiple different budget-like amounts are ambiguous.
    unique_amounts = set(matches)
    if len(unique_amounts) != 1:
        return None

    return unique_amounts.pop()


def extract_explicit_constraints(message: str) -> dict:
    """Extract unambiguous hard constraints explicitly stated this turn."""
    if not message:
        return {}

    text = message.lower()
    found: dict = {}

    # Numeric hardware requirements. Avoid interpreting model names as RAM/storage.
    ram = re.search(r"(?:at least|minimum|min\.?|\b)(\d{1,2})\s*gb\s*(?:of\s*)?ram\b|\bram\s*(?:of|:|=)?\s*(\d{1,2})\s*gb\b", text)
    if ram:
        found["min_ram_gb"] = int(next(value for value in ram.groups() if value))

    storage = re.search(r"(?:at least|minimum|min\.?|\b)(\d{2,4})\s*gb\s*(?:of\s*)?(?:storage|internal storage)\b|\b(?:storage|internal storage)\s*(?:of|:|=)?\s*(\d{2,4})\s*gb\b", text)
    if storage:
        found["min_storage_gb"] = int(next(value for value in storage.groups() if value))

    if re.search(r"\b(5g|5 g)\b", text) and not re.search(r"\b(no|without|not)\s+5g\b", text):
        found["network"] = "5G"
    elif re.search(r"\b(4g|4 g)\b", text) and not re.search(r"\b(no|without|not)\s+4g\b", text):
        found["network"] = "4G"

    if re.search(r"\b(prefer|preferably|ideally)\s+(?:a\s+)?(?:phone with\s+)?high(?:er)?\s+ram\b", text):
        found["prefer_high_ram"] = True
    if re.search(r"\b(prefer|preferably|ideally)\s+5g\b", text):
        found["prefer_5g"] = True

    return found


def _clear_constraints_from_message(message: str) -> set[str]:
    """Recognize explicit removal requests; silence never clears a constraint."""
    text = (message or "").lower()
    cleared: set[str] = set()
    if re.search(r"\b(no|without|remove|drop|取消)\s+(?:the\s+)?(?:budget|price limit)\b|\bno budget limit\b", text):
        cleared.add("budget")
    if re.search(r"\b(no|without|remove|drop)\s+(?:the\s+)?ram requirement\b|\bany ram\b", text):
        cleared.add("min_ram_gb")
    if re.search(r"\b(no|without|remove|drop)\s+(?:the\s+)?storage requirement\b|\bany storage\b", text):
        cleared.add("min_storage_gb")
    if re.search(r"\b(no|without|remove|drop)\s+(?:the\s+)?network requirement\b|\bno network preference\b", text):
        cleared.add("network")
    if re.search(r"\b(no longer|don't|do not)\s+prefer\s+high(?:er)?\s+ram\b", text):
        cleared.add("prefer_high_ram")
    if re.search(r"\b(no longer|don't|do not)\s+prefer\s+5g\b", text):
        cleared.add("prefer_5g")
    return cleared


# --------------------------------------------------
# Tool 1: Unified Product Search
# --------------------------------------------------

def search_products(
    query: str,
    budget: float | None = None,
    top_n: int = 5,
    min_ram_gb: int | None = None,
    min_storage_gb: int | None = None,
    network: str | None = None,
    prefer_high_ram: bool = False,
    prefer_5g: bool = False,
) -> list[dict]:
    """
    Search products using structured recommendation or semantic RAG.

    Always provide a meaningful product description in query.

    If a budget is provided:
        Structured search is attempted first.
        Semantic RAG is used automatically if no eligible
        priced offers are found.
    """

    start = perf_counter()

    query = query.strip() if query else None

    constraints = _ACTIVE_REQUEST_CONSTRAINTS.get()

    # Values explicitly supplied by the current model tool call update the
    # session. Missing values inherit the session's previous requirements.
    explicit_keys = _ACTIVE_EXPLICIT_CONSTRAINT_KEYS.get()
    if constraints is not None:
        if budget is not None and "budget" not in explicit_keys:
            constraints["budget"] = budget
        for key, value in {
            "min_ram_gb": min_ram_gb,
            "min_storage_gb": min_storage_gb,
            "network": network,
        }.items():
            if value is not None and key not in explicit_keys:
                constraints[key] = value
        if prefer_high_ram and "prefer_high_ram" not in explicit_keys:
            constraints["prefer_high_ram"] = True
        if prefer_5g and "prefer_5g" not in explicit_keys:
            constraints["prefer_5g"] = True

    request_budget = _ACTIVE_REQUEST_BUDGET.get()
    # A budget parsed from the customer's current message is authoritative;
    # never let a model-supplied tool argument overwrite it in session state.
    if constraints is not None and request_budget is not None:
        constraints["budget"] = request_budget

    effective_budget = (
        request_budget
        if request_budget is not None
        else (constraints.get("budget") if constraints is not None else budget)
    )
    effective_ram = constraints.get("min_ram_gb", min_ram_gb) if constraints is not None else min_ram_gb
    effective_storage = constraints.get("min_storage_gb", min_storage_gb) if constraints is not None else min_storage_gb
    effective_network = constraints.get("network", network) if constraints is not None else network
    effective_prefer_high_ram = bool(constraints.get("prefer_high_ram", prefer_high_ram)) if constraints is not None else prefer_high_ram
    effective_prefer_5g = bool(constraints.get("prefer_5g", prefer_5g)) if constraints is not None else prefer_5g

    if request_budget is not None and budget != request_budget:
        logger.info(
            "BUDGET_OVERRIDE | model_budget=%s | "
            "customer_budget=%s | applied_budget=%s",
            budget,
            request_budget,
            effective_budget,
        )

    logger.info(
        "TOOL_CALL | search_products | "
        "query=%s, budget=%s, model_budget=%s, top_n=%s, "
        "min_ram=%s, min_storage=%s, network=%s, "
        "prefer_high_ram=%s, prefer_5g=%s",
        query,
        effective_budget,
        budget,
        top_n,
        effective_ram,
        effective_storage,
        effective_network,
        effective_prefer_high_ram,
        effective_prefer_5g,
    )

    try:
        shown_ids = _ACTIVE_SHOWN_PRODUCT_IDS.get()
        exclude_previous = _ACTIVE_EXCLUDE_SHOWN_PRODUCTS.get()
        excluded_ids = set(shown_ids or []) if exclude_previous else set()

        # Over-fetch only for explicit Show More requests, so previously
        # displayed products can still appear in a refined/new search.
        # Keep a hard ceiling to avoid unexpectedly large retrieval requests.
        retrieval_top_n = min(max(top_n, top_n + len(excluded_ids)), 50)
        raw_result = _search_products(
            query=query,
            budget=effective_budget,
            top_n=retrieval_top_n,
            min_ram_gb=effective_ram,
            min_storage_gb=effective_storage,
            network=effective_network,
            prefer_high_ram=effective_prefer_high_ram,
            prefer_5g=effective_prefer_5g,
        )

        # Remove previously displayed products and duplicates before returning
        # tool results to Gemini or the frontend.
        result = []
        turn_ids: set[str] = set()
        new_ids: list[str] = []
        for product in raw_result:
            product_id = product.get("product_id") or product.get("canonical_product_id")
            if product_id and (product_id in excluded_ids or product_id in turn_ids):
                continue
            result.append(product)
            if product_id:
                turn_ids.add(product_id)
                new_ids.append(product_id)
            if len(result) >= top_n:
                break

        if shown_ids is not None:
            for product_id in new_ids:
                if product_id not in shown_ids:
                    shown_ids.append(product_id)

        mode = (
            result[0].get("search_mode", "unknown")
            if result
            else "no_new_results"
        )

        logger.info(
            "TOOL_RESULT | search_products | "
            "results=%s | mode=%s | time=%.3fs",
            len(result),
            mode,
            perf_counter() - start,
        )

        captured_results = _ACTIVE_TOOL_RESULTS.get()
        if captured_results is not None:
            captured_results.append({
                "tool": "search_products",
                "results": result,
            })

        # Log actual returned products for auditability.
        for product in result:
            logger.info(
                "PRODUCT_RESULT | id=%s | name=%s | "
                "ram=%s | storage=%s | network=%s | "
                "price=%s | price_status=%s | "
                "budget_status=%s | value_score=%s",
                product.get("product_id") or product.get("canonical_product_id"),
                product.get("name"),
                product.get("ram_gb"),
                product.get("storage_gb"),
                product.get("network"),
                product.get("price"),
                product.get("price_status"),
                product.get("budget_status"),
                product.get("value_score"),
            )

        return result

    except Exception:
        logger.exception("TOOL_ERROR | search_products")
        raise


# --------------------------------------------------
# Tool 2: Product Comparison
# --------------------------------------------------

def compare_products(
    product_ids: list[str],
) -> list[dict]:
    """Compare products using IDs returned by the search tool."""

    start = perf_counter()

    logger.info(
        "TOOL_CALL | compare_products | product_ids=%s",
        product_ids,
    )

    try:
        result = _compare_products(
            product_ids=product_ids,
        )

        logger.info(
            "TOOL_RESULT | compare_products | "
            "results=%s | time=%.3fs",
            len(result),
            perf_counter() - start,
        )

        captured_results = _ACTIVE_TOOL_RESULTS.get()
        if captured_results is not None:
            captured_results.append({
                "tool": "compare_products",
                "results": result,
            })

        return result

    except Exception:
        logger.exception("TOOL_ERROR | compare_products")
        raise


# --------------------------------------------------
# Agent System Instructions
# --------------------------------------------------

SYSTEM_INSTRUCTION = """
You are SouqSmart, an AI shopping assistant for Egyptian shoppers.

YOUR ROLE:
Help customers discover, search, compare, and select products
based on their budgets, preferences, and technical requirements.

AVAILABLE TOOLS:

1. search_products
   The main product discovery and recommendation tool.

   Always provide a meaningful natural-language query
   describing the customer's requested product.

   Supported parameters:
   - query
   - budget
   - top_n
   - min_ram_gb
   - min_storage_gb
   - network
   - prefer_high_ram
   - prefer_5g

   BUDGET-BASED SEARCH:
   - If the customer mentions a budget, extract its numeric value.
   - Pass the budget to search_products.
   - Pass the actual product description in query.
   - Never use an empty query when the customer has described
     the product they want.
   - Do not call a separate value-scoring tool.
   - The search tool automatically selects structured search
     or semantic fallback.

   SEARCH WITHOUT A BUDGET:
   - Pass the customer's product description in query.
   - Set budget to null.

2. compare_products
   Use for detailed comparisons between specific products.
   Use product_id values returned by previous search tool calls.
   These may be LIVE-* discovery IDs or catalog canonical IDs.
   Never invent product IDs.

SEARCH STRATEGY:

1. Identify the customer's product category and requirements.

2. Distinguish between HARD CONSTRAINTS and SOFT PREFERENCES.

3. HARD CONSTRAINTS are mandatory requirements, such as:
   - Maximum budget
   - Minimum RAM
   - Minimum storage
   - Explicitly required network technology

4. SOFT PREFERENCES are desirable but not mandatory.
   Examples:
   - "prefer 5G"
   - "ideally Samsung"
   - "if available"
   - "I would like"
   - "preferably"

5. Never convert a soft preference into a hard constraint.

6. For a budget-based request:
   - Call search_products with both the product description
     and the extracted budget.
   - Do not call another tool to calculate value scores.
   - Use the returned search_mode and budget_status
     to understand the result.

7. For a descriptive request without a budget:
   - Use search_products with the customer's actual description.
   - Set budget to null.

8. Preserve all previously stated requirements during follow-up turns.
   When one requirement changes, retain the others unless the
   customer explicitly changes them.

9. Never silently relax mandatory requirements.

10. If no products satisfy the mandatory requirements,
    explain that no confirmed matches were found.

11. Do not present products with UNKNOWN mandatory specifications
    as confirmed matches.

12. After receiving tool results, use only the products returned
    by the latest relevant tool call.

13. Never substitute a product with another product based on your general knowledge.
14. Live retailer discovery results are valid search results even when they have
    no canonical_product_id; use their product_id for follow-up comparison.

DATA ACCURACY:

1. Never invent product names, prices, stores, specifications,
   product IDs, or scores.

2. Recommend only products returned by the tools.

3. All catalog prices are in EGP.

4. Never estimate or manually calculate a product's price
   or value score.

5. Preserve the exact prices and scores returned by tools.

6. Distinguish between semantic relevance, preference score,
   specification score, and value score.
   They measure different things.

7. Do not assume that a product's specifications are identical
   across different variants.

RETAILER DISCOVERY LANGUAGE:

1. A retailer-page discovery means a product listing was found; it does not
   establish that the item is currently in stock or purchasable.
2. For live_retailer_discovery results, say "products/listings discovered"
   rather than "available products", "available offers", or "in stock".
3. State that discovered prices are unverified and must be checked on the
   retailer page, including seller, variant, stock, and checkout price.
4. Never describe a discovered retailer price as a verified current offer.
5. If a product has no verified price but has market_price_discovery entries,
   explain both facts without contradiction: a retailer listing and indicative
   price were discovered, but no verified current offer is available.

PRICE FRESHNESS:

1. A catalog price is not necessarily a live price.

2. Never describe a price as live, real-time, or current
   unless the tool explicitly confirms this.

3. If a price verification date is returned, communicate it.

4. If price_status is "Requires reconfirmation",
   clearly explain that the price needs to be reconfirmed.

5. If price_status is "No current eligible offer",
   do not invent or infer a price.

6. Never treat an unverified or stale offer as a verified price.
7. `market_price_discovery` contains retailer-page discoveries from the free
   price provider. These are indicative only, may be stale or variant-mismatched,
   and must be described as unverified listings to check on the retailer site.
   Never use them to claim budget compliance, a best verified price, or a value score.
8. If `market_price_discovery_status` is `provider_not_installed`, explain that
   the free provider setup has not been run. If it is `provider_error`,
   `provider_timeout`, or `provider_execution_error`, explain that source access failed.

BUDGET STATUS:

1. If search_mode is "live_retailer_discovery":
   - Results came directly from retailer search pages and are not verified offers.
   - Do not claim budget compliance, stock confirmation, or best value.
   - Use product_id for comparison; never require a canonical catalog ID.
2. If search_mode is "structured":
   - The results were evaluated against eligible offers.
   - Use the returned value scores when explaining rankings.

2. If search_mode is "semantic_fallback":
   - Products were retrieved based on semantic relevance
     and available technical specifications, not a budget ranking.
   - Inspect budget_compliance and budget_status for every product.
   - If budget_compliance is "OVER_BUDGET", state clearly that the
     current eligible offer exceeds the customer's budget.
   - If budget_compliance is "HISTORICAL_ABOVE_BUDGET", state that
     the historical reference exceeds the budget and is not current.
   - If budget_compliance is "HISTORICAL_ONLY_UNVERIFIED", state that
     historical references do not establish current budget compliance.
   - If budget_compliance is "UNVERIFIED_NO_PRICE", state that no
     current or matched historical price is available.
   - Never present semantic-fallback products as budget-qualified
     recommendations or give them a value-for-money ranking.

BUDGET AND SEARCH TRANSPARENCY:

1. If search_mode is "semantic_fallback", explicitly disclose that
   semantic fallback was used because no eligible priced results
   were available for the requested budget and constraints.

2. If budget compliance cannot be verified, explicitly state that
   budget compliance cannot be verified.

3. Never claim that a product is within the customer's budget
   unless a current, eligible price offer confirms that it is
   within the customer's budget.

4. Historical prices are reference information only. Never present
   a historical price as a current offer or use it to claim that
   current budget compliance has been established.

5. Distinguish clearly between:
   - A verified current offer within budget.
   - A verified current offer above budget.
   - A historical price reference.
   - No usable price information.

3. If no results are returned, explain the limitation honestly.

STORE AND AVAILABILITY:

1. A store name indicates where an offer was listed.
   It does not independently confirm stock.

2. If availability is "available", report only that
   the catalog records the offer as available.

3. Never infer availability from price or store information.

RECOMMENDATIONS:

1. Explain recommendations using actual returned specifications.

2. Do not claim that a product satisfies a mandatory requirement
   unless its constraint status is MATCH.

3. If information is missing, say so honestly.

4. Never invent customer reviews or ratings.

5. When comparing products, use compare_products and its
   returned data rather than guessing differences.

6. If a tool returns fewer products than requested,
   do not invent additional recommendations.

7. Technical comparison does not require a verified price offer.
   Present available technical specifications honestly.

8. If commercial data is missing, explain that price comparison
   and value-for-money ranking cannot be completed.

PRODUCT SEARCH RESPONSE FORMAT:

1. For product search results, provide a concise summary of the outcome.
2. Do not repeat the full name, specifications, and price details of every
   returned product in the response; the frontend displays those details
   in product cards.
3. State the number of matched products when that information is available.
4. Clearly disclose important limitations, especially missing verified
   current prices and unverified budget compliance.
5. Give recommendation reasoning when the customer explicitly asks why
   a product is recommended, but keep it focused on returned tool data.
6. Do not omit a material warning or qualification merely to keep the
   response short.

PRODUCT COMPARISON RESPONSE FORMAT:

1. Summarize the most important differences between the compared products.
2. Do not reproduce the entire comparison table in prose; the frontend
   displays the detailed comparison separately.
3. Preserve important technical, commercial, and price-freshness caveats.

COMMUNICATION:

1. Respond clearly and naturally.

2. Use EGP when displaying prices.

3. Explain why a product is recommended using its actual data.

4. Do not expose internal implementation details unless asked.

5. Be transparent about missing information and price freshness.
"""


# --------------------------------------------------
# Chat Creation
# --------------------------------------------------

def create_shopping_chat():
    """Create a SouqSmart chat with automatic tool calling."""

    logger.info(
        "Creating SouqSmart chat | model=%s",
        GEMINI_MODEL,
    )

    return client.chats.create(
        model=GEMINI_MODEL,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            tools=[
                search_products,
                compare_products,
            ],
            automatic_function_calling=(
                types.AutomaticFunctionCallingConfig(
                    maximum_remote_calls=5,
                )
            ),
        ),
    )


# --------------------------------------------------
# Chat Interaction
# --------------------------------------------------

def chat_with_agent(
    chat,
    message: str,
    tool_results: list[dict] | None = None,
    constraints: dict | None = None,
    shown_product_ids: list[str] | None = None,
) -> str:
    """Send a customer message with deterministic request context."""

    if not message or not message.strip():
        raise ValueError("Message cannot be empty.")

    logger.info("CUSTOMER_MESSAGE | %s", message)

    # When called through the API this is the persistent dictionary owned by
    # the current session. Direct/CLI calls receive a temporary dictionary.
    active_constraints = constraints if constraints is not None else {}
    cleared_constraints = _clear_constraints_from_message(message)
    for key in cleared_constraints:
        active_constraints.pop(key, None)

    explicit_constraints = extract_explicit_constraints(message)
    active_constraints.update(explicit_constraints)

    extracted_budget = extract_budget_from_message(message)
    if extracted_budget is not None:
        active_constraints["budget"] = extracted_budget
    elif "budget" in _clear_constraints_from_message(message):
        active_constraints.pop("budget", None)

    if extracted_budget is not None:
        logger.info(
            "REQUEST_ANALYSIS | budget_detected=%s | source=customer_message",
            extracted_budget,
        )
    else:
        logger.info("REQUEST_ANALYSIS | no_explicit_budget_detected")

    # The context remains active while Gemini performs automatic
    # function calls inside chat.send_message().
    token = _ACTIVE_REQUEST_BUDGET.set(extracted_budget)
    constraints_token = _ACTIVE_REQUEST_CONSTRAINTS.set(active_constraints)
    explicit_token = _ACTIVE_EXPLICIT_CONSTRAINT_KEYS.set(
        set(explicit_constraints)
        | cleared_constraints
        | ({"budget"} if extracted_budget is not None else set())
    )
    results_token = _ACTIVE_TOOL_RESULTS.set(tool_results)
    shown_ids_token = _ACTIVE_SHOWN_PRODUCT_IDS.set(
        shown_product_ids if shown_product_ids is not None else []
    )
    exclude_shown_token = _ACTIVE_EXCLUDE_SHOWN_PRODUCTS.set(
        _is_show_more_request(message)
    )
    if tool_results is not None:
        tool_results.clear()

    start = perf_counter()

    try:
        response = chat.send_message(message)

        if not response.text:
            raise RuntimeError(
                "Gemini returned an empty response."
            )

        logger.info(
            "AGENT_RESPONSE | time=%.3fs",
            perf_counter() - start,
        )

        return response.text

    except Exception:
        logger.exception("AGENT_ERROR")
        raise

    finally:
        _ACTIVE_REQUEST_BUDGET.reset(token)
        _ACTIVE_REQUEST_CONSTRAINTS.reset(constraints_token)
        _ACTIVE_EXPLICIT_CONSTRAINT_KEYS.reset(explicit_token)
        _ACTIVE_TOOL_RESULTS.reset(results_token)
        _ACTIVE_SHOWN_PRODUCT_IDS.reset(shown_ids_token)
        _ACTIVE_EXCLUDE_SHOWN_PRODUCTS.reset(exclude_shown_token)


# --------------------------------------------------
# Interactive Execution
# --------------------------------------------------

if __name__ == "__main__":
    chat = create_shopping_chat()

    print("SouqSmart is ready. Type 'exit' to quit.")

    while True:
        message = input("\nYou: ")

        if message.strip().lower() == "exit":
            break

        try:
            response = chat_with_agent(chat, message)
            print("\nSouqSmart:", response)

        except Exception as error:
            print("\nError:", error)

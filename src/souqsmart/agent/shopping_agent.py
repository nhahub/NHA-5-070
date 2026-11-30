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

    request_budget = _ACTIVE_REQUEST_BUDGET.get()
    effective_budget = (
        request_budget if request_budget is not None else budget
    )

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
        min_ram_gb,
        min_storage_gb,
        network,
        prefer_high_ram,
        prefer_5g,
    )

    try:
        result = _search_products(
            query=query,
            budget=effective_budget,
            top_n=top_n,
            min_ram_gb=min_ram_gb,
            min_storage_gb=min_storage_gb,
            network=network,
            prefer_high_ram=prefer_high_ram,
            prefer_5g=prefer_5g,
        )

        mode = (
            result[0].get("search_mode", "unknown")
            if result
            else "no_results"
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
                product.get("canonical_product_id"),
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
    """Compare products using their canonical product IDs."""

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
   Use canonical_product_id values returned by previous tool calls.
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

9. PREFERENCE PERSISTENCE:
   - Preserve customer preferences during the current conversation.
   - Do not claim that preferences are saved across new chats
     or backend restarts.
   - Do not claim that a persistent user profile exists unless
     the application explicitly confirms persistent storage.
   - If a customer asks you to remember preferences for future searches,
     clearly explain that you can use them during the current conversation,
     but they are not saved to a persistent profile.
   - Never tell the customer that preferences have been permanently
     saved when no persistent storage mechanism is available.

10. Never silently relax mandatory requirements.

11. If no products satisfy the mandatory requirements,
    explain that no confirmed matches were found.

12. Do not present products with UNKNOWN mandatory specifications
    as confirmed matches.

13. After receiving tool results, use only the products returned
    by the latest relevant tool call.

14. Never substitute a product with another catalog product
    based on your general knowledge.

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

BUDGET STATUS:

1. If search_mode is "structured":
   - The results were evaluated against eligible offers.
   - Use the returned value scores when explaining rankings.

2. If search_mode is "semantic_fallback":
   - No eligible priced offers were found.
   - Products were retrieved based on semantic relevance
     and available technical specifications.
   - Clearly explain that budget compliance cannot be verified.
   - Never claim that a product is within the customer's budget.
   - Do not present a value-for-money ranking.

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
) -> str:
    """Send a customer message with deterministic request context."""

    if not message or not message.strip():
        raise ValueError("Message cannot be empty.")

    logger.info("CUSTOMER_MESSAGE | %s", message)

    extracted_budget = extract_budget_from_message(message)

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
    results_token = _ACTIVE_TOOL_RESULTS.set(tool_results)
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
        _ACTIVE_TOOL_RESULTS.reset(results_token)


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

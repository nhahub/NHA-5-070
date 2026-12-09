
"""Multi-agent orchestration for SouqSmart.

Search and comparison are independent Gemini agents with isolated tool access.
The supervisor routes each user turn and synthesizes the child-agent result.
"""
from __future__ import annotations

import json
import re
from typing import Any

from google.genai import types

from souqsmart.core.config import GEMINI_MODEL
from souqsmart.core.gemini_client import client
from souqsmart.agent.shopping_agent import (
    chat_with_agent,
    search_products,
    compare_products,
)

SEARCH_INSTRUCTION = """You are SouqSmart Search Agent for Egyptian shoppers.
Your only tool is search_products. Use it for product discovery and recommendations.
Preserve explicit constraints and session context. Never invent products, prices,
specifications, stock, reviews, or product IDs. Treat verified/current price status
exactly as returned by the tool. Do not claim budget compliance without an eligible
price. Explain when no confirmed matches or price verification are available.
Keep the response concise; the application displays product cards separately."""

COMPARISON_INSTRUCTION = """You are SouqSmart Comparison Agent.
Your only tool is compare_products. Compare only product IDs supplied
by the Supervisor from actual search results (live retailer or catalog). Never invent IDs or product
attributes. Use returned technical and commercial fields only. Missing prices must
remain unavailable; do not infer value-for-money when commercial data is missing.
Summarize meaningful differences and limitations concisely."""

SUPERVISOR_INSTRUCTION = """You are the SouqSmart Supervisor Agent. You receive the customer's
request, the delegated specialist-agent response, and the exact tool output.
Produce the final customer-facing response. Do not add facts or prices not present
in tool output. Preserve all price verification and budget caveats. Do not repeat
full product-card data. If the specialist found no result, explain that honestly.
You coordinate specialists; you do not perform product search or comparison yourself."""


def create_agent_chats() -> dict[str, Any]:
    """Create three isolated agent chats; each specialist has exactly one tool."""
    return {
        "search": client.chats.create(
            model=GEMINI_MODEL,
            config=types.GenerateContentConfig(
                system_instruction=SEARCH_INSTRUCTION,
                tools=[search_products],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    maximum_remote_calls=3
                ),
            ),
        ),
        "comparison": client.chats.create(
            model=GEMINI_MODEL,
            config=types.GenerateContentConfig(
                system_instruction=COMPARISON_INSTRUCTION,
                tools=[compare_products],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    maximum_remote_calls=2
                ),
            ),
        ),
        "supervisor": client.chats.create(
            model=GEMINI_MODEL,
            config=types.GenerateContentConfig(
                system_instruction=SUPERVISOR_INSTRUCTION
            ),
        ),
    }


def is_alternative_request(message: str) -> bool:
    """Detect requests that must discover new products before comparison."""
    text = " ".join((message or "").lower().split())
    phrases = (
        "alternatives to",
        "alternative to",
        "similar alternatives",
        "similar products to",
        "other phones like",
        "phones like",
        "بدائل",
        "بديل لـ",
        "منتجات مشابهة",
        "حاجات شبه",
    )
    return any(phrase in text for phrase in phrases)


def classify_intent(message: str) -> str:
    """Route explicit comparison requests to comparison; default to search."""
    text = (message or "").lower()
    comparison_patterns = (
        r"\bcompare\b",
        r"\bcomparison\b",
        r"\bwhich one\b",
        r"\bdifference between\b",
        r"\bcompare them\b",
        r"\bقارن\b",
        r"\bمقارنة\b",
        r"\bالفرق بين\b",
        r"\bأنهي أفضل\b",
        r"\bايه الفرق\b",
    )
    return (
        "comparison"
        if any(re.search(pattern, text) for pattern in comparison_patterns)
        else "search"
    )


def run_multi_agent_turn(
    agents: dict[str, Any],
    message: str,
    *,
    tool_results: list[dict],
    constraints: dict,
    shown_product_ids: list[str],
) -> tuple[str, str]:
    """Delegate to specialist agent(s), then let Supervisor synthesize.

    A comparison request with no previously discovered products becomes a
    two-step workflow: Search Agent discovers candidates, then Comparison
    Agent compares only the canonical IDs returned by that search.

    Alternative requests always discover new products and exclude products
    already shown in the current session.
    """
    agent_type = classify_intent(message)
    specialist_responses: list[str] = []
    delegated_results: list[dict] = []

    ids_for_comparison = list(shown_product_ids)
    alternative_request = is_alternative_request(message)

    # Step 1: Search first when comparison has no products,
    # or when the customer explicitly requests alternatives.
    if agent_type == "comparison" and (
        not ids_for_comparison or alternative_request
    ):
        search_results: list[dict] = []
        previously_shown = set(shown_product_ids)

        if alternative_request:
            search_instruction = (
                "Find NEW retailer-discovered or catalog products that are "
                "technically similar alternatives to the product named in "
                "the customer request. Do not return the original product "
                "or any products already shown in this session. Search only; "
                "do not compare. Return at least two alternatives when the "
                "catalog has them. Customer request: "
                + message
            )
        else:
            search_instruction = (
                "Find the products needed for this customer comparison request. "
                "Search only; do not perform a comparison. Customer request: "
                + message
            )

        search_response = chat_with_agent(
            agents["search"],
            search_instruction,
            tool_results=search_results,
            constraints=constraints,
            shown_product_ids=shown_product_ids,
        )

        specialist_responses.append("Search Agent: " + search_response)
        delegated_results.extend(search_results)

        # Extract IDs from actual search tool results.
        # For alternative requests, exclude products already shown.
        ids_for_comparison = []

        for item in search_results:
            if item.get("tool") != "search_products":
                continue

            for product in item.get("results", []):
                product_id = (
                    product.get("product_id")
                    or product.get("canonical_product_id")
                )

                if not product_id or product_id in ids_for_comparison:
                    continue

                if alternative_request and product_id in previously_shown:
                    continue

                ids_for_comparison.append(product_id)

        # Never call compare_products with fewer than two products.
        if len(ids_for_comparison) < 2:
            tool_results.extend(delegated_results)
            return search_response, "search"

    # Step 2: Prepare the specialist request.
    if agent_type == "comparison":
        ids = ", ".join(ids_for_comparison[-10:])

        delegated_message = (
            f"Customer request: {message}\n"
            f"Product IDs returned by search or session: {ids}. "
            "Compare only these IDs that match the customer's request."
        )
    else:
        delegated_message = message

    # Step 3: Run the selected specialist.
    specialist_results: list[dict] = []

    specialist_response = chat_with_agent(
        agents[agent_type],
        delegated_message,
        tool_results=specialist_results,
        constraints=constraints,
        shown_product_ids=shown_product_ids,
    )

    specialist_responses.append(specialist_response)
    delegated_results.extend(specialist_results)
    tool_results.extend(delegated_results)

    # Step 4: Supervisor synthesizes the final response.
    # Keep the join outside the f-string expression for Python 3.11.
    specialist_text = "\n".join(specialist_responses)

    supervisor_input = (
        f"Customer request:\n{message}\n\n"
        f"Delegated specialist: {agent_type}\n"
        f"Specialist response(s):\n{specialist_text}\n\n"
        f"Exact tool results (JSON):\n"
        f"{json.dumps(delegated_results, ensure_ascii=False, default=str)}"
    )

    try:
        final_response = agents["supervisor"].send_message(supervisor_input)

        if getattr(final_response, "text", None):
            return final_response.text, agent_type

    except Exception:
        # A Supervisor synthesis failure must not discard valid specialist work.
        pass

    return "\n\n".join(specialist_responses), agent_type

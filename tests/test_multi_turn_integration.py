"""Multi-turn integration tests for SouqSmart's chat/session/tool flow.

These tests use a scripted Gemini-chat double. They validate our session,
context, and tool-wiring behavior without making live Gemini API calls.
They do not measure the real model's ability to remember requirements.
"""

from types import SimpleNamespace

import pytest

import souqsmart.agent.shopping_agent as shopping_agent
from souqsmart.api.session_manager import SessionManager
import souqsmart.api.session_manager as session_manager_module


PRODUCTS = [
    {
        "canonical_product_id": "PHN-001",
        "name": "Samsung Galaxy A",
        "price": 12000,
        "search_mode": "structured",
        "budget_status": "within_budget",
        "price_status": "Verified",
        "ram_gb": 8,
    },
    {
        "canonical_product_id": "PHN-002",
        "name": "Samsung Galaxy B",
        "price": 14000,
        "search_mode": "structured",
        "budget_status": "within_budget",
        "price_status": "Verified",
        "ram_gb": 8,
    },
]


class ScriptedGeminiChat:
    """Deterministic stand-in for Gemini's stateful chat object."""

    def __init__(self):
        self.turns = []

    def send_message(self, message):
        self.turns.append(message)
        normalized = message.lower()

        if "compare" in normalized:
            result = shopping_agent.compare_products(
                ["PHN-001", "PHN-002"]
            )
            assert len(result) == 2
            return SimpleNamespace(text="Comparison completed from tool data.")

        # The scripted model simulates retaining the original constraints
        # from conversation history on the follow-up search.
        if "same requirements" in normalized:
            result = shopping_agent.search_products(
                query="Samsung smartphone",
                budget=15000,
                min_ram_gb=8,
            )
        else:
            # Deliberately pass a wrong budget. The deterministic request
            # budget extracted from the user's message must override it.
            result = shopping_agent.search_products(
                query="smartphone",
                budget=99999,
                min_ram_gb=8,
            )

        assert result
        return SimpleNamespace(text="Search completed from tool data.")


def test_multi_turn_budget_preferences_and_search_to_compare_flow(monkeypatch):
    search_calls = []
    compare_calls = []

    def fake_search(**kwargs):
        search_calls.append(kwargs)
        return [dict(product) for product in PRODUCTS]

    def fake_compare(product_ids):
        compare_calls.append(product_ids)
        return [
            {
                "canonical_product_id": product_id,
                "name": f"Product {product_id}",
                "price": 12000 if product_id == "PHN-001" else 14000,
            }
            for product_id in product_ids
        ]

    monkeypatch.setattr(shopping_agent, "_search_products", fake_search)
    monkeypatch.setattr(shopping_agent, "_compare_products", fake_compare)

    chat = ScriptedGeminiChat()
    monkeypatch.setattr(
        session_manager_module,
        "create_shopping_chat",
        lambda: chat,
    )
    manager = SessionManager()
    session_id = manager.create_session()
    session = manager.get_session(session_id)

    # The existing session ID must resolve to the same stateful chat object.
    returned_id, returned_session = manager.get_or_create_session(session_id)
    assert returned_id == session_id
    assert returned_session["chat"] is session["chat"]

    first_turn_tools = []
    first_reply = shopping_agent.chat_with_agent(
        session["chat"],
        "Find a smartphone with a maximum budget of 15,000 EGP "
        "and at least 8GB RAM.",
        tool_results=first_turn_tools,
    )

    second_turn_tools = []
    second_reply = shopping_agent.chat_with_agent(
        session["chat"],
        "Show Samsung options with the same requirements.",
        tool_results=second_turn_tools,
    )

    third_turn_tools = []
    third_reply = shopping_agent.chat_with_agent(
        session["chat"],
        "Compare those two products.",
        tool_results=third_turn_tools,
    )

    assert first_reply and second_reply and third_reply
    assert len(chat.turns) == 3

    # Initial explicit budget overrides an incorrect model-supplied budget.
    assert search_calls[0]["budget"] == 15000.0
    assert search_calls[0]["min_ram_gb"] == 8

    # Follow-up search retains budget and RAM constraint when supplied by
    # the conversation-aware model/tool call.
    assert search_calls[1]["budget"] == 15000
    assert search_calls[1]["min_ram_gb"] == 8

    # The third turn uses canonical IDs from the preceding search flow.
    assert compare_calls == [["PHN-001", "PHN-002"]]
    assert first_turn_tools[0]["tool"] == "search_products"
    assert second_turn_tools[0]["tool"] == "search_products"
    assert third_turn_tools[0]["tool"] == "compare_products"


def test_session_manager_keeps_sessions_isolated(monkeypatch):
    created_chats = []

    def make_chat():
        chat = ScriptedGeminiChat()
        created_chats.append(chat)
        return chat

    monkeypatch.setattr(
        session_manager_module,
        "create_shopping_chat",
        make_chat,
    )

    manager = SessionManager()
    first_id = manager.create_session()
    second_id = manager.create_session()

    first = manager.get_session(first_id)
    second = manager.get_session(second_id)

    assert first_id != second_id
    assert first["chat"] is not second["chat"]
    assert len(created_chats) == 2


def test_search_mode_metadata_is_preserved_for_truthful_reporting(monkeypatch):
    expected = [
        {
            "canonical_product_id": "PHN-SEM-01",
            "name": "Semantically relevant phone",
            "price": None,
            "search_mode": "semantic_fallback",
            "budget_status": "cannot_verify",
            "price_status": "No current eligible offer",
        }
    ]

    monkeypatch.setattr(
        shopping_agent,
        "_search_products",
        lambda **kwargs: [dict(expected[0])],
    )

    class SemanticFallbackChat:
        def send_message(self, message):
            results = shopping_agent.search_products(
                query="smartphone",
                budget=None,
            )
            assert results == expected
            return SimpleNamespace(
                text="Semantic fallback was used; budget compliance cannot be verified."
            )

    tool_results = []
    reply = shopping_agent.chat_with_agent(
        SemanticFallbackChat(),
        "Find a smartphone.",
        tool_results=tool_results,
    )

    assert "budget compliance cannot be verified" in reply
    assert tool_results[0]["tool"] == "search_products"
    assert tool_results[0]["results"] == expected

    # The system instruction explicitly requires truthful semantic-fallback
    # and budget-compliance wording based on returned tool metadata.
    instruction = shopping_agent.SYSTEM_INSTRUCTION
    assert 'search_mode is "semantic_fallback"' in instruction
    assert "budget compliance cannot be verified" in instruction
    assert "Never claim that a product is within the customer's budget" in instruction

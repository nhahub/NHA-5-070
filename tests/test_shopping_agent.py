
from types import SimpleNamespace

import souqsmart.agent.shopping_agent as shopping_agent


def test_shopping_agent_uses_search_tool(monkeypatch):
    captured = {}
    search_calls = []

    # Mock the internal product search function.
    def fake_search_products(**kwargs):
        search_calls.append(kwargs)

        return [
            {
                "name": "Samsung Galaxy A17",
                "price_egp": 12000,
            }
        ]

    monkeypatch.setattr(
        shopping_agent,
        "_search_products",
        fake_search_products,
    )

    # Simulate Gemini calling the registered search tool.
    def fake_send_message(message):
        assert "smartphone" in message.lower()

        config = captured["config"]

        search_tool = next(
            tool
            for tool in config.tools
            if tool is shopping_agent.search_products
        )

        results = search_tool(
            query=message,
            min_ram_gb=8,
            min_storage_gb=256,
        )

        assert len(results) == 1
        assert results[0]["name"] == "Samsung Galaxy A17"

        return SimpleNamespace(
            text="Samsung Galaxy A17 is one of the matching products."
        )

    fake_chat = SimpleNamespace(
        send_message=fake_send_message
    )

    # Replace the complete Gemini client to prevent real API calls.
    def fake_create(**kwargs):
        captured.update(kwargs)
        return fake_chat

    fake_client = SimpleNamespace(
        chats=SimpleNamespace(
            create=fake_create
        )
    )

    monkeypatch.setattr(
        shopping_agent,
        "client",
        fake_client,
    )

    # Create the shopping agent using the mocked client.
    chat = shopping_agent.create_shopping_chat()

    response = shopping_agent.chat_with_agent(
        chat,
        "Find a smartphone under 15000 EGP "
        "with at least 8GB RAM and 256GB storage.",
    )

    # Verify the response.
    assert isinstance(response, str)
    assert "Samsung" in response

    # Verify that both tools are registered.
    registered_tools = captured["config"].tools

    assert shopping_agent.search_products in registered_tools
    assert shopping_agent.compare_products in registered_tools

    # Verify the actual parameters passed to the internal search.
    assert len(search_calls) == 1

    actual_call = search_calls[0]

    assert actual_call["budget"] == 15000.0
    assert actual_call["top_n"] == 5
    assert actual_call["min_ram_gb"] == 8
    assert actual_call["min_storage_gb"] == 256
    assert actual_call["network"] is None

    assert "smartphone" in actual_call["query"].lower()


def test_shopping_agent_rejects_empty_message():
    try:
        shopping_agent.chat_with_agent(object(), "   ")
    except ValueError:
        pass
    else:
        raise AssertionError("Empty message should be rejected.")

from souqsmart.agent.multi_agent import classify_intent


def test_comparison_requests_route_to_comparison_agent():
    assert classify_intent("Compare these two phones") == "comparison"
    assert classify_intent("قارن المنتجات دي") == "comparison"


def test_discovery_requests_route_to_search_agent():
    assert classify_intent("Find Samsung phones under 15000 EGP") == "search"


def test_alternative_requests_are_detected_and_require_fresh_search():
    from souqsmart.agent.multi_agent import is_alternative_request

    assert is_alternative_request(
        "Show me alternatives to Samsung Galaxy A17 and compare their prices"
    )
    assert is_alternative_request("هات بدائل للموبايل ده")
    assert not is_alternative_request("Compare Samsung Galaxy A17 and A16")


def test_alternatives_search_excludes_previously_shown_product_before_comparison(monkeypatch):
    import souqsmart.agent.multi_agent as multi_agent

    calls = []
    shown_ids = ["PHN-013"]

    def fake_chat_with_agent(chat, message, *, tool_results, constraints, shown_product_ids):
        calls.append((chat, message))
        if chat == "search-chat":
            tool_results.append({
                "tool": "search_products",
                "results": [
                    {"canonical_product_id": "PHN-021", "name": "Alternative A"},
                    {"canonical_product_id": "PHN-022", "name": "Alternative B"},
                ],
            })
            shown_product_ids.extend(["PHN-021", "PHN-022"])
            return "Found two alternatives."
        if chat == "comparison-chat":
            assert "PHN-021, PHN-022" in message
            assert "PHN-013" not in message
            tool_results.append({"tool": "compare_products", "results": []})
            return "Compared alternatives."
        raise AssertionError("Unexpected agent")

    monkeypatch.setattr(multi_agent, "chat_with_agent", fake_chat_with_agent)
    agents = {
        "search": "search-chat",
        "comparison": "comparison-chat",
        "supervisor": type("Supervisor", (), {
            "send_message": lambda self, message: type("Response", (), {"text": "Done."})()
        })(),
    }
    tool_results = []
    reply, agent_type = multi_agent.run_multi_agent_turn(
        agents,
        "Show me alternatives to Samsung Galaxy A17 and compare their prices",
        tool_results=tool_results,
        constraints={},
        shown_product_ids=shown_ids,
    )

    assert reply == "Done."
    assert agent_type == "comparison"
    assert [item[0] for item in calls] == ["search-chat", "comparison-chat"]
    assert [item["tool"] for item in tool_results] == ["search_products", "compare_products"]


def test_alternatives_with_fewer_than_two_results_do_not_call_comparison(monkeypatch):
    import souqsmart.agent.multi_agent as multi_agent

    calls = []

    def fake_chat_with_agent(chat, message, *, tool_results, constraints, shown_product_ids):
        calls.append(chat)
        tool_results.append({
            "tool": "search_products",
            "results": [{"canonical_product_id": "PHN-021", "name": "Alternative A"}],
        })
        shown_product_ids.append("PHN-021")
        return "Found one alternative."

    monkeypatch.setattr(multi_agent, "chat_with_agent", fake_chat_with_agent)
    agents = {"search": "search-chat", "comparison": "comparison-chat", "supervisor": object()}
    tool_results = []
    reply, agent_type = multi_agent.run_multi_agent_turn(
        agents,
        "Find alternatives to Samsung Galaxy A17 and compare prices",
        tool_results=tool_results,
        constraints={},
        shown_product_ids=["PHN-013"],
    )

    assert reply == "Found one alternative."
    assert agent_type == "search"
    assert calls == ["search-chat"]
    assert [item["tool"] for item in tool_results] == ["search_products"]

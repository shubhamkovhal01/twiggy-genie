TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"}


def new_token(client):
    profile = {"diet": "veg", "allergens": ["dairy"], "city": "Pune", "budget": 500}
    return client.post("/api/eval/token", json=profile).json()["token"]


def rpc(client, token, method, params=None):
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                       headers={"Authorization": f"Bearer {token}",
                                "Accept": "application/json, text/event-stream"})


def tool(client, token, name, **arguments):
    return rpc(client, token, "tools/call", {"name": name, "arguments": arguments}).json()["result"]


def test_no_token_is_rejected(client):
    assert rpc(client, "wrong", "tools/list").status_code == 401


def test_all_eight_tools_have_schemas(client):
    tools = rpc(client, new_token(client), "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == TOOLS
    assert all(t["inputSchema"] and t["outputSchema"] for t in tools)


def test_guardrails_apply_through_mcp(client):
    token = new_token(client)
    assert tool(client, token, "add_to_cart", dish_id="D1")["isError"]  # dairy
    assert tool(client, token, "add_to_cart", dish_id="D2", quantity=True)["isError"]
    assert tool(client, token, "place_order", confirmation_id="made-up")["isError"]


def test_full_order_through_mcp(client):
    token = new_token(client)
    tool(client, token, "add_to_cart", dish_id="D2", quantity=2)
    preview = tool(client, token, "preview_order")["structuredContent"]
    order = tool(client, token, "place_order", confirmation_id=preview["confirmation_id"])
    assert order["structuredContent"]["status"] == "PLACED"
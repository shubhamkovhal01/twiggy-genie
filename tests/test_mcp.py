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
    refused = tool(client, token, "add_to_cart", dish_id="D1")  # straight to the cart, no search
    assert refused["isError"] and "dairy" in refused["content"][0]["text"]
    assert tool(client, token, "view_cart")["structuredContent"]["items"] == []
    assert tool(client, token, "add_to_cart", dish_id="D2", quantity=True)["isError"]
    assert tool(client, token, "place_order", confirmation_id="made-up")["isError"]


def test_full_order_through_mcp(client):
    token = new_token(client)
    tool(client, token, "add_to_cart", dish_id="D2", quantity=2)
    preview = tool(client, token, "preview_order")["structuredContent"]
    order = tool(client, token, "place_order", confirmation_id=preview["confirmation_id"])
    assert order["structuredContent"]["status"] == "PLACED"

def test_unknown_paths_are_not_found_rather_than_unauthorised(client):
    for path in ("/.well-known/oauth-authorization-server", "/.well-known/unknown", "/nope"):
        assert client.get(path).status_code == 404


def test_track_latest_order_without_an_id(client):
    token = new_token(client)
    tool(client, token, "add_to_cart", dish_id="D2")
    bill = tool(client, token, "preview_order")["structuredContent"]
    assert bill["delivery_fee"] == 0 and bill["address_is_default"]
    tool(client, token, "place_order", confirmation_id=bill["confirmation_id"])
    latest = tool(client, token, "track_order")["structuredContent"]
    assert latest["status_label"] == "Order placed" and latest["eta_minutes"] == 5


def test_discovery_documents(client):
    resource = client.get("/.well-known/oauth-protected-resource").json()
    assert resource["resource"].endswith("/mcp") and resource["bearer_methods_supported"] == ["header"]
    assert client.get("/.well-known/mcp.json").json()["transport"] == "streamable-http"
    assert client.get("/no-such-page").status_code == 404

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import engine
from app.main import app
from app.models import Dish, Restaurant

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as client:
        with Session(engine) as s:
            s.add(Restaurant(id="R1", name="Test", city="Pune", cuisine="X", description="", lat=0, lng=0,
                             rating=4, open_hours="10:00-23:00", is_open=True, price_band=1))
            s.add(Dish(id="D1", restaurant_id="R1", name="Paneer", veg_type="veg", jain_friendly=True,
                       spice_level=1, allergens=["dairy"], price=300, prep_minutes=10, rating=4))
            s.add(Dish(id="D2", restaurant_id="R1", name="Rice", veg_type="veg", jain_friendly=True,
                       spice_level=1, allergens=[], price=100, prep_minutes=10, rating=4))
            s.commit()
        yield client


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
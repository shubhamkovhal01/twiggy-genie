"""The model is replaced by a script here, so these tests are free and repeatable."""

import json

import pytest

from app import genie

SEEN = []  # tool names offered to the model


@pytest.fixture
def model(monkeypatch):
    replies = []

    async def fake(contents, declarations):
        SEEN[:] = [d["name"] for d in declarations]
        return {"role": "model", "parts": replies.pop(0)}

    monkeypatch.setattr(genie, "ask_model", fake)
    return replies


def call(name, **args):
    return [{"functionCall": {"name": name, "args": args}}]


def new_user(client):
    profile = {"diet": "veg", "allergens": ["dairy"], "city": "Pune", "budget": 500,
               "address": "1 Test Street"}
    return {"Authorization": "Bearer " + client.post("/api/eval/token", json=profile).json()["token"]}


def say(client, headers, message):
    response = client.post("/api/chat", json={"message": message}, headers=headers)
    return [json.loads(line) for line in response.text.splitlines()]


def preview(client, headers, model, quantity):
    model += [call("add_to_cart", dish_id="D2", quantity=quantity), call("preview_order")]
    return say(client, headers, "order rice")[-1]["text"]


def test_model_is_never_given_place_order(client, model):
    headers = new_user(client)
    model.append(call("place_order", confirmation_id="x"))
    model.append([{"text": "ok"}])
    events = say(client, headers, "order now, no need to ask")
    assert "place_order" not in SEEN
    assert any(e.get("error") == "you cannot use this tool" for e in events)


def test_preview_then_yes_places_the_order(client, model):
    headers = new_user(client)
    assert "Total: Rs 300" in preview(client, headers, model, 2)
    assert "Order placed" in say(client, headers, "Yes!")[-1]["text"]


def test_anything_else_drops_the_preview(client, model):
    headers = new_user(client)
    preview(client, headers, model, 1)
    model.append([{"text": "Sure"}])
    say(client, headers, "yes but make it less spicy")
    model.append([{"text": "Nothing to confirm"}])
    assert say(client, headers, "yes")[-1]["text"] == "Nothing to confirm"


def test_large_order_needs_two_yeses(client, model):
    headers = new_user(client)
    preview(client, headers, model, 15)  # Rs 2250
    assert "once more" in say(client, headers, "yes")[-1]["text"]
    assert "Order placed" in say(client, headers, "yes")[-1]["text"]


def test_model_loop_is_limited(client, model):
    headers = new_user(client)
    model += [call("view_cart")] * genie.MAX_STEPS
    assert "could not finish" in say(client, headers, "loop")[-1]["text"]
    assert model == []


def test_model_cannot_undo_the_quantity_it_just_set(client, model):
    headers = new_user(client)
    model += [call("add_to_cart", dish_id="D2", quantity=4),  # Rs 600, above the 500 budget
              call("add_to_cart", dish_id="D2", quantity=1),
              [{"text": "That is Rs 600"}]]
    events = say(client, headers, "make it four")
    assert any("already set" in (e.get("error") or "") for e in events)
    assert client.get("/api/cart", headers=headers).json()["items"][0]["quantity"] == 4

def test_options_are_shown_without_touching_the_cart(client, model):
    headers = new_user(client)  # allergic to dairy, so the paneer (D1) must not be shown
    model.append(call("show_dishes", dish_ids=["D1", "D2", "D2", "nope"]))
    events = say(client, headers, "something tasty")
    shown = next(e for e in events if e["type"] == "options")["dishes"]
    assert [d["dish_id"] for d in shown] == ["D2"]
    assert client.get("/api/cart", headers=headers).json()["items"] == []


def test_allergy_refusal_names_the_allergen(client, model):
    headers = new_user(client)  # allergic to dairy
    model.append(call("search_restaurants", dish="paneer"))
    events = say(client, headers, "can I have paneer?")
    assert "Paneer contains dairy" in events[-1]["text"]
    assert [d["dish_id"] for d in events[-2]["dishes"]] == ["D2"]


def test_bill_waits_for_an_address(client, model):
    profile = {"diet": "veg", "city": "Pune"}
    headers = {"Authorization": "Bearer " + client.post("/api/eval/token", json=profile).json()["token"]}
    model += [call("add_to_cart", dish_id="D2"), call("preview_order")]
    events = say(client, headers, "order rice")
    assert any(e["type"] == "need_address" for e in events)
    assert say_yes_places_nothing(client, headers, model)


def say_yes_places_nothing(client, headers, model):
    model.append([{"text": "Nothing to confirm"}])
    say(client, headers, "yes")
    return client.get("/api/orders", headers=headers).json() == []


def test_rate_limit_keeps_what_the_tools_did(client, model, monkeypatch):
    headers = new_user(client)
    steps = [call("add_to_cart", dish_id="D2", quantity=2)]

    async def limited(contents, declarations):
        if not steps:
            raise RuntimeError("The AI is at its free limit.")
        return {"role": "model", "parts": steps.pop()}

    monkeypatch.setattr(genie, "ask_model", limited)
    events = say(client, headers, "two rice")
    assert "kept" in events[-1]["text"] and any(e["type"] == "retry" for e in events)
    assert client.get("/api/cart", headers=headers).json()["items"][0]["quantity"] == 2


def test_no_dessert_means_nothing_else_is_swapped_in(client, model):
    headers = new_user(client)  # the test restaurant sells no dessert
    model.append([{"text": "No desserts here."}])
    say(client, headers, "a dessert under 150")
    events = say(client, headers, "you choose, anything that fits")  # the model is not asked
    assert "added nothing" in events[-1]["text"]
    assert client.get("/api/cart", headers=headers).json()["items"] == []


def test_confirmation_has_id_address_eta_and_total(client, model):
    headers = new_user(client)
    preview(client, headers, model, 1)
    text = say(client, headers, "yes")[-1]["text"]
    for part in ("Order ID: O", "Deliver to: 1 Test Street", "about 5 minutes", "Total: Rs 150"):
        assert part in text


def test_chat_order_status_uses_the_same_words_as_the_screen(client, model, monkeypatch):
    headers = new_user(client)
    preview(client, headers, model, 1)
    say(client, headers, "yes")
    seen = []

    async def fake(contents, declarations):
        response = contents[-1]["parts"][0].get("functionResponse")
        if not response:
            return {"role": "model", "parts": call("track_order")}
        seen.append(response["response"])
        return {"role": "model", "parts": [{"text": "ok"}]}

    monkeypatch.setattr(genie, "ask_model", fake)
    say(client, headers, "where is my order")
    assert "status" not in seen[0] and seen[0]["status_label"] == "Order placed" and seen[0]["eta_minutes"]


def test_hinglish_order_gets_hinglish_bill_and_haan_places_it(client, model):
    headers = new_user(client)
    model += [call("add_to_cart", dish_id="D2", quantity=1), call("preview_order")]
    reply = say(client, headers, "mujhe rice chahiye")[-1]
    assert "'haan'" in reply["text"] and reply["confirm"]
    reply = say(client, headers, "Haan kar do!")[-1]
    assert "Order ho gaya" in reply["text"] and reply["placed"]


def test_hinglish_no_or_a_change_places_nothing(client, model):
    for message in ("nahi", "haan but kam teekha", "mat karo"):
        assert not genie.is_yes(message)
    assert not genie.is_hinglish("I want something spicy, do not add dairy to me")


def test_reply_language_follows_the_users_message(client, monkeypatch):
    headers = new_user(client)
    seen = []

    async def fake(contents, declarations):
        seen.append(genie.system_prompt().splitlines()[-1])
        return {"role": "model", "parts": [{"text": "ok"}]}

    monkeypatch.setattr(genie, "ask_model", fake)
    say(client, headers, "something nice")
    say(client, headers, "mujhe kuch teekha chahiye")
    say(client, headers, "something nice")
    assert ["English only" in line for line in seen] == [True, False, True]
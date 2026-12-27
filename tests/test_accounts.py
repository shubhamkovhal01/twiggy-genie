PROFILE = {"diet": "veg", "allergens": ["dairy"], "city": "pune", "budget": 500, "address": "12 MG Road"}


def sign_up(client, email):
    body = {"email": email, "password": "test-pass-123", **PROFILE}
    return client.post("/api/auth/signup", json=body)


def log_in(client, email, password="test-pass-123"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def bearer(response):
    return {"Authorization": "Bearer " + response.json()["token"]}


def test_sign_up_then_log_in(client):
    first = bearer(sign_up(client, "a@example.com"))
    second = bearer(log_in(client, "A@Example.com"))
    for headers in (first, second):  # logging in again does not break the first token
        saved = client.get("/api/profile", headers=headers).json()
        assert saved["address"] == "12 MG Road" and saved["city"] == "Pune"


def test_wrong_password_and_duplicate_email(client):
    sign_up(client, "b@example.com")
    assert log_in(client, "b@example.com", "wrong-password").status_code == 401
    assert log_in(client, "nobody@example.com").status_code == 401
    assert sign_up(client, "b@example.com").status_code == 409


def test_password_is_not_stored_as_text(client):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db import engine
    from app.models import User

    sign_up(client, "c@example.com")
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.email == "c@example.com"))
    assert "test-pass-123" not in user.password_hash


def test_log_out_ends_the_token(client):
    headers = bearer(sign_up(client, "d@example.com"))
    client.post("/api/auth/logout", headers=headers)
    assert client.get("/api/cart", headers=headers).status_code == 401


def test_saving_the_profile_empties_the_cart(client):
    headers = bearer(sign_up(client, "e@example.com"))
    client.post("/api/cart/items", json={"dish_id": "D2"}, headers=headers)
    client.put("/api/profile", json={**PROFILE, "allergens": []}, headers=headers)
    assert client.get("/api/cart", headers=headers).json()["items"] == []

def test_a_new_address_keeps_the_cart_and_history_lists_orders(client):
    headers = bearer(sign_up(client, "history@example.com"))
    client.post("/api/cart/items", json={"dish_id": "D2"}, headers=headers)
    old_bill = client.post("/api/orders/preview", headers=headers).json()
    saved = client.get("/api/profile", headers=headers).json()
    client.put("/api/profile", json={**saved, "address": "12 New Road"}, headers=headers)
    assert client.get("/api/cart", headers=headers).json()["items"]
    old = client.post("/api/orders", json={"confirmation_id": old_bill["confirmation_id"]}, headers=headers)
    assert old.status_code != 200  # that bill showed the old address
    bill = client.post("/api/orders/preview", headers=headers).json()
    client.post("/api/orders", json={"confirmation_id": bill["confirmation_id"]}, headers=headers)
    history = client.get("/api/orders", headers=headers).json()
    assert [order["address"] for order in history] == ["12 New Road"]


def test_name_login_and_logout(client):
    body = {"email": "name@example.com", "password": "password123", "diet": "veg", "city": "Pune", "name": "Shubham"}
    assert client.post("/api/auth/signup", json=body).status_code == 200
    wrong = client.post("/api/auth/login", json={"email": body["email"], "password": "password999"})
    assert wrong.status_code == 401
    token = client.post("/api/auth/login", json={k: body[k] for k in ("email", "password")}).json()["token"]
    headers = {"Authorization": "Bearer " + token}
    assert client.get("/api/profile", headers=headers).json()["name"] == "Shubham"
    client.post("/api/auth/logout", headers=headers)
    assert client.get("/api/profile", headers=headers).status_code == 401

def new_user(client, allergens):
    profile = {"diet": "veg", "allergens": allergens, "city": "Pune"}
    return {"Authorization": "Bearer " + client.post("/api/eval/token", json=profile).json()["token"]}


def search(client, headers, **params):
    return client.get("/api/restaurants", params=params, headers=headers).json()


def test_search_by_dish_name_returns_ids(client):
    found = search(client, new_user(client, []), dish="biryani, rice")
    assert [d["id"] for d in found[0]["dishes"]] == ["D2"]


def test_dish_search_never_shows_an_allergen(client):
    assert search(client, new_user(client, ["dairy"]), dish="paneer") == []

def test_diet_words_do_not_hide_every_dish(client):
    profile = {"diet": "jain", "city": "Pune"}
    headers = {"Authorization": "Bearer " + client.post("/api/eval/token", json=profile).json()["token"]}
    assert client.get("/api/restaurants?dish=jain", headers=headers).json()


def test_a_restaurant_name_finds_that_restaurant(client):
    profile = {"diet": "veg", "city": "Pune"}
    headers = {"Authorization": "Bearer " + client.post("/api/eval/token", json=profile).json()["token"]}
    assert client.get("/api/restaurants?dish=Test", headers=headers).json()[0]["id"] == "R1"

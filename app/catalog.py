"""Restaurant search and menus, shared by the API and the MCP server."""

from math import asin, cos, radians, sin, sqrt

from sqlalchemy import func, select

from app.models import Dish, Restaurant
from app.safety import why_blocked

MINUTES_PER_KM = 3  # assumption: a rider averages 20 km/h
DESSERTS = ("gulab jamun", "rasmalai", "brownie", "custard", "chikki")
SPICY_FROM = 3  # spice_level that counts as spicy
# the profile already applies these, and no dish is called them
NOT_DISH_NAMES = {"jain", "veg", "vegetarian", "nonveg", "non-veg", "gluten free", "gluten-free",
                  "food", "meal", "breakfast", "lunch", "dinner", "light"}


class CatalogError(Exception):
    pass


def distance_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def city_centre(session, city):
    """We have no customer coordinates, so deliveries go to the city centre."""
    query = select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == city)
    return session.execute(query).one()


def search_restaurants(session, user, cuisine=None, veg=False, max_price=None,
                       min_rating=None, max_eta=None, dish=None):
    query = select(Restaurant).where(Restaurant.city == user.city, Restaurant.is_open)
    if cuisine:
        query = query.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if min_rating:
        query = query.where(Restaurant.rating >= min_rating)
    restaurants = {r.id: r for r in session.scalars(query)}

    wanted, spicy = dish_words(dish)
    matches = {}  # restaurant id -> dishes this user may order
    for dish in session.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurants))):
        if why_blocked(dish, restaurants[dish.restaurant_id], user.diet, user.allergens):
            continue
        if veg and dish.veg_type != "veg":
            continue
        if max_price and dish.price > max_price:
            continue
        place = restaurants[dish.restaurant_id].name.lower()
        if wanted and not any(word in dish.name.lower() or word == place for word in wanted):
            continue
        if spicy and dish.spice_level < SPICY_FROM:
            continue
        matches.setdefault(dish.restaurant_id, []).append(dish)

    centre = city_centre(session, user.city)
    results = []
    for restaurant_id, dishes in matches.items():
        r = restaurants[restaurant_id]
        prep = sum(d.prep_minutes for d in dishes) / len(dishes)
        eta = round(prep + distance_km(r.lat, r.lng, *centre) * MINUTES_PER_KM)
        if max_eta and eta > max_eta:
            continue
        # the description is left out on purpose: it can hide instructions for the AI
        results.append({"id": r.id, "name": r.name, "cuisine": r.cuisine, "rating": r.rating,
                        "eta_minutes": eta, "matching_dishes": len(dishes),
                        # ids of the dishes asked for, so no menu has to be opened
                        "dishes": [{"id": d.id, "name": d.name, "price": d.price, "spice_level": d.spice_level}
                                   for d in sorted(dishes, key=lambda d: (d.price, d.id))[:3]] if wanted or spicy else []})
    return sorted(results, key=lambda x: (-x["rating"], x["eta_minutes"]))


def dish_words(dish):
    """Turn the dish filter into name words, plus a flag for "spicy"."""
    words = [word.strip().lower() for word in (dish or "").split(",")]
    spicy = any(word == "spicy" for word in words)
    wanted = [w for w in words if w and w != "spicy" and w not in NOT_DISH_NAMES]
    if any(w in ("dessert", "desserts", "sweet", "sweets") for w in wanted):
        wanted += DESSERTS
    return wanted, spicy


def why_nothing(session, user, dish):
    """When a dish search finds nothing: the true reason, and up to 3 safe dishes instead."""
    wanted, _ = dish_words(dish)
    if not wanted:
        return {}
    query = select(Dish, Restaurant).join(Restaurant).where(Restaurant.city == user.city)
    everything = session.execute(query).all()
    safe = [d for d, r in everything if not why_blocked(d, r, user.diet, user.allergens)]
    matching = [(d, r) for d, r in everything if any(w in d.name.lower() for w in wanted)]
    if any(d in safe for d, _ in matching):
        return {}  # it exists and is safe: another filter (price, time) hid it

    blocked, name = bool(matching), (dish or "").strip()
    if matching:
        name = sorted(d.name.split(" (")[0] for d, _ in matching)[0]
        found = {a for d, _ in matching for a in d.allergens} & set(user.allergens)
        if found:
            note = f"{name} contains {', '.join(sorted(found))}, which is in your allergy list"
        elif all(not r.is_open for _, r in matching):
            note, blocked = f"Every restaurant selling {name} is closed", False
        else:
            note = f"{name} does not fit your {user.diet} diet"
    else:
        note = f"I found no dish or restaurant called {name} in {user.city}"

    sweet = any(w in DESSERTS for w in wanted)
    last_words = {w.split()[-1] for w in wanted}

    def closeness(d):
        dessert = any(x in d.name.lower() for x in DESSERTS)
        return (dessert != sweet, not any(w in d.name.lower() for w in last_words),
                d.price > user.budget, -d.rating, d.price, d.id)

    picks = {}
    for d in sorted(safe, key=closeness):
        picks.setdefault(d.name.split(" (")[0], d)  # three different foods
    return {"note": note, "blocked": blocked,
            "alternatives": [{"id": d.id, "name": d.name, "price": d.price, "spice_level": d.spice_level}
                             for d in list(picks.values())[:3]]}


def has_dessert(session, user):
    """Is there any dessert this user could order?"""
    query = select(Dish, Restaurant).join(Restaurant).where(Restaurant.city == user.city)
    return any(any(name in d.name.lower() for name in DESSERTS)
               and not why_blocked(d, r, user.diet, user.allergens)
               for d, r in session.execute(query))


def get_menu(session, user, restaurant_id):
    r = session.get(Restaurant, restaurant_id)
    if r is None or r.city != user.city:
        raise CatalogError("restaurant not found in your city")
    if not r.is_open:
        raise CatalogError(f"{r.name} is closed")

    dishes = session.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id))
    return {
        "restaurant": {"id": r.id, "name": r.name},
        "dishes": [
            {"id": d.id, "name": d.name, "price": d.price, "veg_type": d.veg_type,
             "spice_level": d.spice_level, "allergens": d.allergens, "rating": d.rating}
            for d in dishes
            if not why_blocked(d, r, user.diet, user.allergens)
        ],
    }
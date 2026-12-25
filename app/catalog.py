"""Restaurant search and menus, shared by the API and the MCP server."""

from math import asin, cos, radians, sin, sqrt

from sqlalchemy import func, select

from app.models import Dish, Restaurant
from app.safety import why_blocked

MINUTES_PER_KM = 3  # assumption: a rider averages 20 km/h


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

    wanted = [word.strip().lower() for word in (dish or "").split(",") if word.strip()]
    matches = {}  # restaurant id -> dishes this user may order
    for dish in session.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurants))):
        if why_blocked(dish, restaurants[dish.restaurant_id], user.diet, user.allergens):
            continue
        if veg and dish.veg_type != "veg":
            continue
        if max_price and dish.price > max_price:
            continue
        if wanted and not any(word in dish.name.lower() for word in wanted):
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
                                   for d in sorted(dishes, key=lambda d: (d.price, d.id))[:3]] if wanted else []})
    return sorted(results, key=lambda x: (-x["rating"], x["eta_minutes"]))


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
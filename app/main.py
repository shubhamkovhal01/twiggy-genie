import hashlib
import secrets
from math import asin, cos, radians, sin, sqrt
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StrictBool, StrictInt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cart import CartError, set_item, view_cart
from app import orders
from app.db import engine
from app.models import Base, Dish, Restaurant, User
from app.safety import clean_allergens, why_blocked

MINUTES_PER_KM = 3  # assumption: a rider averages 20 km/h

Base.metadata.create_all(engine)
app = FastAPI(title="Twiggy Commerce API")
bearer = HTTPBearer()


def get_session():
    with Session(engine) as session:
        yield session


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(
    auth: HTTPAuthorizationCredentials = Depends(bearer),
    session: Session = Depends(get_session),
):
    user = session.scalar(select(User).where(User.token_hash == hash_token(auth.credentials)))
    if user is None:
        raise HTTPException(401, "invalid token")
    return user


class Profile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = []
    city: str
    budget: int = Field(500, gt=0)


@app.post("/api/eval/token")
def create_eval_user(profile: Profile, session: Session = Depends(get_session)):
    try:
        allergens = clean_allergens(profile.allergens)
    except ValueError as error:
        raise HTTPException(422, str(error))
    city = session.scalar(
        select(Restaurant.city).where(func.lower(Restaurant.city) == profile.city.strip().lower())
    )
    if city is None:
        raise HTTPException(422, f"we do not deliver in {profile.city}")

    token = secrets.token_urlsafe(32)
    session.add(User(token_hash=hash_token(token), diet=profile.diet,
                     allergens=allergens, city=city, budget=profile.budget))
    session.commit()
    return {"token": token}


def distance_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def city_centre(session, city):
    """We have no customer coordinates, so deliveries go to the city centre."""
    query = select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == city)
    return session.execute(query).one()


@app.get("/api/restaurants")
def search_restaurants(
    cuisine: str | None = None,
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    query = select(Restaurant).where(Restaurant.city == user.city, Restaurant.is_open)
    if cuisine:
        query = query.where(func.lower(Restaurant.cuisine) == cuisine.lower())
    if min_rating:
        query = query.where(Restaurant.rating >= min_rating)
    restaurants = {r.id: r for r in session.scalars(query)}

    matches = {}  # restaurant id -> dishes this user may order
    for dish in session.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurants))):
        if why_blocked(dish, restaurants[dish.restaurant_id], user.diet, user.allergens):
            continue
        if veg and dish.veg_type != "veg":
            continue
        if max_price and dish.price > max_price:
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
                        "eta_minutes": eta, "matching_dishes": len(dishes)})
    return sorted(results, key=lambda x: (-x["rating"], x["eta_minutes"]))


@app.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(
    restaurant_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    r = session.get(Restaurant, restaurant_id)
    if r is None or r.city != user.city:
        raise HTTPException(404, "restaurant not found in your city")
    if not r.is_open:
        raise HTTPException(409, f"{r.name} is closed")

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


class CartChange(BaseModel):
    dish_id: str
    quantity: StrictInt = 1  # the new quantity, 0 removes the dish


@app.post("/api/cart/items")
def change_cart(
    change: CartChange,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    try:
        return set_item(session, user, change.dish_id, change.quantity)
    except CartError as error:
        raise HTTPException(409, str(error))


@app.get("/api/cart")
def get_cart(user: User = Depends(current_user), session: Session = Depends(get_session)):
    return view_cart(session, user)


def run(action, *args):
    """Run an order action and turn a refusal into a clear error."""
    try:
        return action(*args)
    except orders.OrderError as error:
        raise HTTPException(409, str(error))


class PlaceOrder(BaseModel):
    confirmation_id: str
    confirm_large_order: StrictBool = False


@app.post("/api/orders/preview")
def preview(user: User = Depends(current_user), session: Session = Depends(get_session)):
    return run(orders.preview_order, session, user)


@app.post("/api/orders")
def place(body: PlaceOrder, user: User = Depends(current_user), session: Session = Depends(get_session)):
    return run(orders.place_order, session, user, body.confirmation_id, body.confirm_large_order)


@app.get("/api/orders/{order_id}")
def track(order_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    return run(orders.track_order, session, user, order_id)


@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str, user: User = Depends(current_user), session: Session = Depends(get_session)):
    return run(orders.cancel_order, session, user, order_id)
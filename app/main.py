import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StrictBool, StrictInt
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import catalog, genie, orders
from app.auth import find_user, hash_token
from app.cart import CartError, set_item, view_cart
from app.db import engine
from app.mcp_server import mcp, mcp_app
from app.models import Base, Restaurant, User
from app.safety import clean_allergens

Base.metadata.create_all(engine)


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():  # the MCP server needs this while the app runs
        yield


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
bearer = HTTPBearer()


def get_session():
    with Session(engine) as session:
        yield session


def current_user(
    auth: HTTPAuthorizationCredentials = Depends(bearer),
    session: Session = Depends(get_session),
):
    user = find_user(session, f"Bearer {auth.credentials}")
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


def run_catalog(action, *args):
    try:
        return action(*args)
    except catalog.CatalogError as error:
        raise HTTPException(409, str(error))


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
    return run_catalog(catalog.search_restaurants, session, user, cuisine, veg,
                       max_price, min_rating, max_eta)


@app.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(
    restaurant_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    return run_catalog(catalog.get_menu, session, user, restaurant_id)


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


class Message(BaseModel):
    message: str = Field(min_length=1, max_length=500)


@app.post("/api/chat")
def chat(
    body: Message,
    auth: HTTPAuthorizationCredentials = Depends(bearer),
    user: User = Depends(current_user),
):
    events = genie.stream(user.id, auth.credentials, body.message)
    return StreamingResponse(events, media_type="application/x-ndjson")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


# last, so the routes above are matched first; this serves /mcp
app.mount("/", mcp_app)
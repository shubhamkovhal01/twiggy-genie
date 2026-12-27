from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, StrictBool, StrictInt
from sqlalchemy.orm import Session

from app import accounts, catalog, genie, orders
from app.accounts import bearer, current_user, get_session
from app.cart import CartError, set_item, view_cart
from app.db import engine
from app.mcp_server import mcp, mcp_app
from app.models import Base, User

Base.metadata.create_all(engine)


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():  # the MCP server needs this while the app runs
        yield


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
app.include_router(accounts.router)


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
    dish: str | None = None,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    return run_catalog(catalog.search_restaurants, session, user, cuisine, veg,
                       max_price, min_rating, max_eta, dish)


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


@app.get("/api/orders")
def history(user: User = Depends(current_user), session: Session = Depends(get_session)):
    return orders.list_orders(session, user)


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


def public_url(request):
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)  # Vercel ends https for us
    return f"{scheme}://{request.headers['host']}"


@app.get("/.well-known/oauth-protected-resource")
@app.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource(request: Request):
    """RFC 9728. No authorization_servers: there is no OAuth, only a Bearer token header."""
    base = public_url(request)
    return {"resource": f"{base}/mcp", "resource_name": "Twiggy",
            "bearer_methods_supported": ["header"], "resource_documentation": f"{base}/.well-known/mcp.json"}


@app.get("/.well-known/mcp.json")
def mcp_card(request: Request):
    base = public_url(request)
    return {"name": "Twiggy", "description": "Order food from Twiggy", "endpoint": f"{base}/mcp",
            "transport": "streamable-http",
            "authentication": {"type": "bearer", "header": "Authorization: Bearer <token>",
                               "token_endpoint": {"method": "POST", "url": f"{base}/api/eval/token",
                                                  "body": {"diet": "veg", "allergens": [], "city": "Pune",
                                                           "budget": 500}}}}


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


# last, so the routes above are matched first; this serves /mcp
app.mount("/", mcp_app)
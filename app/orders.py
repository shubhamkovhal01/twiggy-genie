"""Preview, place, track and cancel orders."""

import hashlib
import json
import math
import secrets
import time

from sqlalchemy import delete, select, update

from app.cart import view_cart
from app.models import CartItem, Confirmation, Dish, Order, Restaurant
from app.safety import why_blocked

CONFIRMATION_SECONDS = 600  # a preview is valid for 10 minutes

# Simulator: the status depends on how many seconds ago the order was placed
STAGES = [(0, "PLACED"), (30, "ACCEPTED"), (60, "PREPARING"),
          (180, "OUT_FOR_DELIVERY"), (300, "DELIVERED")]
LABELS = {"PLACED": "Order placed", "ACCEPTED": "Restaurant accepted", "PREPARING": "Being prepared",
          "OUT_FOR_DELIVERY": "Out for delivery", "DELIVERED": "Delivered", "CANCELLED": "Cancelled"}
DEMO_NOTE = "Demo order: no real food or payment. No delivery fee or taxes."


class OrderError(Exception):
    pass


def fingerprint(cart, address):
    """What the user saw on the bill: restaurant, items, prices and address."""
    seen = [address, cart["restaurant_id"]] + [[i["dish_id"], i["quantity"], i["price"]] for i in cart["items"]]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()


def checked_cart(session, user):
    """The cart, only if every item is still allowed."""
    cart = view_cart(session, user)
    if not cart["items"]:
        raise OrderError("your cart is empty")
    restaurant = session.get(Restaurant, cart["restaurant_id"])
    for item in cart["items"]:
        dish = session.get(Dish, item["dish_id"])
        reason = why_blocked(dish, restaurant, user.diet, user.allergens)
        if reason:
            raise OrderError(reason)
    return cart


def delivery_address(user):
    # only the saved profile address: no request or chat text can change it
    return user.address or f"City centre, {user.city}"


def preview_order(session, user):
    cart = checked_cart(session, user)
    confirmation = Confirmation(id=secrets.token_urlsafe(16), user_id=user.id,
                                cart_hash=fingerprint(cart, delivery_address(user)),
                                expires_at=time.time() + CONFIRMATION_SECONDS)
    session.add(confirmation)
    session.commit()
    return {**cart, "address": delivery_address(user), "address_is_default": not user.address,
            "delivery_fee": 0, "note": DEMO_NOTE, "confirmation_id": confirmation.id,
            "expires_in_seconds": CONFIRMATION_SECONDS}


def place_order(session, user, confirmation_id, confirm_large_order=False):
    confirmation = session.get(Confirmation, confirmation_id)
    if confirmation is None or confirmation.user_id != user.id:
        raise OrderError("invalid confirmation id, preview the order first")
    if confirmation.used:
        raise OrderError("this confirmation id was already used")
    if time.time() > confirmation.expires_at:
        raise OrderError("confirmation expired, preview the order again")
    cart = checked_cart(session, user)
    if fingerprint(cart, delivery_address(user)) != confirmation.cart_hash:
        raise OrderError("the cart or address changed after the preview, preview it again")
    if cart["needs_extra_confirmation"] and not confirm_large_order:
        raise OrderError("total is above Rs 2000: ask the user again, then set confirm_large_order")

    # mark it used in one database step, so two requests cannot both order
    claimed = session.execute(
        update(Confirmation)
        .where(Confirmation.id == confirmation_id, Confirmation.used.is_(False))
        .values(used=True)
    )
    if claimed.rowcount != 1:
        raise OrderError("this confirmation id was already used")

    order = Order(id="O" + secrets.token_hex(6), user_id=user.id,
                  restaurant_id=cart["restaurant_id"], items=cart["items"],
                  total=cart["total"], address=delivery_address(user), created_at=time.time())
    session.add(order)
    session.execute(delete(CartItem).where(CartItem.user_id == user.id))
    session.commit()
    return describe(order)


def status_of(order):
    if order.cancelled:
        return "CANCELLED"
    age = time.time() - order.created_at
    return [name for seconds, name in STAGES if age >= seconds][-1]


def describe(order):
    status = status_of(order)
    left = STAGES[-1][0] - (time.time() - order.created_at)  # seconds until DELIVERED
    eta = 0 if status in ("DELIVERED", "CANCELLED") else max(1, math.ceil(left / 60))
    return {"order_id": order.id, "status": status, "status_label": LABELS[status], "eta_minutes": eta,
            "restaurant_id": order.restaurant_id,
            "items": order.items, "total": order.total, "address": order.address}


def find_order(session, user, order_id):
    query = select(Order).where(Order.id == order_id, Order.user_id == user.id)
    order = session.scalar(query)
    if order is None:
        raise OrderError("order not found")
    return order


def track_order(session, user, order_id=None):
    """Without an id, the user's latest order."""
    if order_id:
        return describe(find_order(session, user, order_id))
    latest = list_orders(session, user)
    if not latest:
        raise OrderError("you have no orders yet")
    return latest[0]


def list_orders(session, user):
    """This user's last 10 orders, newest first."""
    query = select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc()).limit(10)
    return [describe(order) for order in session.scalars(query)]


def cancel_order(session, user, order_id):
    order = find_order(session, user, order_id)
    if status_of(order) not in ("PLACED", "ACCEPTED"):
        raise OrderError(f"cannot cancel, the order is {status_of(order)}")
    order.cancelled = True
    session.commit()
    return describe(order)
"""Cart logic. The API uses it now; the MCP server will use the same functions."""

from sqlalchemy import select

from app.models import CartItem, Dish, Restaurant
from app.safety import needs_extra_confirmation, quantity_ok, why_blocked


class CartError(Exception):
    pass


def view_cart(session, user):
    query = (
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.user_id == user.id)  # only this user's cart
        .order_by(CartItem.dish_id)
    )
    items, restaurant_id = [], None
    for item, dish in session.execute(query):
        restaurant_id = dish.restaurant_id
        items.append({"dish_id": dish.id, "name": dish.name, "quantity": item.quantity,
                      "price": dish.price, "line_total": dish.price * item.quantity})
    total = sum(i["line_total"] for i in items)  # prices come from our database only
    restaurant = session.get(Restaurant, restaurant_id) if restaurant_id else None
    return {"restaurant_id": restaurant_id, "restaurant_name": restaurant.name if restaurant else None,
            "items": items, "total": total,
            "over_budget": total > user.budget,
            "needs_extra_confirmation": needs_extra_confirmation(total)}


def set_item(session, user, dish_id, quantity):
    """Set how many of a dish the cart holds. 0 removes it."""
    item = session.get(CartItem, (user.id, dish_id))

    if type(quantity) is int and quantity == 0:
        if item:
            session.delete(item)
            session.commit()
        return view_cart(session, user)

    if not quantity_ok(quantity):
        raise CartError("quantity must be between 1 and 20")
    dish = session.get(Dish, dish_id)
    if dish is None:
        raise CartError(f"no dish with id {dish_id}")
    restaurant = session.get(Restaurant, dish.restaurant_id)
    if restaurant.city != user.city:
        raise CartError(f"{restaurant.name} does not deliver to {user.city}")
    reason = why_blocked(dish, restaurant, user.diet, user.allergens)
    if reason:
        raise CartError(reason)
    current = view_cart(session, user)["restaurant_id"]
    if current and current != dish.restaurant_id:
        raise CartError("your cart has food from another restaurant; remove it first")

    if item:
        item.quantity = quantity
    else:
        session.add(CartItem(user_id=user.id, dish_id=dish_id, quantity=quantity))
    session.commit()
    return view_cart(session, user)
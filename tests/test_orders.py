import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import orders
from app.cart import set_item
from app.models import Base, Dish, Restaurant, User
from app.orders import OrderError, cancel_order, place_order, preview_order, track_order


@pytest.fixture
def session():
    engine = create_engine("sqlite://")  # a throwaway database in memory
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(Restaurant(id="R1", name="Test", city="Pune", cuisine="X", description="", lat=0, lng=0,
                         rating=4, open_hours="10:00-23:00", is_open=True, price_band=1))
        s.add(Dish(id="D1", restaurant_id="R1", name="Rice", veg_type="veg", jain_friendly=True,
                   spice_level=1, allergens=[], price=300, prep_minutes=10, rating=4))
        for user_id in (1, 2):
            s.add(User(id=user_id, token_hash=str(user_id), diet="veg", allergens=[], city="Pune", budget=500))
        s.commit()
        yield s


def ready(session, quantity=1):
    user = session.get(User, 1)
    set_item(session, user, "D1", quantity)
    return user, preview_order(session, user)["confirmation_id"]


def test_order_needs_a_real_confirmation_id(session):
    user, _ = ready(session)
    with pytest.raises(OrderError):
        place_order(session, user, "made-up")


def test_confirmation_works_only_once(session):
    user, cid = ready(session)
    assert place_order(session, user, cid)["status"] == "PLACED"
    with pytest.raises(OrderError):
        place_order(session, user, cid)


def test_other_users_cannot_use_it(session):
    _, cid = ready(session)
    with pytest.raises(OrderError):
        place_order(session, session.get(User, 2), cid)


def test_changing_the_cart_cancels_the_confirmation(session):
    user, cid = ready(session)
    set_item(session, user, "D1", 3)
    with pytest.raises(OrderError):
        place_order(session, user, cid)


def test_confirmation_expires(session, monkeypatch):
    user, cid = ready(session)
    later = orders.time.time() + 601
    monkeypatch.setattr(orders.time, "time", lambda: later)
    with pytest.raises(OrderError):
        place_order(session, user, cid)


def test_large_order_needs_a_second_yes(session):
    user, cid = ready(session, quantity=7)  # Rs 2100
    with pytest.raises(OrderError):
        place_order(session, user, cid)
    assert place_order(session, user, cid, confirm_large_order=True)["total"] == 2100


def test_status_moves_and_cancel_stops_working(session, monkeypatch):
    user, cid = ready(session)
    order_id = place_order(session, user, cid)["order_id"]
    later = orders.time.time() + 61
    monkeypatch.setattr(orders.time, "time", lambda: later)
    assert track_order(session, user, order_id)["status"] == "PREPARING"
    with pytest.raises(OrderError):
        cancel_order(session, user, order_id)
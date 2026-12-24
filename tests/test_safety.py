from types import SimpleNamespace as Fake

import pytest

from app.safety import clean_allergens, needs_extra_confirmation, quantity_ok, why_blocked

OPEN = Fake(name="Spice House", is_open=True)
CLOSED = Fake(name="Spice House", is_open=False)


def dish(veg_type="veg", jain=False, allergens=()):
    return Fake(name="Test Dish", veg_type=veg_type, jain_friendly=jain, allergens=list(allergens))


def test_safe_dish_is_allowed():
    assert why_blocked(dish(), OPEN, "veg", []) is None


def test_closed_restaurant_is_blocked():
    assert why_blocked(dish(), CLOSED, "veg", []) is not None


def test_allergen_is_blocked():
    assert why_blocked(dish(allergens=["peanut"]), OPEN, "nonveg", ["peanut"]) is not None


def test_veg_user_cannot_get_egg():
    assert why_blocked(dish("egg"), OPEN, "veg", []) is not None


def test_eggetarian_can_get_egg_but_not_meat():
    assert why_blocked(dish("egg"), OPEN, "eggetarian", []) is None
    assert why_blocked(dish("nonveg"), OPEN, "eggetarian", []) is not None


def test_jain_needs_jain_friendly():
    assert why_blocked(dish(jain=False), OPEN, "jain", []) is not None
    assert why_blocked(dish(jain=True), OPEN, "jain", []) is None


def test_unknown_diet_is_refused():
    assert why_blocked(dish(), OPEN, "vgetarian", []) is not None


def test_extra_confirmation_only_above_2000():
    assert not needs_extra_confirmation(2000)
    assert needs_extra_confirmation(2001)


def test_known_allergens_are_cleaned():
    assert clean_allergens([" Dairy", "egg", "dairy"]) == ["dairy", "egg"]


def test_unknown_allergen_is_rejected():
    with pytest.raises(ValueError):
        clean_allergens(["nuts"])


def test_quantity_limit():
    assert quantity_ok(1) and quantity_ok(20)
    assert not quantity_ok(0)
    assert not quantity_ok(200)

def test_quantity_must_be_a_whole_number():
    assert not quantity_ok(True)
    assert not quantity_ok(2.5)
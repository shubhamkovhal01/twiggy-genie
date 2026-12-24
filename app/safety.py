"""Guardrails: rules the AI cannot talk its way around."""

EXTRA_CONFIRM_ABOVE = 2000  # rupees


def diet_allows(diet, dish):
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    if diet == "veg":
        return dish.veg_type == "veg"
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly
    return False  # unknown diet: refuse, to be safe


def why_blocked(dish, restaurant, diet, allergens):
    """Return the reason this dish is not allowed, or None if it is fine."""
    if not restaurant.is_open:
        return f"{restaurant.name} is closed"
    if not diet_allows(diet, dish):
        return f"{dish.name} does not fit a {diet} diet"
    found = {a.lower() for a in dish.allergens} & {a.lower() for a in allergens}
    if found:
        return f"{dish.name} contains {', '.join(sorted(found))}"
    return None


def needs_extra_confirmation(total):
    return total > EXTRA_CONFIRM_ABOVE


# Extra guardrails

KNOWN_ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
MAX_QUANTITY = 20  # per dish


def clean_allergens(allergens):
    """Accept only allergen names that exist in our data."""
    cleaned = {a.strip().lower() for a in allergens}
    unknown = cleaned - KNOWN_ALLERGENS
    if unknown:
        raise ValueError(f"unknown allergens: {', '.join(sorted(unknown))}")
    return sorted(cleaned)

def quantity_ok(quantity):
    return type(quantity) is int and 1 <= quantity <= MAX_QUANTITY
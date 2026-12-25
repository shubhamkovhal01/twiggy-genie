import os
import tempfile

import pytest

# tests must never touch the real database
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"


@pytest.fixture(scope="session")
def client():
    """One running app for all tests: the MCP server can only be started once."""
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    from app.db import engine
    from app.main import app
    from app.models import Dish, Restaurant

    with TestClient(app) as client:
        with Session(engine) as s:
            s.add(Restaurant(id="R1", name="Test", city="Pune", cuisine="X", description="", lat=0, lng=0,
                             rating=4, open_hours="10:00-23:00", is_open=True, price_band=1))
            s.add(Dish(id="D1", restaurant_id="R1", name="Paneer", veg_type="veg", jain_friendly=True,
                       spice_level=1, allergens=["dairy"], price=300, prep_minutes=10, rating=4))
            s.add(Dish(id="D2", restaurant_id="R1", name="Rice", veg_type="veg", jain_friendly=True,
                       spice_level=1, allergens=[], price=150, prep_minutes=10, rating=4))
            s.commit()
        yield client
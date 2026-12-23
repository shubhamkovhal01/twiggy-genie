import json

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.db import engine
from app.models import Base, Dish, Restaurant


def load(filename):
    with open(f"data/{filename}", encoding="utf-8") as file:
        return json.load(file)


def seed():
    Base.metadata.create_all(engine)  # create tables if missing

    with Session(engine) as session:
        if session.scalar(select(func.count()).select_from(Restaurant)) == 0:
            session.execute(insert(Restaurant), load("restaurants.json"))
            session.execute(insert(Dish), load("dishes.json"))
            session.commit()

        print("restaurants:", session.scalar(select(func.count()).select_from(Restaurant)))
        print("dishes:", session.scalar(select(func.count()).select_from(Dish)))


if __name__ == "__main__":
    seed()
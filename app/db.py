import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()  # reads .env

url = os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://", 1)
engine = create_engine(url, pool_pre_ping=True)  # the connection to the database

if __name__ == "__main__":
    with engine.connect() as conn:
        print(conn.execute(text("select 1")).scalar())
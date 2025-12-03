import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.engine import URL
from dotenv import load_dotenv


load_dotenv()

# Production (Tsuru)
print("--- CONNECTING TO PRODUCTION POSTGRES DATABASE ---")
url = URL.create(
    drivername="postgresql+psycopg2",
    username=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    host=os.getenv("DB_HOST"),
    port=os.getenv("DB_PORT"),
    database=os.getenv("DB_NAME"),
    # we need this, since some street names contain ` instead of ', which ASCII can't encode
    query={"client_encoding": "utf8"}
)

engine = create_engine(url)


class Base(DeclarativeBase):
    pass

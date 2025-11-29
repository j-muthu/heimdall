import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.engine import URL
from dotenv import load_dotenv


load_dotenv()

if os.getenv("PGHOST"):
    # Production (Tsuru)
    print("--- CONNECTING TO PRODUCTION POSTGRES DATABASE ---")
    url = URL.create(
        drivername="postgresql+psycopg2",
        username=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        host=os.getenv("PGHOST"),
        port=os.getenv("PGPORT"),
        database=os.getenv("PGDATABASE"),
        # we need this, since some street names contain ` instead of ', which ASCII can't encode
        query={"client_encoding": "utf8"} 
    )
else:
    # Local Development (Laptop), since we do not have access to remote
    print("--- CONNECTING TO LOCAL SQLITE DATABASE ---")
    url = URL.create(drivername="sqlite", database="safewalk.db")

engine = create_engine(url)


class Base(DeclarativeBase):
    pass

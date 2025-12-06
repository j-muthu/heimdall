import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.engine import URL
from dotenv import load_dotenv

# setting up connection to postgres database for production
# environment on Tsuru


load_dotenv()   # loading private credentials for connecting to database

# connecting to production (Tsuru) db
print("--- CONNECTING TO PRODUCTION POSTGRES DATABASE ---")
# constructing postgres connection url using sqlalchemy
url = URL.create(
    drivername="postgresql+psycopg2",
    username=os.getenv("DB_USER"),
    password=os.getenv("DB_PASSWORD"),
    host=os.getenv("DB_HOST"),
    port=os.getenv("DB_PORT"),
    database=os.getenv("DB_NAME"),
    # we need this, since some street names contain ` 
    # instead of ', which ASCII can't encode
    query={"client_encoding": "utf8"}
)

# creating sqlalchemy engine to manage the db connections
engine = create_engine(url)


# base class for ORM models
class Base(DeclarativeBase):
    pass

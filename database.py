from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.engine import URL


# Connect to local SQLite file
url = URL.create(drivername="sqlite", database="safewalk.db")
engine = create_engine(url)


class Base(DeclarativeBase):
    pass

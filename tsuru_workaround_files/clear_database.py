from sqlalchemy.orm import Session
from sqlalchemy import delete
from database import engine
from models import Edge, Node


def clear_database():
    with Session(engine) as session:
        session.execute(delete(Edge))
        session.execute(delete(Node))
        session.commit()
    print("database cleared.")

if __name__ == "__main__":
    clear_database()
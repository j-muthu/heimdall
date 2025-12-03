import json
import sys
import os
from sqlalchemy import insert, delete
from sqlalchemy.orm import Session
from database import engine, Base
from models import Node, Edge

# This instructs Tsuru to take the local json and use it to populate its own postgres db


def load_data():
    print("--- STARTING PRODUCTION SEED ---")

    # Checking json file existence
    if not os.path.exists("seed_data.json"):
        print("ERROR: seed_data.json not found!")
        sys.exit(1)

    # Creating Tables
    print("Ensuring database tables exist...")
    Base.metadata.create_all(engine)

    # Read JSON (needs very low memory compared to the computations)
    print("Reading seed_data.json...")
    with open("seed_data.json", "r") as f:
        data = json.load(f)

    nodes_data = data["nodes"]
    edges_data = data["edges"]
    print(f"Loaded {len(nodes_data)} nodes and {len(edges_data)} edges from file.")

    with Session(engine) as session:
        # Throw out old data
        print("Wiping existing data...")
        session.execute(delete(Edge))
        session.execute(delete(Node))
        session.commit()  # Commit delete first to free space

        # Insert Nodes
        if nodes_data:
            print(f"Inserting {len(nodes_data)} Nodes...")
            session.execute(insert(Node), nodes_data)

        # Insert Edges
        if edges_data:
            print(f"Inserting {len(edges_data)} Edges...")
            session.execute(insert(Edge), edges_data)

        session.commit()

    print("SUCCESS: Production database populated.")


if __name__ == "__main__":
    load_data()

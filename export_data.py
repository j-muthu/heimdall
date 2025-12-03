import json
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from models import Node, Edge

# This file populates seed_data.json with all the data (nodes and edges) from safewalk.db
# Because the json is much lighter and so tsuru can handle it

# This forces a connection to LOCAL SQLite for the export
# We bypass database.py here to ensure we don't accidentally connect to prod if env vars are set
engine = create_engine("sqlite:///safewalk.db")

data = {"nodes": [], "edges": []}

print("--- EXPORTING FROM LOCAL SQLITE ---")

with Session(engine) as session:
    # Export Nodes from safewalk.db
    print("Reading Nodes...")
    nodes = session.scalars(select(Node)).all()
    for n in nodes:
        data["nodes"].append({
            "id": n.id,
            "lat": n.lat,
            "lon": n.lon
        })
    print(f"Captured {len(data['nodes'])} nodes.")

    # Export Edges from safewalk.db
    print("Reading Edges...")
    edges = session.scalars(select(Edge)).all()
    for e in edges:
        data["edges"].append({
            # Note: We do NOT export 'id' because the target DB will auto-generate new ones
            "u_node": e.u_node,
            "v_node": e.v_node,
            "length": e.length,
            "total_crime": e.total_crime,
            "crime_breakdown": e.crime_breakdown,  # SQLAlchemy handles the Dict to JSON conversion
            "highway_type": e.highway_type,
            "is_lit": e.is_lit,
            "name": e.name,
            "geometry": e.geometry
        })
    print(f"Captured {len(data['edges'])} edges.")

# Save file
print("Writing seed_data.json...")
with open("seed_data.json", "w") as f:
    json.dump(data, f, indent=None)  # No indentation to save space

print("SUCCESS: Data exported.")

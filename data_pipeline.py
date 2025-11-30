# import osmnx as ox
# import pandas as pd
# import requests
# import time
# from datetime import datetime, timedelta
# from collections import Counter
# from shapely.geometry import LineString
# from sqlalchemy.orm import Session
# from sqlalchemy import delete
# from database import engine, Base
# from models import Edge, Node
import osmnx as ox
import pandas as pd
import requests
import time
from datetime import datetime, timedelta
from collections import Counter
from shapely.geometry import LineString
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

# Import Models, but NOT the engine from database.py
from models import Base, Edge, Node


# We need to tell osmnx that 'lit' is also a relevant attribute!
ox.settings.useful_tags_way += ["lit"]

# --- FORCE LOCAL SQLITE --- might change back if josh works
DB_NAME = "safewalk.db"
print(f"--- FORCING LOCAL SQLITE CONNECTION: {DB_NAME} ---")
engine = create_engine(f"sqlite:///{DB_NAME}")

# ---- Configs ----
LAT, LON = 51.495, -0.183
RADIUS = 1500
PLACE_NAME = "South Kensington, London"
API_LAT, API_LON = 51.495, -0.183


def get_last_18_months():
    dates = []
    today = datetime.now()
    start_date = today - timedelta(days=60)  # got a 2 month gap
    for i in range(18):
        d = start_date - timedelta(days=30 * i)
        dates.append(d.strftime("%Y-%m"))
    return dates


def extract_highway_info(data):
    highway = data.get("highway", "")
    if isinstance(highway, list):
        # if highway is a list of keywords, just choose the first one
        # our table expects a single string, so we have to do this
        highway = highway[0]

    lit_status = False
    if data.get("lit") == "yes":
        lit_status = True

    return str(highway), lit_status


def run_pipeline():
    # Setup database
    print("Setting up Database...")
    Base.metadata.create_all(engine)

    # Graph Extraction
    print(f"Extracting Graph for {PLACE_NAME}...")
    G = ox.graph_from_point((LAT, LON), dist=RADIUS, network_type="walk")
    print(f"Graph loaded: {len(G.nodes)} nodes, {len(G.edges)} edges.\n")

    # Crime Data Aggregation
    print("Fetching 18 months of Crime Data...")
    months = get_last_18_months()
    all_crimes = []

    for date in months:
        print(f"Fetching {date}...")
        try:
            url = f"https://data.police.uk/api/crimes-street/all-crime?lat={API_LAT}&lng={API_LON}&date={date}"  # noqa: E501
            resp = requests.get(url, timeout=10)

            if resp.status_code == 200:
                crimes = resp.json()
                if crimes:
                    df = pd.DataFrame(crimes)
                    # Keep only relevant data to save memory
                    if "category" in df.columns and "location" in df.columns:
                        all_crimes.append(df[["category", "location", "id"]])
                        print(f"Found {len(df)} crimes.")
                    else:
                        print("Data missing columns.")
                else:
                    print("No data.")
            else:
                print(f"Status {resp.status_code}")
            time.sleep(0.1)  # wait a moment b/c of rate limit
        except Exception as e:
            print(f"Error: {e}")

    if not all_crimes:
        # Empty fallback
        print("No crimes found (or API failed). Proceeding with geometry fix anyway.")
        total_crime_df = pd.DataFrame(columns=['location', 'category', 'id'])
    else:
        total_crime_df = pd.concat(all_crimes)
        if 'id' in total_crime_df.columns:
            total_crime_df = total_crime_df.drop_duplicates(subset=['id'])
        print(f"Total Unique Crimes: {len(total_crime_df)}")

    # Spatial Mapping
    print("\nMapping crimes to Nodes...")
    # Join using unprojected coordinates
    if not total_crime_df.empty:
        crime_lats = total_crime_df["location"].apply(lambda x: x["latitude"]).astype(float)
        crime_lons = total_crime_df["location"].apply(lambda x: x["longitude"]).astype(float)
        # find nearest node for every crime
        nearest_node_ids = ox.distance.nearest_nodes(G, crime_lons, crime_lats)
        # Assign Node ID to the dataframe
        total_crime_df["node_id"] = nearest_node_ids
        # GROUP BY Node and Category to get counts
        # Result:
        crime_groups = total_crime_df.groupby(["node_id", "category"]).size()
    else:
        crime_groups = {}

    # Convert to a dictionary for fast lookup:
    # e.g.: {123: {"burglary": 1, "drugs": 2}, 456: {"theft": 5}, ...}
    node_crime_map = {}

    if hasattr(crime_groups, 'items'):
        # Iterate through the groupby results
        # Careful: When we expand the project to larger areas instead of South Ken, this might be quite slow
        for (node_id, category), count in crime_groups.items():
            if node_id not in node_crime_map:
                node_crime_map[node_id] = Counter()
            node_crime_map[node_id][category] += count

        print(f"Mapped crimes to {len(node_crime_map)} unique nodes.")

    # Prepare Edges (with relevant Geometry fix for straight roads)
    print("\nPreparing Edges with Breakdown...")
    bulk_edges = []

    for u, v, k, data in G.edges(keys=True, data=True):
        # retrieve counter objects for start (u) and end (v) nodes
        c_u = node_crime_map.get(u, Counter())
        c_v = node_crime_map.get(v, Counter())

        # merge the two coutners (Start Node + End Node)
        # This sums up the categories automatically: {"theft": 1} + {"theft": 2} = {"theft": 3}
        total_breakdown = c_u + c_v

        # Calculate simple total for the "total_crime" column
        total_risk = sum(total_breakdown.values())

        highway_type, is_lit = extract_highway_info(data)
        name_obj = data.get("name", "Unknown")
        if isinstance(name_obj, list):
            name_obj = name_obj[0]

        # Fix missing geometry for straight roads:
        if "geometry" in data:
            # this is a curved street, we canuse the existing geometry
            geometry_obj = data['geometry']
        else:
            # this is a straight street (missing geometry)
            # construct the geometry manually from the node coords
            u_node = G.nodes[u]
            v_node = G.nodes[v]
            # LineString takes [(x1,y1),(x2,y2)]
            geometry_obj = LineString([
                (u_node["x"], u_node["y"]),
                (v_node["x"], v_node["y"])
            ])

        # Convert the WKT String for Database
        geometry_str = str(geometry_obj)

        edge = Edge(
            u_node=u,
            v_node=v,
            length=float(data["length"]),
            total_crime=total_risk,
            crime_breakdown=dict(total_breakdown),  # convert counter back into dict, i.e., JSON
            highway_type=str(highway_type),
            is_lit=is_lit,
            name=str(name_obj),
            geometry=geometry_str
        )
        bulk_edges.append(edge)

    # Prepare Nodes
    print("\nPreparing Nodes...")
    bulk_nodes = []
    for node_id, data in G.nodes(data=True):
        node = Node(
            id=node_id,
            lat=data["y"],
            lon=data["x"],
        )
        bulk_nodes.append(node)

    # Load to DB
    print("\nSaving to Database...")
    with Session(engine) as session:
        session.execute(delete(Edge))
        session.execute(delete(Node))

        session.add_all(bulk_edges)
        session.add_all(bulk_nodes)

        session.commit()

    print(f"SUCCESS: Saved {len(bulk_nodes)} nodes and {len(bulk_edges)} edges to database.")


if __name__ == "__main__":
    run_pipeline()

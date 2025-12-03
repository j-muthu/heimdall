import networkx as nx
import shapely.wkt
from sqlalchemy import select
from sqlalchemy.orm import Session
import osmnx as ox
from database import engine
from models import Edge, Node

# Creates a graph from the db


# Global Graph variable
GRAPH = None


def get_graph():
    """
    Returns the loaded graph. Checks, whether
    it is loaded or not. If not loaded, then
    it loads the graph into the working memory.
    """
    global GRAPH
    if GRAPH is None:
        GRAPH = load_graph_from_db()
    return GRAPH


# Load Graph from Database
def load_graph_from_db():
    print("--- LOADING GRAPH INTO MEMORY ---")
    G = nx.MultiDiGraph()
    G.graph["crs"] = "EPSG:4326"  # Same as in data_pipeline.py, standard Lat/Lon protocol

    # Get data from database
    with Session(engine) as session:
        # Load nodes
        nodes = session.scalars(select(Node)).all()
        for node in nodes:
            G.add_node(node.id, x=node.lon, y=node.lat)
        print(f"Loaded {len(nodes)} nodes.")

        # Load edges (only the parts we really want in the working memory)
        stmt = select(
            Edge.u_node,
            Edge.v_node,
            Edge.length,
            Edge.total_crime,
            Edge.crime_breakdown,
            Edge.geometry,
            Edge.name,
            Edge.is_lit,
            Edge.highway_type
        )
        edges = session.execute(stmt).all()

        for u, v, length, crime, breakdown, geom_wkt, name, is_lit, highway_type in edges:
            geom = None
            if geom_wkt:
                try:
                    geom = shapely.wkt.loads(geom_wkt)
                except Exception:
                    pass

            G.add_edge(
                u,
                v,
                key=0,
                length=length,
                total_crime=crime,
                crime_breakdown=breakdown,
                geometry=geom,
                name=name,
                is_lit=is_lit,
                highway_type=highway_type
            )
        print(f"Loaded {len(edges)} edges.")

    return G


def find_nearest_node(G, lon, lat):
    """
    Finds nearest graph node ID to a give lat/lon.
    This uses the osmnx (Open Street Maps library) search
    via nearest_nodes().
    """
    return ox.distance.nearest_nodes(G, float(lon), float(lat))

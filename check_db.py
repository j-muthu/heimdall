import networkx as nx
import osmnx as ox
import shapely.wkt
import matplotlib.pyplot as plt
from sqlalchemy import select, func, or_
from sqlalchemy.orm import Session
from database import engine
from models import Edge, Node

# Helper function to find nearest node ID from DB using Euclidean distance
# (In production, we would use the graph from osmnx, but this proves the DB works on its own)
def get_nearest_node_id(session, target_lat, target_lon):
    # Order by distance squared: (lat-t_lat)^2 + (lon-t_lon)^2
    stmt = select(Node.id).order_by(
        ((Node.lat - target_lat) * (Node.lat - target_lat) +
         (Node.lon - target_lon) * (Node.lon - target_lon))
    ).limit(1)
    return session.scalar(stmt)

def run_checks():
    print("Coneccting to safewalk.db...")
    with Session(engine) as session:

        # Check 1: Do we have nodes?
        print("\nCheck 1: Checking amount of nodes...")
        node_count = session.scalar(select(func.count(Node.id)))
        print(f"Nodes in DB: {node_count}")

        # Check 2: Do we have edges?
        print("\nCheck 2: Checking amount of edges...")
        edge_count = session.scalar(select(func.count(Edge.id)))
        print(f"Edges in DB: {edge_count}")

        # Check 3: Find the most dangerous street
        # Equivalent to SQL: SELECT * FROM EDGES ORDER BY TOTAL_CRIM DESC LIMIT 1
        print("\nCheck 3: Checking most dangerous street...")
        stmt = select(Edge).order_by(Edge.total_crime.desc()).limit(1)
        dangerous_edge = session.scalar(stmt)

        if dangerous_edge:
            print(f"\nMost Dangerous Street: {dangerous_edge.name}")
            print(f" - Length: {dangerous_edge.length:.2f} meters")
            print(f" - Street Type: {dangerous_edge.highway_type}")
            print(f" - Total Crime: {dangerous_edge.total_crime}")
            print(f" - Breakdown: {dangerous_edge.crime_breakdown}")
            print(f" - Lit?: {dangerous_edge.is_lit}")

        # Check 4: Find a specific coordinate (Snapping test) and get crime breakdown
        # We look near South Kensington Station (Lat: 51.494, LON: -0.173)
        print("\nCheck 4: Inspecting Crime at South Kensingtion Station...")
        sk_lat = 51.494
        sk_lon = -0.173

        # Snap to Node
        node_id = get_nearest_node_id(session, sk_lat, sk_lon)
        print(f"    - Coordinate snaps to Node ID: {node_id}")

        # Find connected edges (streets connected to this junction)
        stmt = select(Edge).where(or_(Edge.u_node == node_id, Edge.v_node == node_id))
        connected_edges = session.scalars(stmt).all()

        print(f"    - Found {len(connected_edges)} connected street segments.")

        # Aggregate Crime Breakdown
        print("    - Crime Breakdown for immediate surroundings:")
        for edge in connected_edges:
            # Only print if there's actually crime
            if edge.total_crime > 0:
                print(f"    -> {edge.name or "Unnamed"}: {edge.crime_breakdown}")
            else:
                print(f"    -> {edge.name or "Unnamed"}: Safe (0 crimes)")

        
        # Check 5: Simple Pathfinding
        print("\nCheck 5: Pathfinding Imperial College -> South Ken Station")
        
        # First, load the nodes (we need them for the plotting later)
        print("    Loading Nodes...")
        all_nodes = session.scalars(select(Node)).all()

        # Create a MultiDiGraph (osmnx requires this specific type)
        G = nx.MultiDiGraph()

        # Set the coordinate reference system (EPSG:4326 is Lat/Lon)
        G.graph["crs"] = "EPSG:4326"

        for node in all_nodes:
            # osmnx expects "x" (lon) and "y" (lat) attributes
            G.add_node(node.id, x=node.lon, y=node.lat)
        print(f"        Loaded {len(all_nodes)} nodes.")

        # Next, load the edges (we need their geometryt for the plotting)
        print("    Loading Edges...")
        all_edges = session.scalars(select(Edge)).all()

        for edge in all_edges:            
            # Add edge with key=0 (standard for simple graphs)
            G.add_edge(
                edge.u_node,
                edge.v_node,
                key=0,
                length=edge.length,
                geometry=shapely.wkt.loads(edge.geometry),
                crime=edge.total_crime,
                name=edge.name,
            )
        print(f"        Load {len(all_edges)} edges.")
        
        # Now, define Imperial College location.
        ic_lat, ic_lon = 51.4988, -0.1749

        # Get start and end nodes
        start_node = get_nearest_node_id(session, ic_lat, ic_lon)
        end_node = node_id # reusing node_id from earlier

        print(f"    - Route: {start_node} -> {end_node}")

        # Run Dijkstra (Shortest Path by Distance)
        try:
            path = nx.shortest_path(G, source=start_node, target=end_node, weight="length")

            # Analyze the Result
            total_dist = 0
            total_risk = 0
            print(f"    - Path found! {len(path)} steps.")
            print("    - Turn-by-turn:")

            print("    - Generating Map Image (route_check.png)...")
            # Plot graph_route automatically highlights the path
            fig, ax = ox.plot_graph_route(
                G,
                path,
                route_color="r",        # Red path
                route_linewidth=4,      # Thick line
                node_size=0,            # Hide dots
                edge_color="#555555", # Grey background streets
                bgcolor="black",        # Cool dark mode
                show=False,
                save=True,
                filepath="Images/route_check.png" 
            )
            print("Done! Open \"Images/route_check.png\" to see the backend logic in action.")

            for i in range(len(path) - 1):
                u = path[i]
                v = path[i+1]
                data = G[u][v][0]

                dist = data["length"]
                crime = data["crime"]
                name = data["name"]

                total_dist += dist
                total_risk += crime

                # Print just the first few and last few steps to avoid spamming console
                if i < 5 or i > len(path) - 6:
                    print(f"    {i+1}. Walk {dist:.0f}m along {name} (Risk: {crime})")
                elif i == 5:
                    print(f"    ... (walking) ...")

            print(f"    - TOTAL TRIP: {total_dist:.0f} meters")
            print(f"    - TOTAL RISK EXPOSURE: {total_risk} crimes passed")

        except nx.NetworkXNoPath:
            print("    - ERROR: No path found between these nodes!")


if __name__ == "__main__":
    run_checks()

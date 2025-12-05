import io
import networkx as nx
import numpy as np
import osmnx as ox
import matplotlib
import matplotlib.pyplot as plt
from graph_service import find_nearest_node
from flask import send_file

matplotlib.use('Agg')


def compute_route(G, start_lat, start_lon, end_lat, end_lon, 
                  safety_slider=0.0, exclusions=None, lighting_mode='ignore'):
    """
    core routing logic. returns a dict with:
      - path_ids: list of node ids
      - path_coords: list of [lon, lat] for geojson
      - total_dist: meters
      - filtered_risk: crime count along path
      - error: string if something went wrong, else None
    """
    if exclusions is None:
        exclusions = set()

    # Defining Road Hierarchies
    BUSY_ROADS = {'primary', 'primary_link', 'secondary', 'secondary_link', 'tertiary', 'tertiary_link'}
    VULNERABLE_ROADS = {'footway', 'service', 'path', 'track', 'cycleway', 'steps', 'pedestrian'}

    # snap to nearest nodes
    try:
        start_node = find_nearest_node(G, start_lon, start_lat)
        end_node = find_nearest_node(G, end_lon, end_lat)
    except Exception as e:
        return {"error": f"Snapping failed: {str(e)}"}

    # Calculate cost for the path, depending on crime and crime sensitivity
    def safety_cost(u, v, edge):
        # Unwrap multigraph first, otherwise we get length 1 everywhere!
        edge_data = edge
        # Checking, whether we get handed the attributes, if not we need to access them first.
        if 'length' not in edge and 0 in edge:
            edge_data = edge[0]

        length = edge_data.get('length', 1.0)

        # GET CRIME COUNT BASED ON FILTERS:
        crime_breakdown = edge_data.get('crime_breakdown', {})
        if crime_breakdown and isinstance(crime_breakdown, dict) and len(crime_breakdown) > 0:
            relevant_crime_count = sum(
                count for crime_type, count in crime_breakdown.items()
                if crime_type not in exclusions
            )
        else:
            # FALLBACK: If dict is empty/None, use the raw total!
            # This ensures the routing algorithm SEES the risk.
            relevant_crime_count = edge_data.get('total_crime', 0)

        # GET CORRECT SCALE DEPENDING ON ROAD TYPE
        highway_type = str(edge_data.get('highway_type', 'residential')).lower()

        # Default scale:
        road_type_scale = 1.0

        if highway_type in BUSY_ROADS:
            # Main Road, i.e., scale crime down
            road_type_scale = 0.1
        elif highway_type in VULNERABLE_ROADS:
            # Alley, i.e., scale crime up
            road_type_scale = 2.0

        # CRIME PENALTY FORMULA: Add 10 meters per 1 crime on the path at safety = 1
        crime_penalty = 0
        if relevant_crime_count > 0 and safety_slider > 0:
            crime_penalty = relevant_crime_count * safety_slider * 10 * road_type_scale

        # For people who prefer safety (>0.5 safety), have a base penalty for every vulnerable road type!
        if highway_type in VULNERABLE_ROADS and safety_slider > 0.5:
            # Add 50% of the length as a penalty for any vulnerable road
            crime_penalty += length * 0.5

        # CALCULATE LIGHT PENALTY:
        lighting_penalty = 0
        is_lit = edge_data.get('is_lit', False)  # Default unlit if missing

        if not is_lit:
            if lighting_mode == 'strict':
                # Add an insane penalty to make unlit streets practically impossible
                lighting_penalty = 100000
            elif lighting_mode == 'prefer':
                # Add a moderate penalty of 10 times the road length (so shorter unlit roads are fine)
                lighting_penalty = length * 10

        # Return final weighting of the road
        return length + crime_penalty + lighting_penalty

    # run dijkstra
    try:
        path_ids = nx.dijkstra_path(G, source=start_node, 
                                    target=end_node, weight=safety_cost)
    except nx.NetworkXNoPath:
        return {"error": "No path found"}
    except Exception as e:
        return {"error": f"Routing error: {str(e)}"}

    # build coords and stats
    path_coords = []
    total_dist = 0
    filtered_risk = 0

    unique_street_names = []
    last_name = None

    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]     # this node & following node
        edge_data = G[u][v][0]      # MultiDiGraph (key 0, i.e. ignoring any similar edges for now)

        # Access and collect the street name
        current_name = edge_data.get('name')
        if isinstance(current_name, str) and current_name.strip():
            if current_name.lower() != 'unknown' and current_name != last_name:
                unique_street_names.append(current_name)
                last_name = current_name

        # Geometry (non straight) or straight line
        if edge_data.get('geometry'):
            # Edge is not straight, we use shapely
            # Shapely coords are (x,y), i.e., (lon, lat). GeoJSON expects lon, lat.
            path_coords.extend(list(edge_data['geometry'].coords))
        else:
            # Line is straight, so we need to give it a fake path geom
            u_d, v_d = G.nodes[u], G.nodes[v]
            path_coords.append([u_d['x'], u_d['y']])
            path_coords.append([v_d['x'], v_d['y']])

        total_dist += edge_data.get('length', 0)
        total_time = (total_dist / 1.68) / 60

        crime_breakdown = edge_data.get('crime_breakdown', {})
        if crime_breakdown and isinstance(crime_breakdown, dict):
            edge_risk = sum(count for crime_type, count in crime_breakdown.items() if crime_type not in exclusions)
        else:
            edge_risk = edge_data.get('total_crime', 0)
        filtered_risk += edge_risk

    return {
        "path_ids": path_ids,
        "path_coords": path_coords,
        "total_dist": total_dist,
        "filtered_risk": filtered_risk,
        "street_names": unique_street_names,
        "total_time": total_time,
        "error": None

    }


def render_route_image(G, path_ids, exclusions=None):
    if exclusions is None:
        exclusions = set()

    # === BUILD ROUTE EDGE SET FOR QUICK LOOKUP ===
    route_edges = set()
    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        route_edges.add((u, v))
        route_edges.add((v, u))

    # === FIRST PASS: COMPUTE CRIME COUNTS ===
    all_crimes = []
    edge_info = []

    for u, v, key, data in G.edges(keys=True, data=True):
        crime_breakdown = data.get('crime_breakdown', {})
        if crime_breakdown and isinstance(crime_breakdown, dict):
            crime_count = sum(
                count for crime_type, count in crime_breakdown.items()
                if crime_type not in exclusions
            )
        else:
            crime_count = data.get('total_crime', 0)
        
        all_crimes.append(crime_count)
        edge_info.append((u, v, crime_count))

    # === COMPUTE THRESHOLDS ===
    threshold_medium, threshold_high = np.percentile(all_crimes, [90, 97.5])

    # === BUILD COLOR LIST ===
    COLOR_GREY = "#333333"
    COLOR_ORANGE = "#e67300"
    COLOR_RED = "#cc3333"
    COLOR_ROUTE = "#3b82f6"
    
    edge_colors = []
    for u, v, crime_count in edge_info:
        # route edges are blue, regardless of crime
        if (u, v) in route_edges:
            edge_colors.append(COLOR_ROUTE)
        elif crime_count > threshold_high:
            edge_colors.append(COLOR_RED)
        elif crime_count > threshold_medium:
            edge_colors.append(COLOR_ORANGE)
        else:
            edge_colors.append(COLOR_GREY)

    edge_linewidths = []
    for u, v, crime_count in edge_info:
        if (u, v) in route_edges:
            edge_linewidths.append(3.0)  # thicker for route
        else:
            edge_linewidths.append(1.5)

    # === PLOT EVERYTHING IN ONE CALL ===
    fig, ax = ox.plot_graph(
        G,
        node_size=0,
        edge_color=edge_colors,
        edge_linewidth=edge_linewidths,
        edge_alpha=0.8,
        bgcolor="black",
        show=False,
        close=False
    )

    # === START AND END MARKERS ===
    start_node = G.nodes[path_ids[0]]
    end_node = G.nodes[path_ids[-1]]
    ax.scatter(start_node['x'], start_node['y'], c='#3b82f6', s=100, zorder=5,
               edgecolors='#d3d3d3', linewidths=2)
    ax.scatter(end_node['x'], end_node['y'], c="#44ff44", s=100, zorder=5,
               edgecolors='#d3d3d3', linewidths=2)

    # === LEGEND ===
    from matplotlib.lines import Line2D
    legend_elements = [
        Line2D([0], [0], color='#3b82f6', linewidth=3, label='Route'),
        Line2D([0], [0], color='#e67300', linewidth=4, label='Medium crime street'),
        Line2D([0], [0], color='#cc3333', linewidth=4, label='High crime street'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#3b82f6',
               markeredgecolor='#d3d3d3', markersize=8, linestyle='None', label='Start'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#44ff44',
               markeredgecolor='#d3d3d3', markersize=8, linestyle='None', label='End'),
    ]

    # === DYNAMIC LEGEND POSITIONING ===
    route_xs = [G.nodes[n]['x'] for n in path_ids]
    route_ys = [G.nodes[n]['y'] for n in path_ids]

    if route_xs and route_ys:
        avg_x = sum(route_xs) / len(route_xs)
        avg_y = sum(route_ys) / len(route_ys)
        x_min, x_max = ax.get_xlim()
        y_min, y_max = ax.get_ylim()
        map_center_x = (x_min + x_max) / 2
        map_center_y = (y_min + y_max) / 2
        legend_x = 'left' if avg_x > map_center_x else 'right'
        legend_y = 'lower' if avg_y > map_center_y else 'upper'
        best_loc = f"{legend_y} {legend_x}"
    else:
        best_loc = 'upper right'

    ax.legend(
        handles=legend_elements,
        loc=best_loc,
        facecolor='#222222',
        edgecolor='white',
        labelcolor='white',
        fontsize=8
    )

    # === EXPORT ===
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=150, bbox_inches='tight', facecolor='black')
    buf.seek(0)
    plt.close(fig)

    return send_file(buf, mimetype='image/png')
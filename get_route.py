import io
import networkx as nx
import base64
import numpy as np
import osmnx as ox
import matplotlib
import matplotlib.pyplot as plt
from graph_service import find_nearest_node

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
    """
    generates a matplotlib image of the route with turn-by-turn callouts.
    only shows callouts for streets where the user walks >= 50 metres.
    includes crime heatmap (red=high, green=low) and lit street highlighting for all edges.
    returns base64-encoded PNG string.
    """
    if exclusions is None:
        exclusions = set()

    fig, ax = ox.plot_graph(
        G,
        node_size=0,
        edge_color="#333333",
        bgcolor="black",
        show=False,
        close=False
    )

    # === BUILD ROUTE EDGE SET FOR QUICK LOOKUP ===
    route_edges = set()
    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        route_edges.add((u, v))
        route_edges.add((v, u))  # handle both directions

    # === FIRST PASS: COMPUTE CRIME COUNTS FOR ALL EDGES, FIND PERCENTILES ===
    edge_crimes = {}
    for u, v, key, data in G.edges(keys=True, data=True):
        crime_breakdown = data.get('crime_breakdown', {})
        if crime_breakdown and isinstance(crime_breakdown, dict):
            crime_count = sum(
                count for crime_type, count in crime_breakdown.items()
                if crime_type not in exclusions
            )
        else:
            crime_count = data.get('total_crime', 0)
        edge_crimes[(u, v, key)] = crime_count

    all_crimes = list(edge_crimes.values())
    # thresholds for the three tiers
    threshold_medium = np.percentile(all_crimes, 50)  # above this = orange
    threshold_high = np.percentile(all_crimes, 80)    # above this = red

    # === COLOR MAPPING: GREY (safe) -> ORANGE (medium) -> RED (high) ===
    COLOR_GREY = "#333333"    # same as base graph, effectively invisible
    COLOR_ORANGE = "#e67300"  # medium crime
    COLOR_RED = "#cc3333"     # high crime

    def get_crime_tier(crime_count):
        """
        returns (color, should_draw) based on crime percentile:
        - bottom 50%: grey, don't draw (base graph already grey)
        - 50%-80%: orange, draw
        - above 80%: red, draw
        """
        if crime_count <= threshold_medium:
            return COLOR_GREY, False  # no need to overdraw grey on grey
        elif crime_count <= threshold_high:
            return COLOR_ORANGE, True
        else:
            return COLOR_RED, True

    # === HELPER: DRAW AN EDGE ===
    def draw_edge(u, v, data, color, linewidth, alpha, zorder, capstyle='butt'):
        if data.get('geometry'):
            xs, ys = data['geometry'].xy
            ax.plot(xs, ys, color=color, linewidth=linewidth, 
                    alpha=alpha, solid_capstyle=capstyle, zorder=zorder)
        else:
            u_node, v_node = G.nodes[u], G.nodes[v]
            ax.plot([u_node['x'], v_node['x']], [u_node['y'], v_node['y']],
                    color=color, linewidth=linewidth, 
                    alpha=alpha, solid_capstyle=capstyle, zorder=zorder)

    # === LAYER 0 (LOWEST): LIT STREETS FOR ALL EDGES ===
    # zorder=0 puts this BELOW the base graph edges (which are zorder=1)
    # using 'butt' capstyle prevents alpha stacking at shared nodes
    for u, v, key, data in G.edges(keys=True, data=True):
        if not data.get('is_lit', False):
            continue
        on_route = (u, v) in route_edges or (v, u) in route_edges
        if on_route:
            draw_edge(u, v, data, color="#ebd534", linewidth=10, alpha=0.4, zorder=0, capstyle='round')
        else:
            draw_edge(u, v, data, color="#a5a543", linewidth=3.5, alpha=0.2, zorder=0)

    # === LAYER 2: CRIME HEATMAP FOR ALL EDGES ===
    # discrete tiers: grey (hidden), orange (medium), red (high)
    for u, v, key, data in G.edges(keys=True, data=True):
        crime_count = edge_crimes.get((u, v, key), 0)
        color, should_draw = get_crime_tier(crime_count)

        # skip low-crime edges (they stay the default grey)
        if not should_draw:
            continue

        on_route = (u, v) in route_edges or (v, u) in route_edges

        if on_route:
            draw_edge(u, v, data, color=color, linewidth=6, alpha=0.9, zorder=2)
        else:
            draw_edge(u, v, data, color=color, linewidth=2, alpha=0.5, zorder=2)

    # === LAYER 3: BLUE ROUTE LINE (thinner, on top) ===
    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        edge_data = G[u][v][0]
        draw_edge(u, v, edge_data, color="#3b82f6", linewidth=3, alpha=1.0, zorder=3)

    # === COLLECT TURN POINTS (only for streets >= 50m) ===
    turns = []
    cumulative_dist = 0
    current_street = None
    last_callout_dist = 0  # tracks cumulative distance at the last recorded turn

    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        edge_data = G[u][v][0]

        street_name = edge_data.get('name')
        if isinstance(street_name, list):
            street_name = street_name[0] if street_name else None
        if not street_name or (isinstance(street_name, str) and street_name.lower() == 'unknown'):
            street_name = None

        edge_length = edge_data.get('length', 0)
        current_name = current_street['name'] if current_street else None

        if street_name != current_name:
            if current_street and current_street['length_on_street'] >= 50:
                if current_street['dist_at_turn'] == 0:
                    label = f"Start on {current_street['name']}"
                else:
                    # distance since the last callout, not since start
                    dist_since_last = current_street['dist_at_turn'] - last_callout_dist
                    label = f"After {dist_since_last:.0f}m, turn onto \n{current_street['name']}"
                turns.append({
                    'x': current_street['turn_x'],
                    'y': current_street['turn_y'],
                    'label': label
                })
                # update the reference point for the next turn
                last_callout_dist = current_street['dist_at_turn']

            if street_name:
                node_data = G.nodes[u]
                current_street = {
                    'name': street_name,
                    'turn_x': node_data['x'],
                    'turn_y': node_data['y'],
                    'dist_at_turn': cumulative_dist,
                    'length_on_street': edge_length
                }
            else:
                current_street = None
        else:
            if current_street:
                current_street['length_on_street'] += edge_length

        cumulative_dist += edge_length

    # final street
    if current_street and current_street['length_on_street'] >= 50:
        if current_street['dist_at_turn'] == 0:
            label = f"Start on {current_street['name']}"
        else:
            dist_since_last = current_street['dist_at_turn'] - last_callout_dist
            label = f"After {dist_since_last:.0f}m, turn onto \n{current_street['name']}"
        turns.append({
            'x': current_street['turn_x'],
            'y': current_street['turn_y'],
            'label': label
        })

    # === START AND END MARKERS ===
    start_node = G.nodes[path_ids[0]]
    end_node = G.nodes[path_ids[-1]]
    ax.scatter(start_node['x'], start_node['y'], c='#3b82f6', s=100, zorder=5,
               edgecolors='#d3d3d3', linewidths=2)
    ax.scatter(end_node['x'], end_node['y'], c="#44ff44", s=100, zorder=5,
               edgecolors='#d3d3d3', linewidths=2)

    # === ADD TURN CALLOUTS ===
    for idx, turn in enumerate(turns):
        if turn['label'].startswith("Start on"):
            continue
        pattern = idx % 4
        if pattern == 0:
            offset_x = -70
        elif pattern == 1:
            offset_x = 120
        elif pattern == 2:
            offset_x = -120
        else:
            offset_x = 70

        ax.annotate(
            turn['label'],
            xy=(turn['x'], turn['y']),
            xytext=(offset_x, 0),
            textcoords='offset points',
            fontsize=7,
            color='white',
            ha='center',
            va='center',
            bbox=dict(
                boxstyle='round,pad=0.4',
                facecolor='#162A44',
                edgecolor='#3b82f6',
                linewidth=1.5,
                alpha=0.7
            ),
            arrowprops=dict(
                arrowstyle='->',
                color='#3b82f6'
            ),
            zorder=10
        )

    # === START CALLOUT ===
    # get the first street name for the label, or just say "Start"
    first_street = None
    if turns:
        # if there's a turn that starts with "Start on", extract that
        first_turn_label = turns[0]['label']
        if first_turn_label.startswith("Start on"):
            first_street = first_turn_label.replace("Start on ", "")

    start_label = f"Start on \n{first_street}" if first_street else "Start"

    ax.annotate(
        start_label,
        xy=(start_node['x'], start_node['y']),
        xytext=(0, -30),
        textcoords='offset points',
        fontsize=7,
        color='white',
        ha='center',
        va='center',
        bbox=dict(
            boxstyle='round,pad=0.4',
            facecolor='#3b82f6',
            edgecolor='#d3d3d3',
            linewidth=1.5,
            alpha=0.7
        ),
        arrowprops=dict(
            arrowstyle='->',
            color='#3b82f6'
        ),
        zorder=10
    )

    # === "ARRIVE" CALLOUT ===
    ax.annotate(
        f"Arrive\n({cumulative_dist:.0f}m total)",
        xy=(end_node['x'], end_node['y']),
        xytext=(0, 30),
        textcoords='offset points',
        fontsize=7,
        color='white',
        ha='center',
        va='center',
        bbox=dict(
            boxstyle='round,pad=0.4',
            facecolor='#2d5a27',
            edgecolor='#44ff44',
            linewidth=1.5,
            alpha=0.7
        ),
        arrowprops=dict(
            arrowstyle='->',
            color='#44ff44'
        ),
        zorder=10
    ) 

    # === LEGEND ===
    from matplotlib.lines import Line2D

    legend_elements = [
        Line2D([0], [0], color='#3b82f6', linewidth=3, label='Route'),
        Line2D([0], [0], color='#ebd534', linewidth=6, alpha=0.5, label='Lit street'),
        Line2D([0], [0], color='#e67300', linewidth=4, label='Medium crime street'),
        Line2D([0], [0], color='#cc3333', linewidth=4, label='High crime street'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#3b82f6',
               markeredgecolor='#d3d3d3', markersize=8, linestyle='None', label='Start'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#44ff44',
               markeredgecolor='#d3d3d3', markersize=8, linestyle='None', label='End'),
    ]
    # === DYNAMIC LEGEND POSITIONING ===
    # 1. Calculate the average X and Y (center of mass) of the route
    route_xs = [G.nodes[n]['x'] for n in path_ids]
    route_ys = [G.nodes[n]['y'] for n in path_ids]

    if route_xs and route_ys:
        avg_x = sum(route_xs) / len(route_xs)
        avg_y = sum(route_ys) / len(route_ys)

        # 2. Get the current map boundaries from the axis
        x_min, x_max = ax.get_xlim()
        y_min, y_max = ax.get_ylim()

        # 3. Calculate the center of the map view
        map_center_x = (x_min + x_max) / 2
        map_center_y = (y_min + y_max) / 2

        # 4. Determine the quadrant OPPOSITE to the route's center
        # If route is Right, legend goes Left. If route is Top, legend goes Bottom.
        legend_x = 'left' if avg_x > map_center_x else 'right'
        legend_y = 'lower' if avg_y > map_center_y else 'upper'

        best_loc = f"{legend_y} {legend_x}"
    else:
        # fallback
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

    return base64.b64encode(buf.read()).decode('utf-8')
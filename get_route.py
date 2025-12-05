import io
import networkx as nx
import base64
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


def render_route_image(G, path_ids):
    """
    generates a matplotlib image of the route with turn-by-turn callouts.
    only shows callouts for streets where the user walks >= 50 metres.
    returns base64-encoded PNG string.
    """
    fig, ax = ox.plot_graph(
        G,
        node_size=0,
        edge_color="#333333",
        bgcolor="black",
        show=False,
        close=False
    )

    # === COLLECT TURN POINTS (only for streets >= 50m) ===
    # 
    # the challenge: we want to place a callout at the START of a street,
    # but we only know the street's total length once we've FINISHED it.
    # so we track the current street as we go, and only commit the callout
    # when we transition to a different street (and the old one was long enough).

    turns = []
    cumulative_dist = 0

    # tracks the street we're currently walking on (None if unnamed)
    current_street = None

    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        edge_data = G[u][v][0]

        # normalize street name (osmnx sometimes returns lists)
        street_name = edge_data.get('name')
        if isinstance(street_name, list):
            street_name = street_name[0] if street_name else None
        if not street_name or (isinstance(street_name, str) and street_name.lower() == 'unknown'):
            street_name = None  # treat as unnamed

        edge_length = edge_data.get('length', 0)

        # what street are we currently tracking?
        current_name = current_street['name'] if current_street else None

        # did the street change?
        if street_name != current_name:
            # FINALIZE the previous street: check if it qualifies for a callout
            if current_street and current_street['length_on_street'] >= 50:
                if current_street['dist_at_turn'] == 0:
                    label = f"Start on {current_street['name']}"
                else:
                    label = f"After {current_street['dist_at_turn']:.0f}m, turn onto \n{current_street['name']}"
                turns.append({
                    'x': current_street['turn_x'],
                    'y': current_street['turn_y'],
                    'label': label
                })

            # START tracking the new street (only if it has a name)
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
                # unnamed road, stop tracking
                current_street = None
        else:
            # same street (or both unnamed), just accumulate distance
            if current_street:
                current_street['length_on_street'] += edge_length

        cumulative_dist += edge_length

    # don't forget the FINAL street (loop ends before we can finalize it)
    if current_street and current_street['length_on_street'] >= 50:
        if current_street['dist_at_turn'] == 0:
            label = f"Start on {current_street['name']}"
        else:
            label = f"After {current_street['dist_at_turn']:.0f}m:\n{current_street['name']}"
        turns.append({
            'x': current_street['turn_x'],
            'y': current_street['turn_y'],
            'label': label
        })

    # === DRAW LIT STREET UNDERLAY (yellow, wider) ===
    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        edge_data = G[u][v][0]
        if not edge_data.get('is_lit', False):
            continue
        if edge_data.get('geometry'):
            xs, ys = edge_data['geometry'].xy
            ax.plot(xs, ys, color="#ebd534", linewidth=8, solid_capstyle='round')
        else:
            u_node, v_node = G.nodes[u], G.nodes[v]
            ax.plot([u_node['x'], v_node['x']], [u_node['y'], v_node['y']],
                    color="#ebd534", linewidth=8, solid_capstyle='round')

    # === DRAW MAIN ROUTE (blue) ===
    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        edge_data = G[u][v][0]
        if edge_data.get('geometry'):
            xs, ys = edge_data['geometry'].xy
            ax.plot(xs, ys, color="#3b82f6", linewidth=4, solid_capstyle='round')
        else:
            u_node, v_node = G.nodes[u], G.nodes[v]
            ax.plot([u_node['x'], v_node['x']], [u_node['y'], v_node['y']],
                    color="#3b82f6", linewidth=4, solid_capstyle='round')

    # === START AND END MARKERS ===
    start_node = G.nodes[path_ids[0]]
    end_node = G.nodes[path_ids[-1]]
    ax.scatter(start_node['x'], start_node['y'], c='#ff4444', s=100, zorder=5)
    ax.scatter(end_node['x'], end_node['y'], c='#44ff44', s=100, zorder=5)

    # === ADD TURN CALLOUTS ===
    for idx, turn in enumerate(turns):
        # 4-step pattern to minimize overlap:
        # 0: short left, 1: long right, 2: long left, 3: short right
        pattern = idx % 4
        if pattern == 0:
            offset_x = -70    # short left
        elif pattern == 1:
            offset_x = 120    # long right
        elif pattern == 2:
            offset_x = -120   # long left
        else:
            offset_x = 70     # short right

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
                linewidth=1.5
            ),
            arrowprops=dict(
                arrowstyle='->',
                color='#3b82f6'
            ),
            zorder=10
        )

    # === "ARRIVE" CALLOUT AT DESTINATION ===
    ax.annotate(
        f"Arrive\n({cumulative_dist:.0f}m total)",
        xy=(end_node['x'], end_node['y']),
        xytext=(0, 60),
        textcoords='offset points',
        fontsize=7,
        color='white',
        ha='center',
        va='center',
        bbox=dict(
            boxstyle='round,pad=0.4',
            facecolor='#2d5a27',
            edgecolor='#44ff44',
            linewidth=1.5
        ),
        arrowprops=dict(
            arrowstyle='->',
            color='#44ff44',
            connectionstyle='arc3,rad=0'
        ),
        zorder=10
    )

    # === LEGEND ===
    from matplotlib.lines import Line2D
    legend_elements = [
        Line2D([0], [0], color='#3b82f6', linewidth=3, label='Route'),
        Line2D([0], [0], color='#ebd534', linewidth=6, label='Lit street'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#ff4444',
               markeredgecolor= '#ffffff', markersize=8, linestyle='None', label='Start'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#44ff44',
               markeredgecolor= '#ffffff', markersize=8, linestyle='None', label='End'),
    ]
    ax.legend(
        handles=legend_elements,
        loc='upper right',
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
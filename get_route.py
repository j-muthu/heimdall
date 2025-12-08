import io
import os
import math
import json
import networkx as nx
import base64
import numpy as np
import osmnx as ox
import matplotlib
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw
from graph_service import find_nearest_node

matplotlib.use('Agg')

# paths for cached base map (generated & stored in static folder)
# use os.path.join because windows uses backslashes
BASE_MAP_PATH = os.path.join('static', 'base_map.png')
EXTENT_PATH = os.path.join('static', 'base_map_extent.json')
BASE_MAP_FIGSIZE = (12, 12)
BASE_MAP_DPI = 150


# generating the base map, which will be overlaid by the route
def generate_base_map(G):
    all_crimes = []
    for u, v, key, data in G.edges(keys=True, data=True):
        crime_count = data.get('total_crime', 0)
        all_crimes.append(crime_count)

    threshold_medium, threshold_high = np.percentile(all_crimes, [90, 97.5])

    # colouring edges/streets for different crime percentiles
    edge_colors = []
    for crime in all_crimes:
        if crime > threshold_high:
            edge_colors.append("#cc3333")
        elif crime > threshold_medium:
            edge_colors.append("#e67300")
        else:
            edge_colors.append("#333333")

    # plotting the map using osmnx
    fig, ax = ox.plot_graph(
        G,
        node_size=0,
        edge_color=edge_colors,
        edge_linewidth=1.5,
        edge_alpha=0.8,
        bgcolor="black",
        show=False,
        close=False,
        figsize=BASE_MAP_FIGSIZE
    )

    # legend
    from matplotlib.lines import Line2D
    legend_elements = [
        Line2D([0], [0], color='#3b82f6', linewidth=3, label='Route'),
        Line2D([0], [0], color='#e67300', linewidth=4, label='Medium crime'),
        Line2D([0], [0], color='#cc3333', linewidth=4, label='High crime'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#3b82f6',
               markeredgecolor='#d3d3d3', markersize=8, linestyle='None', label='Start'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#44ff44',
               markeredgecolor='#d3d3d3', markersize=8, linestyle='None', label='End'),
    ]
    ax.legend(handles=legend_elements, loc='upper left',
              facecolor='#222222', edgecolor='white', labelcolor='white', 
              fontsize=12, handlelength=2.5)

    xlim = ax.get_xlim()
    ylim = ax.get_ylim()

    # remove all margins so pixel mapping is exact
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0)

    # saving as png
    os.makedirs('static', exist_ok=True)
    fig.savefig(BASE_MAP_PATH, format='png', dpi=BASE_MAP_DPI, facecolor='black')
    plt.close(fig)

    img_w = int(BASE_MAP_FIGSIZE[0] * BASE_MAP_DPI)
    img_h = int(BASE_MAP_FIGSIZE[1] * BASE_MAP_DPI)

    # creating dimensions of image so route can be exactly overlaid
    extent = {
        'xlim': list(xlim),
        'ylim': list(ylim),
        'img_width': img_w,
        'img_height': img_h
    }
    with open(EXTENT_PATH, 'w') as f:
        json.dump(extent, f)    # saving dimensions as json in static folder

    print(f"base map saved: {img_w}x{img_h}px")
    return extent


def round_to_nearest_int(value, n):
    if n == 0: 
        return int(value)
    return int(n * math.floor(value / n + 0.5))


# calculates route, returns dictionary with route info
def compute_route(G, start_lat, start_lon, end_lat, end_lon, 
                  safety_slider=0.0, exclusions=None, lighting_mode='ignore'):
    if exclusions is None:
        exclusions = set()

    # defining roads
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

    street_segments = []
    current_name = None
    current_distance = 0

    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]     # this node & following node
        edge_data = G[u][v][0]      # MultiDiGraph (key 0, i.e. ignoring any similar edges for now)

        # Access and collect the street name & length
        edge_name = edge_data.get('name')
        edge_length = edge_data.get('length', 0)
        if isinstance(edge_name, str) and edge_name.strip() and edge_name.lower() != 'unknown':
            normalized = edge_name
        else:
            normalized = None

        if normalized is not None and normalized != current_name:
            # new named street - save previous if exists
            if current_name is not None:
                rounded_distance = max(round_to_nearest_int(current_distance, 10), 5)
                street_segments.append((current_name, rounded_distance))
            current_name = normalized
            current_distance = edge_length
        else:
            current_distance += edge_length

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

        total_dist += edge_length
        rounded_total_dist = max(round_to_nearest_int(total_dist, 50), 25)
        total_time = (total_dist / 1.68) / 60

        crime_breakdown = edge_data.get('crime_breakdown', {})
        if crime_breakdown and isinstance(crime_breakdown, dict):
            edge_risk = sum(count for crime_type, count in crime_breakdown.items() if crime_type not in exclusions)
        else:
            edge_risk = edge_data.get('total_crime', 0)
        filtered_risk += edge_risk

    if current_name is not None:
        rounded_distance = max(round_to_nearest_int(current_distance, 10), 5)
        street_segments.append((current_name, rounded_distance))

    return {
        "path_ids": path_ids,
        "path_coords": path_coords,
        "total_dist": rounded_total_dist,
        "filtered_risk": filtered_risk,
        "street_names": [s[0] for s in street_segments],
        "street_distances": [s[1] for s in street_segments],
        "total_time": total_time,
        "error": None

    }


# rendering the route over the base map
def render_route_image(G, path_ids, exclusions=None):
    if exclusions is None:
        exclusions = set()

    # loading in base image (png) and its dimensions (json)
    base_img = Image.open(BASE_MAP_PATH).copy()
    with open(EXTENT_PATH) as f:
        extent = json.load(f) 

    img_w = extent['img_width']
    img_h = extent['img_height']
    xmin, xmax = extent['xlim']
    ymin, ymax = extent['ylim']

    # converting the lat & lon of route edges to exact pixel coordinates
    def geo_to_px(lon, lat):
        px = (lon - xmin) / (xmax - xmin) * img_w
        py = img_h - (lat - ymin) / (ymax - ymin) * img_h
        return (int(px), int(py))

    # drawing interface to draw over the base image
    draw = ImageDraw.Draw(base_img)

    # collect route pixels
    route_pixels = []
    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        edge_data = G[u][v][0]

        if edge_data.get('geometry'):
            for coord in edge_data['geometry'].coords:
                route_pixels.append(geo_to_px(coord[0], coord[1]))
        else:
            route_pixels.append(geo_to_px(G.nodes[u]['x'], G.nodes[u]['y']))
            route_pixels.append(geo_to_px(G.nodes[v]['x'], G.nodes[v]['y']))

    # draw route
    if len(route_pixels) > 1:
        draw.line(route_pixels, fill='#3b82f6', width=5)

    # markers for start & end nodes
    r = 12
    start_px = geo_to_px(G.nodes[path_ids[0]]['x'], G.nodes[path_ids[0]]['y'])
    end_px = geo_to_px(G.nodes[path_ids[-1]]['x'], G.nodes[path_ids[-1]]['y'])

    draw.ellipse([start_px[0] - r, start_px[1] - r, start_px[0] + r, start_px[1] + r],
                 fill='#3b82f6', outline='#d3d3d3', width=2)
    draw.ellipse([end_px[0] - r, end_px[1] - r, end_px[0] + r, end_px[1] + r],
                 fill='#44ff44', outline='#d3d3d3', width=2)

    # saving image as base64 string
    # directly embeds the image in html without the need for a separate get request
    # (the browser decodes it)
    buf = io.BytesIO()
    base_img.save(buf, format='PNG')
    buf.seek(0)

    return base64.b64encode(buf.read()).decode('utf-8')

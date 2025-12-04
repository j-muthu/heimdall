from flask import Flask, render_template, request, redirect, url_for, jsonify
import requests
import networkx as nx
from graph_service import get_graph, find_nearest_node
import time


app = Flask(__name__)

# Preloading graph on startup (because SQL struggles with network)
try:
    G = get_graph()
    print("Graph loaded successfully.")
except Exception as e:
    print(f"Graph load failed: {e}")
    G = None


"""
INFORMATION FOR WHOEVER DOES THE FRONT END:
Since we use nominatim for the search of a location (see app.get('/api/search'))
and they have a hard limit at 1 request per second, we need to make sure this is
followed in order to not get blocked.

One idea would be to always already query the location, when a user has stopped typing for a while
or when he left the textbox. That way, we can query start and origin separately, without
any sort of delay and without breaking the limits of the Nominatim API.
"""


@app.get("/")
def heimdall_home():
    # check if we have query params from a redirect
    if request.args:
        start_lat = request.args.get('start_lat')
        start_lon = request.args.get('start_lon')
        end_lat = request.args.get('end_lat')
        end_lon = request.args.get('end_lon')
        start_address = request.args.get('start_address')
        end_address = request.args.get('end_address')

        # do your route calculation here
        # route_data = lat_lon_req(start_lat, start_lon, end_lat, end_lon)

        contents = {
            "title": f"{start_address} to {end_address}",
            "h1": f"Here's a safe route from {start_address} to {end_address}",
            "route_image": """/static/route_check.png""",  # map gen in check_db
            # change the image to render how well lit it is (glow for light)
            "form_entry": """Want to plan another route?
            Enter the latitude and longitude of
            your next start and end destination"""
            # add your route data to contents
        }
    else:
        contents = {
            "title": "Heimdall",
            "h1": "Heimdall, the Safe Route Planner",
            "h2": "We'll get you from A to B, safely",
            "intro": """Heimdall plans routes that avoid crime hotspots,
            giving you peace of mind on your journey.""",
            "form_entry": """Enter your start and end destination"""
        }

    return render_template("index.html", **contents)


@app.post("/")
def route_plotter():
    start_address = request.form.get('start_loc')
    end_address = request.form.get('end_loc')

    try: 
        resp = requests.get(
            url_for('search_location', q=start_address, _external=True)
        )
        search_results = resp.json()
        if not search_results or len(search_results) == 0:
            return "Start location not found", 400

        start_lat = float(search_results[0]['lat'])
        start_lon = float(search_results[0]['lon'])
    except Exception as e:
        return f"Error looking up start location: {e}", 500

    time.sleep(1)

    try: 
        resp = requests.get(
            url_for('search_location', q=end_address, _external=True)
        )
        search_results = resp.json()
        if not search_results or len(search_results) == 0:
            return "End location not found", 400

        end_lat = float(search_results[0]['lat'])
        end_lon = float(search_results[0]['lon'])
    except Exception as e:
        return f"Error looking up end location: {e}", 500    

    # start_lat = request.form.get('start_lat')
    # start_lon = request.form.get('start_lon')
    # end_lat = request.form.get('end_lat')
    # end_lon = request.form.get('end_lon')

    # redirect to GET with query params
    return redirect(url_for('heimdall_home',
                            start_address=start_address,
                            end_address=end_address,
                            start_lat=start_lat,
                            start_lon=start_lon,
                            end_lat=end_lat,
                            end_lon=end_lon))

# =======
# Backend
# =======


@app.get('/api/search')
def search_location():
    """
    Proxy for Nominatim.
    Usage: GET /api/search?q=Imperial_College
    """
    query = request.args.get('q', '')
    if not query:
        return jsonify({"error": "No query provided"}), 400

    # Header is requested by the Nominatim API, or they will block us
    headers = {"User-Agent": "Heimdall_Student_Project/1.0 (finn.lehmann@imperial.ac.uk)"}
    # South Kensington Bounding Box
    viewbox = "-0.2,51.51,-0.15,51.48"

    try:
        url = f"https://nominatim.openstreetmaps.org/search?q={query}&format=json&limit=5&viewbox={viewbox}&bounded=1"  # noqa: E501
        resp = requests.get(url, headers=headers, timeout=5)

        # We forward the Nominatim response directly to our frontend.
        return jsonify(resp.json())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.post('/api/route')
def get_route():
    """
    Calculates route.
    Usage: POST /api/route
    Body: {
        "start": {"lat": 51.x, "lon": -0.1},
        "end": {"lat": 51.y, "lon": -0.1},
        "safety": 0.5,
        "exclude": ["burglary", "shoplifting"]
    }
    """

    # Deserializes the incoming HTTP request.
    # We are using .json instead of .args since we have dicts/list nested inside the request.
    data = request.json

    # Validation of the data
    if not data or 'start' not in data or 'end' not in data:
        return jsonify({"error": "Missing start/end coordinates"}), 400

    if not G:
        return jsonify({"error": "Graph not loaded"}), 500

    start_lat = data['start'].get('lat')
    start_lon = data['start'].get('lon')
    end_lat = data['end'].get('lat')
    end_lon = data['end'].get('lon')

    safety_slider = float(data.get('safety', 0.0))  # default value of 0
    exclusions = set(data.get('exclude', []))  # default empty list

    # Get lighting preference (default ignore)
    # Options: 'ignore', 'prefer', 'strict'
    lighting_mode = data.get('lighting', 'ignore')

    # Defining Road Hierarchies
    BUSY_ROADS = {
        'primary',
        'primary_link',
        'secondary',
        'secondary_link',
        'tertiary',
        'tertiary_link'
    }
    VULNERABLE_ROADS = {
        'footway',
        'service',
        'path',
        'track',
        'cycleway',
        'steps',
        'pedestrian'
    }

    # Snapping to closest nodes.
    try:
        start_node = find_nearest_node(G, start_lon, start_lat)
        end_node = find_nearest_node(G, end_lon, end_lat)
    except Exception as e:
        return jsonify({"error": f"Snapping failed: {str(e)}"}), 400

    # Calculate cost for the path, depending on crime and crime sensitivity
    def safety_cost(start, end, edge):
        # Unwrap multigraph first, otherwise we get length 1 everywhere!
        edge_data = edge
        # Checking, whether we get handed the attributes, if not we need to access them first.
        if 'length' not in edge and 0 in edge:
            edge_data = edge[0]

        length = edge_data.get('length', 1.0)

        # GET CRIME COUNT BASED ON FILTERS:
        crime_breakdown = edge_data.get('crime_breakdown', {})
        relevant_crime_count = 0

        if crime_breakdown and isinstance(crime_breakdown, dict) and len(crime_breakdown) > 0:
            relevant_crime_count = sum(
                count for crime_type,
                count in crime_breakdown.items()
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

    # Path finding using Dijkstra
    try:
        path_ids = nx.dijkstra_path(G, source=start_node, target=end_node, weight=safety_cost)

        path_coords = []
        total_dist = 0
        filtered_risk = 0

        for i in range(len(path_ids) - 1):
            u = path_ids[i]  # this node
            v = path_ids[i + 1]  # following node
            edge_data = G[u][v][0]  # MultiDiGraph (key 0, i.e. ignoring any similar edges for now)

            # Geometry (non straight) or straight line
            if edge_data.get('geometry'):
                # Edge is not straight, we use shapely
                # Shapely coords are (x,y), i.e., (lon, lat). GeoJSON expects lon, lat.
                path_coords.extend(list(edge_data['geometry'].coords))
            else:
                # Line is straight, so we need to give it a fake path geom
                u_d = G.nodes[u]
                v_d = G.nodes[v]
                path_coords.append([u_d['x'], u_d['y']])
                path_coords.append([v_d['x'], v_d['y']])

            total_dist += edge_data.get('length', 0)

            crime_breakdown = edge_data.get('crime_breakdown', {})
            edge_risk = 0
            if crime_breakdown and isinstance(crime_breakdown, dict):
                edge_risk = sum(
                    count for crime_type,
                    count in crime_breakdown.items()
                    if crime_type not in exclusions
                )
            else:
                edge_risk = edge_data.get('total_crime', 0)
            filtered_risk += edge_risk

        # Return GeoJSON (Contract)
        return jsonify({
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": path_coords,
            },
            "properties": {
                "risk_score": filtered_risk,
                "length_meters": round(total_dist, 2),
                "safety_setting": safety_slider,
                "excluded_crimes": list(exclusions),
                "lighting_preference": lighting_mode
            }
        })

    except nx.NetworkXNoPath:
        return jsonify({"error": "No path found"}), 404
    except Exception as e:
        return jsonify({"error": f"Routing error: {str(e)}"}), 500


# Health check for Tsuru
# Apparently Tsuru pings the website every few seconds to check whether it is alive.
# To have it not ping a complicated home page, we just provide this empty health chec
@app.route('/health')
def health_check():
    return "OK", 200

if __name__ == "__main__":
    app.run(debug=True, threaded=True)

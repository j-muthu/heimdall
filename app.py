from flask import Flask, render_template, request, redirect, url_for, jsonify
import requests
from graph_service import get_graph


app = Flask(__name__)


# Preloading graph on startup (because SQL struggles with network)
try:
    G = get_graph()
    print("Graph loaded successfully.")
except Exception as e:
    print(f"Graph load failed: {e}")
    G = None


@app.get("/")
def heimdall_home():
    # check if we have query params from a redirect
    if request.args:
        start_lat = request.args.get('start_lat')
        start_lon = request.args.get('start_lon')
        end_lat = request.args.get('end_lat')
        end_lon = request.args.get('end_lon')

        # do your route calculation here
        # route_data = lat_lon_req(start_lat, start_lon, end_lat, end_lon)

        contents = {
            "title": """({start_lat}, {start_lon}) to
            ({end_lat}, {end_lon})""",
            "h1": """Here's a safe route from ({start_lat}, {start_lon}) to
            ({end_lat}, {end_lon})""",
            "route_image": """/static/route_check.png""",
            # change the image to render how well lit it is (glow for light)
            "form_entry": """Want to plan another route?
            Enter the latitude and longitude of
            your new start point and destination:"""
            # add your route data to contents
        }
    else:
        contents = {
            "title": "Heimdall | Safe Route Planner",
            "h1": "We'll get you from A to B, <b>safely</b>",
            "intro": """Heimdall plans routes that avoid crime hotspots,
            giving you peace of mind on your journey.""",
            "form_entry": """Enter the latitude and longitude of
            your start point and your destination:"""
        }

    return render_template("index.html", **contents)


@app.post("/")
def route_plotter():
    start_lat = request.form.get('start_lat')
    start_lon = request.form.get('start_lon')
    end_lat = request.form.get('end_lat')
    end_lon = request.form.get('end_lon')

    # redirect to GET with query params
    return redirect(url_for('heimdall_home',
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

    start = data['start']
    end = data['end']
    safety = data.get('safety', 0.0)  # default value of 0
    exclusions = data.get('exclude', [])  # default empty list

    # Logic (needs to be reworked to be proper)
    # TODO: Dijkstra using G and 'exclusions'

    path = [
        [start['lon'], start['lat']],
        [end['lon'], end['lat']]
    ]

    # Return GeoJSON (Contract)
    return jsonify({
        "type": "Feature",
        "geometry": {
            "type": "LineString",
            "coordinates": path
        },
        "properties": {
            "risk_score": 0,
            "safety_settings": safety,
            "excluded_crimes": exclusions
        }
    })


# Health check for Tsuru
# Apparently tsuru pings the website every few seconds to check whether it is alive.
# To have it not ping a complicated home page, we just provide this empty health chec
@app.route('/health')
def health_check():
    return "OK", 200

# should we provide a __main__ block to enable debugging?

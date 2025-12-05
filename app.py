from flask import Flask, render_template, request, redirect, url_for, jsonify
import time
import requests
from graph_service import get_graph
from get_route import compute_route, render_route_image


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


def geocode_location(query):
    """
    Proxy for Nominatim.
    Usage: GET /api/search?q=Imperial_College
    """
    if not query:
        return None, None

    # Header is requested by the Nominatim API, or they will block us
    headers = {"User-Agent": "Heimdall_Student_Project/1.0 (finn.lehmann@imperial.ac.uk)"}
    # South Kensington Bounding Box
    viewbox = "-0.2,51.51,-0.15,51.48"

    url = f"https://nominatim.openstreetmaps.org/search?q={query}&format=json&limit=5&viewbox={viewbox}&bounded=1"  # noqa: E501

    try:
        resp = requests.get(url, headers=headers, timeout=5)
        results = resp.json()
        if results:
            return float(results[0]['lat']), float(results[0]['lon'])
    except Exception:
        pass

    return None, None


@app.get("/")
def heimdall_home():
    # shows homepage, or computes the route and renders the map
    error = request.args.get("error")
    if error:
        error_messages = {
            'geocode_failed': "Couldn't find one or both locations. Try being more specific.",
            'graph_not_loaded': "Server error: road network not loaded.",
            'no_path': "No path found between those locations."
        }
        return render_template("index.html",
                               title="Heimdall",
                               h1="Heimdall",
                               error=error_messages.get(error, "Something went wrong."),
                               form_entry="Try again:")

    start_lat = request.args.get('start_lat', type=float)

    if start_lat is not None:
        # we have coordinates - compute the route now
        start_lon = request.args.get('start_lon', type=float)
        end_lat = request.args.get('end_lat', type=float)
        end_lon = request.args.get('end_lon', type=float)
        start_loc = request.args.get('start_loc', '')
        end_loc = request.args.get('end_loc', '')

        # parse preferences back out
        lighting_mode = request.args.get('lighting', 'prefer')
        safety_slider = request.args.get('safety', default=0.9, type=float)

        # parse exclusions back from comma-separated string
        exclude_str = request.args.get('exclude', '')
        exclusions = set(exclude_str.split(',')) if exclude_str else set()

        if not G:
            return render_template("index.html",
                                   title="Heimdall", h1="Error",
                                   error="Graph not loaded", form_entry="Try again:")

        # compute route
        result = compute_route(G, start_lat, start_lon, end_lat, end_lon,
                               safety_slider, exclusions, lighting_mode)

        if result.get("error"):
            return render_template("index.html",
                                   title="Heimdall", h1="Routing Error",
                                   error=result["error"], form_entry="Try again:")

        contents = {
            "title": f"{start_loc.title()} → {end_loc.title()}",
            "h1": f"Safe route from {start_loc.title()} to {end_loc.title()}",
            "show_route": True,
            "distance": f"{result['total_dist']:.0f}",
            "street_names": result["street_names"],
            "time": f"{result['total_time']:.0f}",
            "current_args": request.args
        }
    else:
        # no params - show fresh homepage
        contents = {
            "title": "Heimdall",
            "h1": "Heimdall, the Safe Route Planner",
            "h2": "We'll get you from A to B, safely",
            "intro": """Heimdall plans routes that avoid crime hotspots,
            giving you peace of mind on your journey.""",
            "form_entry": """Enter your start and end destination""",
            "show_route": False
        }

    return render_template("index.html", **contents)


@app.post("/")
def route_plotter():
    # user input
    start_loc = request.form.get('start_loc')
    end_loc = request.form.get('end_loc')
    lit_pref = request.form.get('lit_streets', 'prefer')
    safety_slider = float(request.form.get('slider_value', 9)) / 10
    crime_types = request.form.getlist('crime_type')

    start_lat, start_lon = geocode_location(start_loc)
    time.sleep(1)  # nominatim rate limit
    end_lat, end_lon = geocode_location(end_loc)

    if start_lat is None or end_lat is None:
        return redirect(url_for("heimdall_home", error="geocode_failed"))

    # redirect to GET with query params
    return redirect(url_for('heimdall_home',
                            start_loc=start_loc,
                            end_loc=end_loc,
                            start_lat=start_lat,
                            start_lon=start_lon,
                            end_lat=end_lat,
                            end_lon=end_lon,
                            lighting=lit_pref,
                            safety=safety_slider,
                            exclude=",".join(crime_types) if crime_types else ""))


@app.get("/route-image.png")
def route_image_endpoint():
    # 1. Get all the same parameters again
    start_lat = request.args.get('start_lat', type=float)
    start_lon = request.args.get('start_lon', type=float)
    end_lat = request.args.get('end_lat', type=float)
    end_lon = request.args.get('end_lon', type=float)
    safety_slider = request.args.get('safety', default=0.9, type=float)
    lighting_mode = request.args.get('lighting', 'prefer')
    exclude_str = request.args.get('exclude', '')
    exclusions = set(exclude_str.split(',')) if exclude_str else set()

    # 2. Re-compute the route (We need the path_ids to draw it)
    if not G or start_lat is None:
        return "Error", 400

    result = compute_route(G, start_lat, start_lon, end_lat, end_lon,
                           safety_slider, exclusions, lighting_mode)
    
    if result.get("error"):
        return "Route not found", 404

    # 3. Return the send_file response from your updated function
    return render_route_image(G, result["path_ids"], exclusions)


# api endpoint
@app.post('/api/route')
def get_route():
    data = request.json
    if not data or 'start' not in data or 'end' not in data:
        return jsonify({"error": "Missing start/end coordinates"}), 400
    if not G:
        return jsonify({"error": "Graph not loaded"}), 500

    start_lat = data['start'].get('lat')
    start_lon = data['start'].get('lon')
    end_lat = data['end'].get('lat')
    end_lon = data['end'].get('lon')
    safety_slider = float(data.get('safety', 0.0))
    exclusions = set(data.get('exclude', []))
    lighting_mode = data.get('lighting', 'ignore')

    result = compute_route(G, start_lat, start_lon, end_lat, end_lon, safety_slider, exclusions, lighting_mode)

    if result.get("error"):
        status = 404 if "No path" in result["error"] else 400
        return jsonify({"error": result["error"]}), status

    return jsonify({
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": result["path_coords"]},
        "properties": {
            "length_meters": round(result["total_dist"], 2),
            "time_minutes": round(result["total_time"], 0),
            "safety_setting": safety_slider,
            "excluded_crimes": list(exclusions),
            "lighting_preference": lighting_mode,
            "street_names": result["street_names"]
        }
    })


# Health check for Tsuru
# Apparently Tsuru pings the website every few seconds to check whether it is alive.
# To have it not ping a complicated home page, we just provide this empty health chec
@app.route('/health')
def health_check():
    return "OK", 200

if __name__ == "__main__":
    app.run(debug=True, threaded=True)

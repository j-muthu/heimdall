from flask import Flask, render_template, request, redirect, url_for
app = Flask(__name__)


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
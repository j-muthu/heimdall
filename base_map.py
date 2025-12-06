import io
import base64
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from PIL import Image, ImageDraw
from math import cos, radians

_CACHE = {
    'base_image': None,   # PIL Image
    'bounds': None,       # (xmin, xmax, ymin, ymax)
}


def initialize_base_map(G, dpi=150):
    """
    render the crime-colored street map once. call at startup.
    stores the image + coordinate bounds for later overlays.
    """
    global _CACHE

    # compute crime per edge
    all_crimes = []
    edges_data = []

    for u, v, key, data in G.edges(keys=True, data=True):
        crime_breakdown = data.get('crime_breakdown', {})
        if crime_breakdown and isinstance(crime_breakdown, dict):
            crime_count = sum(crime_breakdown.values())
        else:
            crime_count = data.get('total_crime', 0)
        all_crimes.append(crime_count)

        # edge geometry
        if data.get('geometry'):
            coords = list(data['geometry'].coords)
        else:
            coords = [(G.nodes[u]['x'], G.nodes[u]['y']),
                      (G.nodes[v]['x'], G.nodes[v]['y'])]
        edges_data.append({'coords': coords, 'crime': crime_count})

    thresh_med, thresh_high = np.percentile(all_crimes, [90, 97.5])

    # bounds with padding
    all_x = [G.nodes[n]['x'] for n in G.nodes()]
    all_y = [G.nodes[n]['y'] for n in G.nodes()]
    xmin, xmax = min(all_x), max(all_x)
    ymin, ymax = min(all_y), max(all_y)
    xpad = (xmax - xmin) * 0.02
    ypad = (ymax - ymin) * 0.02
    xmin, xmax = xmin - xpad, xmax + xpad
    ymin, ymax = ymin - ypad, ymax + ypad

    # correct for latitude: 1° lon is narrower than 1° lat
    center_lat = (ymin + ymax) / 2
    lon_scale = cos(radians(center_lat))  # ~0.62 at london

    # actual dimensions in "equirectangular" units
    width_corrected = (xmax - xmin) * lon_scale
    height = ymax - ymin

    # size figure to match true aspect
    base_size = 10
    aspect = width_corrected / height
    if aspect > 1:
        figsize = (base_size, base_size / aspect)
    else:
        figsize = (base_size * aspect, base_size)

    fig, ax = plt.subplots(figsize=figsize, dpi=dpi)

    fig, ax = plt.subplots(figsize=figsize, dpi=dpi)
    ax.set_facecolor('black')
    fig.patch.set_facecolor('black')

    # draw edges
    for ed in edges_data:
        if ed['crime'] > thresh_high:
            color = '#cc3333'
        elif ed['crime'] > thresh_med:
            color = '#e67300'
        else:
            color = '#333333'
        xs = [c[0] for c in ed['coords']]
        ys = [c[1] for c in ed['coords']]
        ax.plot(xs, ys, color=color, linewidth=1.5, alpha=0.8, solid_capstyle='round')

    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect(1 / lon_scale)
    ax.axis('off')
    plt.subplots_adjust(left=0, right=1, top=1, bottom=0)

    # legend (baked into base)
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

    # save to buffer
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=dpi, facecolor='black', pad_inches=0)
    buf.seek(0)
    plt.close(fig)

    # store the scale factor for the overlay function
    _CACHE['lon_scale'] = lon_scale

    _CACHE['base_image'] = Image.open(buf).copy()
    _CACHE['bounds'] = (xmin, xmax, ymin, ymax)
    print(f"base map cached: {_CACHE['base_image'].size[0]}x{_CACHE['base_image'].size[1]}px")


def render_route_overlay(G, path_ids):
    """
    overlay route on cached base. returns base64 png.
    ~10-50ms vs ~500-2000ms for full matplotlib render.
    """
    if _CACHE['base_image'] is None:
        raise RuntimeError("base map not initialized")

    img = _CACHE['base_image'].copy()
    draw = ImageDraw.Draw(img)
    xmin, xmax, ymin, ymax = _CACHE['bounds']
    w, h = img.size

    def to_px(lon, lat):
        px = (lon - xmin) / (xmax - xmin) * w
        py = (ymax - lat) / (ymax - ymin) * h
        return int(px), int(py)

    # build route polyline
    route_px = []
    for i in range(len(path_ids) - 1):
        u, v = path_ids[i], path_ids[i + 1]
        edge = G[u][v][0]
        if edge.get('geometry'):
            for c in edge['geometry'].coords:
                route_px.append(to_px(c[0], c[1]))
        else:
            route_px.append(to_px(G.nodes[u]['x'], G.nodes[u]['y']))
            route_px.append(to_px(G.nodes[v]['x'], G.nodes[v]['y']))

    # draw route
    if len(route_px) >= 2:
        draw.line(route_px, fill='#3b82f6', width=4)

    # start/end markers
    r = 8
    start = to_px(G.nodes[path_ids[0]]['x'], G.nodes[path_ids[0]]['y'])
    end = to_px(G.nodes[path_ids[-1]]['x'], G.nodes[path_ids[-1]]['y'])
    draw.ellipse([start[0]-r, start[1]-r, start[0]+r, start[1]+r],
                 fill='#3b82f6', outline='#d3d3d3', width=2)
    draw.ellipse([end[0]-r, end[1]-r, end[0]+r, end[1]+r],
                 fill='#44ff44', outline='#d3d3d3', width=2)

    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return base64.b64encode(buf.read()).decode('utf-8')
import osmnx as ox
import pandas as pd
import requests

# Get the Street Graph (Kensington area)
G = ox.graph_from_point((51.49, -0.17), dist=1000, network_type='walk')

# Get Crime Data (Police API)
# The API returns a list of crimes with lat/lon
police_url = "https://data.police.uk/api/crimes-street/all-crime?lat=51.49&lng=-0.17"
crimes = requests.get(police_url).json() 
# Convert to DataFrame for easier math
crime_df = pd.DataFrame(crimes)

# Map Crimes to Nodes (Spatial join)
crime_lats = crime_df['location'].apply(lambda x: x['latitude']).astype(float)
crime_lons = crime_df['location'].apply(lambda x: x['longitude']).astype(float)

# Find nearest node ID for every crime
nearest_nodes = ox.distance.nearest_nodes(G, crime_lons, crime_lats)

# Count how many crimes are at each node
crime_counts = pd.Series(nearest_nodes).value_counts()

# Add this data to the Graph Edges
for u, v, k, data in G.edges(keys=True, data=True):
    # If the start node (u) or end node (v) has crime, add it to the edge
    node_crime = crime_counts.get(u, 0) + crime_counts.get(v, 0)
    data['crime_count'] = node_crime

#### ---- To check data while we do not have a database to put it into ---- ####
# Convert graph to geopandas dataframes so that we can check the data
gdf_nodes, gdf_edges = ox.graph_to_gdfs(G)

# Check the structure
print("Columns in the data:", gdf_edges.columns)

# THE CRITICAL CHECK: Do we have any crime?
# If this prints only 0, the spatial join failed.
print("\nCrime Count Distribution:")
print(gdf_edges['crime_count'].value_counts().head())

# Look at the most dangerous streets
# This helps us spot outliers (e.g., if one street has 5000 crimes, something is wrong)
print("\nTop 20 Riskiest Streets:")
print(gdf_edges.sort_values(by='crime_count', ascending=False)[['name', 'length', 'crime_count']].head(20))

# Define a color list based on crime count
# This creates a list of colors for every edge in the same order as G.edges()
edge_colors = []
for u, v, data in G.edges(data=True):
    c = data.get('crime_count', 0)
    if c == 0:
        edge_colors.append('#333333') # Grey for safe
    elif c < 5:
        edge_colors.append('#ffcc00') # Yellow for low risk
    else:
        edge_colors.append('#ff0000') # Red for high risk

# Plot it interactively in your IDE or save to PNG
ox.plot_graph(G, edge_color=edge_colors, node_size=0, bgcolor='k', save=True, filepath='risk_map_check.png')
# test_heimdall.py

import pytest
import networkx as nx
from unittest.mock import patch, MagicMock
from collections import Counter

# we'll need to mock the database before importing modules that use it
@pytest.fixture(autouse=True)
def mock_db():
    """mock the database engine so imports don't fail"""
    with patch('database.engine', MagicMock()):
        yield


class TestRoundToNearestInt:
    """testing the rounding utility"""
    
    def test_round_to_zero_interval(self):
        from get_route import round_to_nearest_int
        assert round_to_nearest_int(7.3, 0) == 7
        assert round_to_nearest_int(7.9, 0) == 7
    
    def test_round_to_ten(self):
        from get_route import round_to_nearest_int
        assert round_to_nearest_int(14, 10) == 10
        assert round_to_nearest_int(15, 10) == 20
        assert round_to_nearest_int(16, 10) == 20
    
    def test_round_to_fifty(self):
        from get_route import round_to_nearest_int
        assert round_to_nearest_int(124, 50) == 100
        assert round_to_nearest_int(125, 50) == 150


class TestExtractHighwayInfo:
    """testing OSM data extraction"""
    
    def test_simple_highway(self):
        from data_pipeline import extract_highway_info
        data = {"highway": "residential", "lit": "yes"}
        highway, is_lit = extract_highway_info(data)
        assert highway == "residential"
        assert is_lit is True
    
    def test_highway_list_takes_first(self):
        from data_pipeline import extract_highway_info
        data = {"highway": ["primary", "secondary"]}
        highway, is_lit = extract_highway_info(data)
        assert highway == "primary"
        assert is_lit is False
    
    def test_unlit_by_default(self):
        from data_pipeline import extract_highway_info
        data = {"highway": "footway"}
        _, is_lit = extract_highway_info(data)
        assert is_lit is False
    
    def test_lit_no_means_false(self):
        from data_pipeline import extract_highway_info
        data = {"highway": "path", "lit": "no"}
        _, is_lit = extract_highway_info(data)
        assert is_lit is False


@pytest.fixture
def simple_graph():
    """
    a minimal test graph:
    
    (1) --100m-- (2) --100m-- (3)
         safe          risky
    """
    G = nx.MultiDiGraph()
    G.graph["crs"] = "EPSG:4326"
    
    # nodes with coords
    G.add_node(1, x=-0.18, y=51.49)
    G.add_node(2, x=-0.17, y=51.49)
    G.add_node(3, x=-0.16, y=51.49)
    
    # safe edge: 1 -> 2
    G.add_edge(1, 2, key=0, 
               length=100.0, 
               total_crime=0,
               crime_breakdown={},
               highway_type="residential",
               is_lit=True,
               name="Safe Street")
    
    # risky edge: 2 -> 3
    G.add_edge(2, 3, key=0,
               length=100.0,
               total_crime=10,
               crime_breakdown={"theft": 5, "robbery": 5},
               highway_type="footway",
               is_lit=False,
               name="Danger Alley")
    
    return G


@pytest.fixture
def forked_graph():
    """
    graph with two paths from 1 to 3:
    
         (2) - safe, long
        /   \\
      (1)   (3)
        \   /
         (4) - dangerous, short
    """
    G = nx.MultiDiGraph()
    G.graph["crs"] = "EPSG:4326"
    
    G.add_node(1, x=-0.18, y=51.49)
    G.add_node(2, x=-0.17, y=51.50)  # north route
    G.add_node(3, x=-0.16, y=51.49)
    G.add_node(4, x=-0.17, y=51.48)  # south route
    
    # north route: safe but longer (300m total)
    G.add_edge(1, 2, key=0, length=150.0, total_crime=0,
               crime_breakdown={}, highway_type="primary",
               is_lit=True, name="Main Road N")
    G.add_edge(2, 3, key=0, length=150.0, total_crime=0,
               crime_breakdown={}, highway_type="primary",
               is_lit=True, name="Main Road E")
    
    # south route: dangerous but shorter (200m total)
    G.add_edge(1, 4, key=0, length=100.0, total_crime=20,
               crime_breakdown={"robbery": 20}, highway_type="footway",
               is_lit=False, name="Dark Alley W")
    G.add_edge(4, 3, key=0, length=100.0, total_crime=20,
               crime_breakdown={"robbery": 20}, highway_type="footway",
               is_lit=False, name="Dark Alley E")
    
    return G


class TestComputeRoute:
    """core routing algorithm tests"""
    
    def test_finds_path(self, simple_graph):
        from get_route import compute_route
        
        # mock find_nearest_node to return exact nodes
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(simple_graph, 51.49, -0.18, 51.49, -0.16)
        
        assert result["error"] is None
        assert result["path_ids"] == [1, 2, 3]
    
    def test_safety_slider_zero_takes_shortest(self, forked_graph):
        """with safety=0, should take the shorter dangerous route"""
        from get_route import compute_route
        
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(forked_graph, 0, 0, 0, 0, 
                                   safety_slider=0.0, lighting_mode='ignore')
        
        # shorter route goes through node 4
        assert 4 in result["path_ids"]
        assert 2 not in result["path_ids"]
    
    def test_safety_slider_high_avoids_crime(self, forked_graph):
        """with high safety, should take the longer safe route"""
        from get_route import compute_route
        
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(forked_graph, 0, 0, 0, 0,
                                   safety_slider=1.0, lighting_mode='ignore')
        
        # safe route goes through node 2
        assert 2 in result["path_ids"]
        assert 4 not in result["path_ids"]
    
    def test_strict_lighting_avoids_unlit(self, forked_graph):
        """strict lighting mode should avoid unlit streets entirely"""
        from get_route import compute_route
        
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(forked_graph, 0, 0, 0, 0,
                                   safety_slider=0.0, lighting_mode='strict')
        
        # unlit route through 4 should be avoided
        assert 2 in result["path_ids"]
    
    def test_exclusions_filter_crime_types(self, forked_graph):
        """excluding a crime type should reduce its penalty"""
        from get_route import compute_route
        
        # without exclusions, high safety avoids robbery
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result_no_exclude = compute_route(forked_graph, 0, 0, 0, 0,
                                              safety_slider=1.0,
                                              exclusions=set(),
                                              lighting_mode='ignore')
        
        # with robbery excluded, the "dangerous" path has no relevant crime
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result_exclude = compute_route(forked_graph, 0, 0, 0, 0,
                                           safety_slider=1.0,
                                           exclusions={'robbery'},
                                           lighting_mode='ignore')
        
        # without exclusion: takes safe route
        assert 2 in result_no_exclude["path_ids"]
        # with exclusion: takes shorter route (crime is "invisible")
        assert 4 in result_exclude["path_ids"]
    
    def test_no_path_returns_error(self):
        """disconnected graph should return error"""
        from get_route import compute_route
        
        G = nx.MultiDiGraph()
        G.graph["crs"] = "EPSG:4326"
        G.add_node(1, x=0, y=0)
        G.add_node(2, x=1, y=1)
        # no edges - nodes are disconnected
        
        with patch('get_route.find_nearest_node', side_effect=[1, 2]):
            result = compute_route(G, 0, 0, 1, 1)
        
        assert result["error"] is not None
        assert "No path" in result["error"]
    
    def test_returns_street_names(self, simple_graph):
        from get_route import compute_route
        
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(simple_graph, 0, 0, 0, 0)
        
        assert "Safe Street" in result["street_names"]
        assert "Danger Alley" in result["street_names"]


class TestFlaskRoutes:
    """testing the flask endpoints"""
    
    @pytest.fixture
    def client(self):
        from app import app
        app.config['TESTING'] = True
        with app.test_client() as client:
            yield client
    
    def test_health_check(self, client):
        response = client.get('/health')
        assert response.status_code == 200
        assert response.data == b"OK"
    
    def test_home_page_loads(self, client):
        with patch('app.get_loaded_graph', return_value=MagicMock()):
            response = client.get('/')
        assert response.status_code == 200
        assert b"Heimdall" in response.data
    
    def test_geocode_error_shows_message(self, client):
        with patch('app.get_loaded_graph', return_value=MagicMock()):
            response = client.get('/?error=geocode_failed')
        assert response.status_code == 200
        assert b"find one or both locations" in response.data


class TestGeocoding:
    """testing the nominatim proxy"""
    
    def test_empty_query_returns_none(self):
        from app import geocode_location
        lat, lon = geocode_location("")
        assert lat is None
        assert lon is None
    
    def test_successful_geocode(self):
        from app import geocode_location
        
        mock_response = MagicMock()
        mock_response.json.return_value = [{"lat": "51.5", "lon": "-0.18"}]
        
        with patch('app.requests.get', return_value=mock_response):
            lat, lon = geocode_location("Imperial College")
        
        assert lat == 51.5
        assert lon == -0.18
    
    def test_failed_geocode_returns_none(self):
        from app import geocode_location
        
        with patch('app.requests.get', side_effect=Exception("network error")):
            lat, lon = geocode_location("Nowhere")
        
        assert lat is None
        assert lon is None


class TestGraphService:
    """testing graph loading utilities"""
    
    def test_find_nearest_node(self, simple_graph):
        from graph_service import find_nearest_node
        
        # node 1 is at (-0.18, 51.49)
        nearest = find_nearest_node(simple_graph, -0.18, 51.49)
        assert nearest == 1
        
        # node 3 is at (-0.16, 51.49)
        nearest = find_nearest_node(simple_graph, -0.16, 51.49)
        assert nearest == 3
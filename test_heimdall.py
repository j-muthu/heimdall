import pytest
import networkx as nx
from unittest.mock import patch, MagicMock


"""
Blocks real database connections during test collection.

Without it, it will try to connect to the real db due to the chained imports, 
which will fail the testing if there is no local postgresql server running,
even though all tests are working fine and only using specifically for this
test file created data. 
"""


@pytest.fixture(autouse=True)
def mock_db():
    # Replaces real postgresql db with a fake db (MagicMock())
    with patch('database.engine', MagicMock()):
        # yields right after
        yield


class TestRoundToNearestInt:
    # Testing the rounding to full integers    
    def test_round_to_zero_interval(self):
        from get_route import round_to_nearest_int
        assert round_to_nearest_int(7.3, 0) == 7
        assert round_to_nearest_int(7.9, 0) == 7
    
    # Testing the rounding to full ten
    def test_round_to_ten(self):
        from get_route import round_to_nearest_int
        assert round_to_nearest_int(14, 10) == 10
        assert round_to_nearest_int(15, 10) == 20
        assert round_to_nearest_int(16, 10) == 20
    
    # Testing the rounding to fifties for above 100
    def test_round_to_fifty(self):
        from get_route import round_to_nearest_int
        assert round_to_nearest_int(124, 50) == 100
        assert round_to_nearest_int(125, 50) == 150


class TestExtractHighwayInfo:
    # Testing proper extraction of clean data
    def test_simple_highway(self):
        from data_pipeline import extract_highway_info
        data = {"highway": "residential", "lit": "yes"}
        highway, is_lit = extract_highway_info(data)
        assert highway == "residential"
        assert is_lit is True
    
    # Testing extraction of first item, if there is "dirty" data
    def test_highway_list_takes_first(self):
        from data_pipeline import extract_highway_info
        data = {"highway": ["primary", "secondary"]}
        highway, is_lit = extract_highway_info(data)
        assert highway == "primary"
        assert is_lit is False
    
    # Testing default is_lit = false extraction if attribute is missing
    def test_unlit_by_default(self):
        from data_pipeline import extract_highway_info
        data = {"highway": "footway"}
        _, is_lit = extract_highway_info(data)
        assert is_lit is False
    
    # Testing extraction of 'lit':'no' as False
    def test_lit_no_means_false(self):
        from data_pipeline import extract_highway_info
        data = {"highway": "path", "lit": "no"}
        _, is_lit = extract_highway_info(data)
        assert is_lit is False


@pytest.fixture
def simple_graph():
    # Testing a miniature graph
    G = nx.MultiDiGraph()
    G.graph["crs"] = "EPSG:4326"
    
    # Nodes with coords
    G.add_node(1, x=-0.18, y=51.49)
    G.add_node(2, x=-0.17, y=51.49)
    G.add_node(3, x=-0.16, y=51.49)
    
    # Safe edge: 1 -> 2
    G.add_edge(1, 2, key=0, 
               length=100.0, 
               total_crime=0,
               crime_breakdown={},
               highway_type="residential",
               is_lit=True,
               name="Safe Street")
    
    # Risky edge: 2 -> 3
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
    Graph with two paths from 1 to 3:
        1 -> 2 -> 3: Safe, but long
        1 -> 4 -> 3: Short, but dangerous
    """
    G = nx.MultiDiGraph()
    G.graph["crs"] = "EPSG:4326"
    
    G.add_node(1, x=-0.18, y=51.49)
    G.add_node(2, x=-0.17, y=51.50)
    G.add_node(3, x=-0.16, y=51.49)
    G.add_node(4, x=-0.17, y=51.48)
    
    # Safe but longer (300m total)
    G.add_edge(1, 2, key=0, length=150.0, total_crime=0,
               crime_breakdown={}, highway_type="primary",
               is_lit=True, name="Main Road N")
    G.add_edge(2, 3, key=0, length=150.0, total_crime=0,
               crime_breakdown={}, highway_type="primary",
               is_lit=True, name="Main Road E")
    
    # Dangerous but shorter (200m total)
    # Adding fake crimes to the edge to make it dangerous
    G.add_edge(1, 4, key=0, length=100.0, total_crime=20,
               crime_breakdown={"robbery": 20}, highway_type="footway",
               is_lit=False, name="Dark Alley W")
    G.add_edge(4, 3, key=0, length=100.0, total_crime=20,
               crime_breakdown={"robbery": 20}, highway_type="footway",
               is_lit=False, name="Dark Alley E")
    
    return G


class TestComputeRoute:
    # Core routing algorithm tests
    
    def test_finds_path(self, simple_graph):
        from get_route import compute_route
        
        # Mock find_nearest_node to return exact nodes
        # Simple path finding, no safety slider or is lit preference 
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(simple_graph, 51.49, -0.18, 51.49, -0.16)
        
        assert result["error"] is None
        assert result["path_ids"] == [1, 2, 3]
    
    def test_safety_slider_zero_takes_shortest(self, forked_graph):
        # Find route with safety 0, i.e., find fastest route
        from get_route import compute_route
        
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(forked_graph, 0, 0, 0, 0, 
                                   safety_slider=0.0, lighting_mode='ignore')
        
        # shorter route goes through node 4 and NOT through node 
        assert 4 in result["path_ids"]
        assert 2 not in result["path_ids"]
    
    def test_safety_slider_high_avoids_crime(self, forked_graph):
        # Safety slider to 1, should choose safer but longer route
        from get_route import compute_route
        
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(forked_graph, 0, 0, 0, 0,
                                   safety_slider=0.5, lighting_mode='ignore')
        
        # Safe route goes through node 2, ignores node 4
        assert 2 in result["path_ids"]
        assert 4 not in result["path_ids"]
    
    def test_strict_lighting_avoids_unlit(self, forked_graph):
        # Strict lighting mode will only go through lit streets (via node 2)
        from get_route import compute_route
        
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(forked_graph, 0, 0, 0, 0,
                                   safety_slider=0.0, lighting_mode='strict')
        
        # unlit route through 4 should be avoided
        assert 2 in result["path_ids"]
        assert 4 not in result["path_ids"]
    
    def test_exclusions_filter_crime_types(self, forked_graph):
        # Try to exclude the crimes to make the unsafe route seem safe now.
        # Should choose the shorter and more dangerous route even with safety slider 1,
        # since it ignores the crimes.
        from get_route import compute_route
        
        # without exclusions, high safety avoids robbery
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result_no_exclude = compute_route(forked_graph, 0, 0, 0, 0,
                                              safety_slider=1,
                                              exclusions=set(),
                                              lighting_mode='ignore')
        
        # with robbery excluded, the "dangerous" path has no relevant crime
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result_exclude = compute_route(forked_graph, 0, 0, 0, 0,
                                           safety_slider=1,
                                           exclusions={'robbery'},
                                           lighting_mode='ignore')
        
        # Without exclusion: crime penalty makes south route expensive
        assert 2 in result_no_exclude["path_ids"]
        # With exclusion: south route is just shorter, wins
        assert 4 in result_exclude["path_ids"]
    
    def test_no_path_returns_error(self):
        # Try disconnected graph, should return error
        from get_route import compute_route
        
        G = nx.MultiDiGraph()
        G.graph["crs"] = "EPSG:4326"
        G.add_node(1, x=0, y=0)
        G.add_node(2, x=1, y=1)
        # No edges, thus nodes are disconnected
        
        # Get path between the two nodes, which will return 'no path'
        with patch('get_route.find_nearest_node', side_effect=[1, 2]):
            result = compute_route(G, 0, 0, 1, 1)
        
        # Assert 'no path' error
        assert result["error"] is not None
        assert "No path" in result["error"]
    
    def test_returns_street_names(self, simple_graph):
        # Ensure that the street names are received
        from get_route import compute_route
        
        # Using the simple graph roads, i.e., Safe Street and Danger Alley
        with patch('get_route.find_nearest_node', side_effect=[1, 3]):
            result = compute_route(simple_graph, 0, 0, 0, 0)
        
        assert "Safe Street" in result["street_names"]
        assert "Danger Alley" in result["street_names"]


class TestGraphService:
    # Testing graph loading utilities find_nearest_node method
    
    def test_find_nearest_node(self, simple_graph):
        from graph_service import find_nearest_node
        
        # Node 1 is at (-0.18, 51.49)
        nearest = find_nearest_node(simple_graph, -0.18, 51.49)
        assert nearest == 1
        
        # Node 3 is at (-0.16, 51.49)
        nearest = find_nearest_node(simple_graph, -0.16, 51.49)
        assert nearest == 3
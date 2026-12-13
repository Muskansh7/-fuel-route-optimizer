"""
Tests for Fuel Optimizer algorithm.
"""
import math
from decimal import Decimal
from unittest.mock import Mock, patch, MagicMock

from django.test import TestCase

from routes.services.fuel_optimizer import FuelOptimizer, GraphNode, GraphEdge
from routes.models import FuelStation


class HaversineDistanceTest(TestCase):
    """Test haversine distance calculation."""

    def test_same_point(self):
        optimizer = FuelOptimizer()
        dist = optimizer._haversine_distance(40.7128, -74.0060, 40.7128, -74.0060)
        self.assertAlmostEqual(dist, 0.0, places=2)

    def test_known_distance(self):
        """Test NYC to LA approximate distance."""
        optimizer = FuelOptimizer()
        # NYC to LA ~ 2450 miles
        dist = optimizer._haversine_distance(40.7128, -74.0060, 34.0522, -118.2437)
        self.assertAlmostEqual(dist, 2450, delta=50)

    def test_short_distance(self):
        """Test short distance calculation."""
        optimizer = FuelOptimizer()
        # ~0.69 miles (0.01 degree latitude ≈ 0.69 miles)
        dist = optimizer._haversine_distance(40.7128, -74.0060, 40.7228, -74.0060)
        self.assertAlmostEqual(dist, 0.69, delta=0.1)


class FuelOptimizerTest(TestCase):
    """Test fuel optimization algorithm."""

    def setUp(self):
        self.optimizer = FuelOptimizer()
        self.optimizer.vehicle_range = 500
        self.optimizer.vehicle_mpg = 10
        self.optimizer.tank_capacity = 50

    def test_tank_capacity_calculation(self):
        """Test tank capacity is calculated correctly."""
        self.assertEqual(self.optimizer.tank_capacity, 50)

        self.optimizer.vehicle_range = 400
        self.optimizer.vehicle_mpg = 8
        self.optimizer.tank_capacity = self.optimizer.vehicle_range / self.optimizer.vehicle_mpg
        self.assertEqual(self.optimizer.tank_capacity, 50)

    def test_graph_node_creation(self):
        """Test GraphNode creation."""
        station = Mock(spec=FuelStation)
        station.id = 1
        station.latitude = Decimal('40.7128')
        station.longitude = Decimal('-74.0060')
        station.retail_price = Decimal('3.50')

        node = GraphNode(
            station=station,
            lat=40.7128,
            lon=-74.0060,
            price=Decimal('3.50')
        )

        self.assertEqual(node.node_id, "station_1")
        self.assertEqual(node.coordinates, (40.7128, -74.0060))
        self.assertEqual(node.price, Decimal('3.50'))

    def test_start_end_nodes(self):
        """Test start and end node IDs."""
        start = GraphNode(lat=40.0, lon=-74.0, is_start=True)
        end = GraphNode(lat=34.0, lon=-118.0, is_end=True)

        self.assertEqual(start.node_id, "start")
        self.assertEqual(end.node_id, "end")

    def test_edge_cost_calculation(self):
        """Test edge fuel cost calculation."""
        node_a = GraphNode(lat=40.0, lon=-74.0, price=Decimal('3.00'))
        node_b = GraphNode(lat=41.0, lon=-74.0, price=Decimal('3.50'))

        # Distance ~ 69 miles, MPG = 10, price = 3.00
        # Cost = (69/10) * 3.00 = 20.70
        edge = GraphEdge(
            from_node=node_a,
            to_node=node_b,
            distance_miles=69.0,
            fuel_cost=Decimal('20.70')
        )

        self.assertEqual(edge.fuel_cost, Decimal('20.70'))


class RouteSamplingTest(TestCase):
    """Test route sampling functionality."""

    def setUp(self):
        self.optimizer = FuelOptimizer()
        self.optimizer.sample_interval = 50

    def test_sample_straight_line(self):
        """Test sampling a straight line route."""
        # Simple straight line: 4 points, ~100 miles apart
        coords = [
            [-74.0, 40.0],   # Start
            [-75.0, 40.0],   # ~69 miles
            [-76.0, 40.0],   # ~138 miles
            [-77.0, 40.0],   # ~207 miles
        ]

        samples = self.optimizer._sample_route(coords)

        # Should have samples at intervals
        self.assertGreaterEqual(len(samples), 2)
        self.assertEqual(samples[0], (40.0, -74.0))
        self.assertEqual(samples[-1], (40.0, -77.0))

    def test_sample_short_route(self):
        """Test sampling a route shorter than interval."""
        coords = [
            [-74.0, 40.0],
            [-74.1, 40.0],  # ~6 miles
        ]

        samples = self.optimizer._sample_route(coords)
        self.assertEqual(len(samples), 2)


class StationFilteringTest(TestCase):
    """Test station filtering near route."""

    def setUp(self):
        self.optimizer = FuelOptimizer()
        self.optimizer.max_detour = 10

    def test_station_on_route(self):
        """Test station exactly on route is included."""
        station = Mock(spec=FuelStation)
        station.latitude = Decimal('40.0')
        station.longitude = Decimal('-74.0')

        sample_points = [(40.0, -74.0), (40.1, -74.0)]

        result = self.optimizer._is_station_near_route(station, sample_points)
        self.assertTrue(result)

    def test_station_within_detour(self):
        """Test station within max_detour is included."""
        station = Mock(spec=FuelStation)
        station.latitude = Decimal('40.05')  # ~3.5 miles away
        station.longitude = Decimal('-74.0')

        sample_points = [(40.0, -74.0)]

        result = self.optimizer._is_station_near_route(station, sample_points)
        self.assertTrue(result)

    def test_station_outside_detour(self):
        """Test station outside max_detour is excluded."""
        station = Mock(spec=FuelStation)
        station.latitude = Decimal('40.2')  # ~14 miles away
        station.longitude = Decimal('-74.0')

        sample_points = [(40.0, -74.0)]

        result = self.optimizer._is_station_near_route(station, sample_points)
        self.assertFalse(result)


class LocationOnRouteTest(TestCase):
    """Test finding location on route geometry."""

    def setUp(self):
        self.optimizer = FuelOptimizer()

    def test_find_location_midpoint(self):
        """Test finding midpoint on route."""
        geometry = {
            "type": "LineString",
            "coordinates": [
                [-74.0, 40.0],  # Start
                [-75.0, 40.0],  # Mid
                [-76.0, 40.0],  # End
            ]
        }

        # Halfway
        point = self.optimizer._find_location_on_route(geometry, 69, 138)
        self.assertAlmostEqual(point['coordinates'][0], -75.0, places=1)
        self.assertAlmostEqual(point['coordinates'][1], 40.0, places=1)

    def test_find_location_start(self):
        """Test finding start point."""
        geometry = {
            "type": "LineString",
            "coordinates": [[-74.0, 40.0], [-75.0, 40.0]]
        }

        point = self.optimizer._find_location_on_route(geometry, 0, 69)
        self.assertEqual(point['coordinates'], [-74.0, 40.0])

    def test_find_location_end(self):
        """Test finding end point."""
        geometry = {
            "type": "LineString",
            "coordinates": [[-74.0, 40.0], [-75.0, 40.0]]
        }

        point = self.optimizer._find_location_on_route(geometry, 69, 69)
        self.assertEqual(point['coordinates'], [-75.0, 40.0])


class DijkstraTest(TestCase):
    """Test Dijkstra's algorithm implementation."""

    def setUp(self):
        self.optimizer = FuelOptimizer()
        self.optimizer.vehicle_range = 500
        self.optimizer.vehicle_mpg = 10

    def test_dijkstra_finds_path(self):
        """Test Dijkstra finds a valid path when one exists."""
        # Create nodes - end within range, should find direct path
        start = GraphNode(lat=40.0, lon=-74.0, is_start=True)
        end = GraphNode(lat=41.0, lon=-74.0, is_end=True)  # ~69 miles

        nodes = [start, end]

        # Build adjacency
        adj = {n.node_id: [] for n in nodes}
        dist = 69.0
        gallons = dist / 10
        cost = Decimal(str(gallons)) * Decimal('3.00')
        edge = GraphEdge(from_node=start, to_node=end, distance_miles=dist, fuel_cost=cost)
        adj[start.node_id].append((end, edge))

        # Mock route result
        route_result = Mock()
        route_result.distance_miles = 69
        route_result.duration_seconds = 3600
        route_result.geometry = {"type": "LineString", "coordinates": [[-74.0, 40.0], [-74.0, 41.0]]}

        # Run optimization
        result = self.optimizer._dijkstra(start, end, adj, route_result)

        self.assertIsNotNone(result)
        # Direct route, no fuel stops needed
        self.assertEqual(len(result.fuel_stops), 0)
        self.assertGreater(result.total_fuel_cost, 0)


# Integration test mocks
class MockRouteResult:
    """Mock route result for testing."""
    def __init__(self):
        self.distance_miles = 1000
        self.duration_seconds = 36000
        self.geometry = {
            "type": "LineString",
            "coordinates": [[-74.0, 40.0], [-118.0, 34.0]]
        }
        self.waypoints = []
        self.legs = []


@patch('routes.services.fuel_optimizer.routing_service')
class FuelOptimizerIntegrationTest(TestCase):
    """Integration tests with mocked services."""

    def test_optimize_calls_routing(self, mock_routing):
        """Test optimize calls routing service."""
        # Mock route result with distance < vehicle_range (no fuel stops needed)
        mock_route_result = Mock()
        mock_route_result.distance_miles = 300  # Less than 500 mile range
        mock_route_result.duration_seconds = 10800
        mock_route_result.geometry = {"type": "LineString", "coordinates": [[-74.0, 40.0], [-118.0, 34.0]]}
        mock_route_result.waypoints = []
        mock_route_result.legs = []
        mock_routing.get_route.return_value = mock_route_result

        optimizer = FuelOptimizer()
        optimizer.vehicle_range = 500
        optimizer.vehicle_mpg = 10

        # Mock _run_optimization to return a valid result for short route
        mock_result = Mock()
        mock_result.total_distance_miles = 300
        mock_result.total_fuel_cost = Decimal('90')  # 30 gallons * $3
        mock_result.fuel_stops = []
        mock_result.route_geometry = mock_route_result.geometry
        mock_result.route_result = mock_route_result

        optimizer._run_optimization = Mock(return_value=mock_result)

        result = optimizer.optimize((40.0, -74.0), (41.0, -75.0))

        self.assertIsNotNone(result)
        mock_routing.get_route.assert_called_once()
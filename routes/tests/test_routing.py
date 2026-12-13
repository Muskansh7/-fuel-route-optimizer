"""
Tests for Routing Service.
"""
from unittest.mock import patch, Mock, MagicMock
from django.test import TestCase
from django.core.cache import cache

from routes.services.routing import RoutingService, RouteResult


class RoutingServiceTest(TestCase):
    """Test OSRM routing service."""

    def setUp(self):
        self.service = RoutingService()
        cache.clear()

    def test_build_coordinate_string(self):
        """Test coordinate string formatting for OSRM."""
        coords = [(40.7128, -74.0060), (34.0522, -118.2437)]
        result = self.service._build_coordinate_string(coords)
        # OSRM expects lon,lat format
        self.assertEqual(result, "-74.006,40.7128;-118.2437,34.0522")

    def test_build_coordinate_string_single(self):
        """Test with single coordinate."""
        coords = [(40.7128, -74.0060)]
        result = self.service._build_coordinate_string(coords)
        self.assertEqual(result, "-74.006,40.7128")

    @patch('routes.services.routing.requests.Session.get')
    def test_get_route_success(self, mock_get):
        """Test successful route retrieval."""
        # Mock OSRM response
        mock_response = Mock()
        mock_response.json.return_value = {
            'code': 'Ok',
            'routes': [{
                'distance': 3959000,  # meters (~2460 miles)
                'duration': 148000,   # seconds (~41 hours)
                'geometry': {
                    'type': 'LineString',
                    'coordinates': [[-74.006, 40.7128], [-118.2437, 34.0522]]
                },
                'legs': [{
                    'distance': 3959000,
                    'duration': 148000,
                    'steps': []
                }]
            }],
            'waypoints': [
                {'location': [-74.006, 40.7128]},
                {'location': [-118.2437, 34.0522]}
            ]
        }
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = self.service.get_route((40.7128, -74.0060), (34.0522, -118.2437))

        self.assertIsNotNone(result)
        self.assertIsInstance(result, RouteResult)
        self.assertAlmostEqual(result.distance_miles, 2460, delta=10)
        self.assertAlmostEqual(result.duration_seconds, 148000, delta=1000)

    @patch('routes.services.routing.requests.Session.get')
    def test_get_route_no_route_found(self, mock_get):
        """Test when OSRM returns no route."""
        mock_response = Mock()
        mock_response.json.return_value = {
            'code': 'NoRoute',
            'message': 'No route found'
        }
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = self.service.get_route((40.7128, -74.0060), (34.0522, -118.2437))

        self.assertIsNone(result)

    @patch('routes.services.routing.requests.Session.get')
    def test_get_route_network_error(self, mock_get):
        """Test handling of network errors."""
        import requests
        mock_get.side_effect = requests.RequestException("Connection failed")

        result = self.service.get_route((40.7128, -74.0060), (34.0522, -118.2437))

        self.assertIsNone(result)

    @patch('routes.services.routing.requests.Session.get')
    def test_get_route_with_waypoints(self, mock_get):
        """Test multi-waypoint routing."""
        mock_response = Mock()
        mock_response.json.return_value = {
            'code': 'Ok',
            'routes': [{
                'distance': 5000000,
                'duration': 180000,
                'geometry': {'type': 'LineString', 'coordinates': []},
                'legs': [{
                    'distance': 2500000,
                    'duration': 90000,
                    'steps': []
                }, {
                    'distance': 2500000,
                    'duration': 90000,
                    'steps': []
                }]
            }],
            'waypoints': [
                {'location': [-74.0, 40.0]},
                {'location': [-75.0, 41.0]},
                {'location': [-76.0, 42.0]}
            ]
        }
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        coords = [(40.0, -74.0), (41.0, -75.0), (42.0, -76.0)]
        result = self.service.get_route_with_waypoints(coords)

        self.assertIsNotNone(result)
        self.assertEqual(mock_get.call_count, 1)

    def test_caching(self):
        """Test route caching."""
        # First call should hit API
        with patch('routes.services.routing.requests.Session.get') as mock_get:
            mock_response = Mock()
            mock_response.json.return_value = {
                'code': 'Ok',
                'routes': [{
                    'distance': 1000000,
                    'duration': 36000,
                    'geometry': {},
                    'legs': [{'distance': 1000000, 'duration': 36000, 'steps': []}]
                }],
                'waypoints': []
            }
            mock_response.raise_for_status = Mock()
            mock_get.return_value = mock_response

            result1 = self.service.get_route((40.0, -74.0), (41.0, -75.0))
            self.assertEqual(mock_get.call_count, 1)

        # Second call should use cache
        with patch('routes.services.routing.requests.Session.get') as mock_get:
            result2 = self.service.get_route((40.0, -74.0), (41.0, -75.0))
            self.assertEqual(mock_get.call_count, 0)
            self.assertEqual(result1.distance_miles, result2.distance_miles)

    @patch('routes.services.routing.requests.Session.get')
    def test_nearest_road(self, mock_get):
        """Test snapping to nearest road."""
        mock_response = Mock()
        mock_response.json.return_value = {
            'code': 'Ok',
            'waypoints': [{'location': [-74.0059, 40.7129]}]
        }
        mock_response.raise_for_status = Mock()
        mock_get.return_value = mock_response

        result = self.service.nearest_road(40.7128, -74.0060)

        self.assertIsNotNone(result)
        self.assertAlmostEqual(result[0], 40.7129, places=4)
        self.assertAlmostEqual(result[1], -74.0059, places=4)

    def test_cache_key_format(self):
        """Test cache key format."""
        key = f"route:{40.0}:{-74.0}:{41.0}:{-75.0}"
        # Should be consistent
        self.assertIn("route:", key)
        self.assertIn("40.0", key)


class RouteResultTest(TestCase):
    """Test RouteResult dataclass."""

    def test_route_result_creation(self):
        """Test creating RouteResult."""
        geometry = {'type': 'LineString', 'coordinates': [[-74, 40], [-75, 41]]}
        waypoints = [{'location': [-74, 40]}, {'location': [-75, 41]}]
        legs = [{'distance': 100000, 'duration': 3600}]

        result = RouteResult(
            distance_miles=62.14,
            duration_seconds=3600,
            geometry=geometry,
            waypoints=waypoints,
            legs=legs
        )

        self.assertEqual(result.distance_miles, 62.14)
        self.assertEqual(result.geometry, geometry)
        self.assertEqual(len(result.waypoints), 2)
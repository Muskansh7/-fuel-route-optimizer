"""
Routing service using OSRM (Open Source Routing Machine).

Free routing API - uses public demo server at router.project-osrm.org
Single API call returns route geometry, distance, duration, and steps.
"""
import logging
from typing import Optional, List, Tuple, Dict, Any
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


@dataclass
class RouteResult:
    """Result of a routing request."""
    distance_miles: float
    duration_seconds: float
    geometry: Dict[str, Any]  # GeoJSON LineString
    waypoints: List[Dict[str, Any]]
    legs: List[Dict[str, Any]]


class RoutingService:
    """
    Service for getting routes using OSRM.

    Features:
    - Single API call per route (OSRM returns full geometry)
    - Caching of routes for repeated queries
    - Coordinate snapping to nearest roads
    - Support for alternative routes
    """

    def __init__(self):
        self.base_url = getattr(settings, 'FUEL_OPTIMIZER', {}).get(
            'OSRM_BASE_URL',
            'http://router.project-osrm.org'
        )
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'FuelRouteOptimizer/1.0'
        })

    def _build_coordinate_string(self, coords: List[Tuple[float, float]]) -> str:
        """Build OSRM coordinate string: lon,lat;lon,lat;..."""
        return ";".join(f"{lon},{lat}" for lat, lon in coords)

    def get_route(
        self,
        start: Tuple[float, float],
        end: Tuple[float, float],
        alternatives: bool = False,
        steps: bool = True,
        geometries: str = 'geojson'
    ) -> Optional[RouteResult]:
        """
        Get route between two points.

        Args:
            start: (lat, lon) tuple
            end: (lat, lon) tuple
            alternatives: Return alternative routes
            steps: Include turn-by-turn steps
            geometries: Geometry format ('geojson', 'polyline', 'polyline6')

        Returns:
            RouteResult or None if failed
        """
        # Check cache
        cache_key = f"route:{start[0]}:{start[1]}:{end[0]}:{end[1]}"
        cached = cache.get(cache_key)
        if cached:
            logger.debug(f"Cache hit for route: {start} → {end}")
            return RouteResult(**cached)

        coords = [start, end]
        coord_str = self._build_coordinate_string(coords)

        url = f"{self.base_url}/route/v1/driving/{coord_str}"
        params = {
            'alternatives': 'true' if alternatives else 'false',
            'steps': 'true' if steps else 'false',
            'geometries': geometries,
            'overview': 'full',
        }

        try:
            response = self.session.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            if data['code'] != 'Ok' or not data['routes']:
                logger.warning(f"OSRM returned no route: {data.get('message', 'Unknown error')}")
                return None

            route = data['routes'][0]  # Best route

            result = RouteResult(
                distance_miles=route['distance'] / 1609.344,  # meters to miles
                duration_seconds=route['duration'],
                geometry=route['geometry'],
                waypoints=data['waypoints'],
                legs=route['legs'],
            )

            # Cache for 1 hour
            cache.set(cache_key, {
                'distance_miles': result.distance_miles,
                'duration_seconds': result.duration_seconds,
                'geometry': result.geometry,
                'waypoints': result.waypoints,
                'legs': result.legs,
            }, 3600)

            return result

        except requests.RequestException as e:
            logger.error(f"Routing request failed: {e}")
            return None
        except (KeyError, ValueError) as e:
            logger.error(f"Failed to parse routing response: {e}")
            return None

    def get_route_with_waypoints(
        self,
        coordinates: List[Tuple[float, float]],
        steps: bool = False
    ) -> Optional[RouteResult]:
        """
        Get route through multiple waypoints (for fuel stops).

        Args:
            coordinates: List of (lat, lon) tuples [start, stop1, stop2, ..., end]
            steps: Include turn-by-turn steps

        Returns:
            RouteResult or None
        """
        if len(coordinates) < 2:
            return None

        coord_str = self._build_coordinate_string(coordinates)
        url = f"{self.base_url}/route/v1/driving/{coord_str}"

        params = {
            'steps': 'true' if steps else 'false',
            'geometries': 'geojson',
            'overview': 'full',
        }

        try:
            response = self.session.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            if data['code'] != 'Ok' or not data['routes']:
                return None

            route = data['routes'][0]
            return RouteResult(
                distance_miles=route['distance'] / 1609.344,
                duration_seconds=route['duration'],
                geometry=route['geometry'],
                waypoints=data['waypoints'],
                legs=route['legs'],
            )

        except Exception as e:
            logger.error(f"Multi-waypoint routing failed: {e}")
            return None

    def nearest_road(self, lat: float, lon: float) -> Optional[Tuple[float, float]]:
        """
        Snap coordinate to nearest road.

        Args:
            lat: Latitude
            lon: Longitude

        Returns:
            Snapped (lat, lon) or None
        """
        cache_key = f"nearest:{lat}:{lon}"
        cached = cache.get(cache_key)
        if cached:
            return tuple(cached)

        url = f"{self.base_url}/nearest/v1/driving/{lon},{lat}"

        try:
            response = self.session.get(url, timeout=10)
            response.raise_for_status()
            data = response.json()

            if data['code'] == 'Ok' and data['waypoints']:
                snapped = data['waypoints'][0]['location']  # [lon, lat]
                result = (snapped[1], snapped[0])  # (lat, lon)
                cache.set(cache_key, result, 86400)  # 24 hours
                return result

        except Exception as e:
            logger.error(f"Nearest road lookup failed: {e}")

        return None

    def decode_polyline(self, encoded: str) -> List[Tuple[float, float]]:
        """
        Decode Google-style polyline (if needed).
        OSRM returns GeoJSON by default so this is rarely needed.
        """
        # Implementation for polyline decoding if needed
        pass


# Singleton instance
routing_service = RoutingService()
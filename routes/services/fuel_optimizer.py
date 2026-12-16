"""
Fuel Stop Optimization Algorithm.

Finds the optimal (cost-minimizing) fuel stops along a route given:
- Vehicle range: 500 miles
- Fuel efficiency: 10 MPG (50 gallon tank)
- Fuel prices at stations along/near the route

Uses Dijkstra's algorithm on a graph where:
- Nodes = start, end, and candidate fuel stations
- Edges = reachable segments (distance <= 500 miles)
- Edge weights = fuel cost to traverse (distance / MPG * price at source station)
"""
import logging
import math
import heapq
from typing import List, Tuple, Optional, Dict, Any
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings
from django.db.models import Q

from routes.models import FuelStation
from routes.services.routing import routing_service, RouteResult

logger = logging.getLogger(__name__)


@dataclass
class GraphNode:
    """Node in the fuel optimization graph."""
    station: Optional[FuelStation] = None  # None for start/end
    lat: float = 0.0
    lon: float = 0.0
    is_start: bool = False
    is_end: bool = False
    price: Optional[Decimal] = None  # Price at this station (None for start/end)

    @property
    def node_id(self) -> str:
        if self.is_start:
            return "start"
        if self.is_end:
            return "end"
        return f"station_{self.station.id}"

    @property
    def coordinates(self) -> Tuple[float, float]:
        return (self.lat, self.lon)


@dataclass
class GraphEdge:
    """Edge in the fuel optimization graph."""
    from_node: GraphNode
    to_node: GraphNode
    distance_miles: float
    fuel_cost: Decimal  # Cost to travel this edge

    def __lt__(self, other):
        return self.fuel_cost < other.fuel_cost


@dataclass
class FuelStopResult:
    """Result for a single fuel stop."""
    station: FuelStation
    sequence: int
    distance_from_start: float
    fuel_needed_gallons: float
    fuel_cost: Decimal
    cumulative_cost: Decimal
    location_on_route: Dict[str, Any]  # GeoJSON Point


@dataclass
class OptimizationResult:
    """Complete optimization result."""
    total_distance_miles: float
    total_fuel_cost: Decimal
    fuel_stops: List[FuelStopResult]
    route_geometry: Dict[str, Any]
    route_result: RouteResult


class FuelOptimizer:
    """
    Optimizes fuel stops along a route to minimize total cost.

    Algorithm:
    1. Get route from OSRM (single API call)
    2. Sample route at intervals to find candidate stations
    3. Build graph: nodes = start + stations + end, edges = reachable pairs
    4. Edge weight = (distance / MPG) * price_at_source
    5. Run Dijkstra from start to end
    6. Reconstruct path = optimal fuel stops
    """

    def __init__(self):
        config = getattr(settings, 'FUEL_OPTIMIZER', {})
        self.vehicle_range = config.get('VEHICLE_RANGE_MILES', 500)
        self.vehicle_mpg = config.get('VEHICLE_MPG', 10)
        self.max_detour = config.get('MAX_DETOUR_MILES', 10)
        self.sample_interval = config.get('ROUTE_SAMPLE_INTERVAL_MILES', 50)
        self.tank_capacity = self.vehicle_range / self.vehicle_mpg  # 50 gallons

    def optimize(self, start: Tuple[float, float], end: Tuple[float, float]) -> Optional[OptimizationResult]:
        """
        Main optimization entry point.

        Args:
            start: (lat, lon) of start location
            end: (lat, lon) of end location

        Returns:
            OptimizationResult or None if failed
        """
        logger.info(f"Starting fuel optimization: {start} → {end}")

        # Step 1: Get route from OSRM (single call)
        route_result = routing_service.get_route(start, end)
        if not route_result:
            logger.error("Failed to get route from OSRM")
            return None

        logger.info(f"Route distance: {route_result.distance_miles:.1f} miles")

        # Step 2: Find candidate fuel stations along route
        candidate_stations = self._find_candidate_stations(route_result)
        logger.info(f"Found {len(candidate_stations)} candidate stations")

        if not candidate_stations and route_result.distance_miles > self.vehicle_range:
            logger.warning("Route exceeds vehicle range but no stations found!")
            return None

        # Step 3: Build graph and run optimization
        result = self._run_optimization(start, end, route_result, candidate_stations)

        if result:
            logger.info(f"Optimization complete: {len(result.fuel_stops)} stops, "
                       f"total cost: ${result.total_fuel_cost:.2f}")

        return result

    def _find_candidate_stations(self, route_result: RouteResult) -> List[FuelStation]:
        """
        Find fuel stations near the route using spatial queries.

        Samples the route at intervals and finds stations within max_detour miles.
        Returns stations sorted by their distance along the route (not by price).
        """
        # Get route coordinates from GeoJSON LineString
        coords = route_result.geometry.get('coordinates', [])
        if not coords:
            return []

        # Sample points along route
        sample_points = self._sample_route(coords)

        # Build bounding box for efficient query
        # Expand by max_detour miles (~0.15 degrees at US latitudes)
        deg_buffer = self.max_detour / 69.0  # Rough miles to degrees

        all_lats = [c[1] for c in coords]
        all_lons = [c[0] for c in coords]

        min_lat = min(all_lats) - deg_buffer
        max_lat = max(all_lats) + deg_buffer
        min_lon = min(all_lons) - deg_buffer
        max_lon = max(all_lons) + deg_buffer

        # Query stations in bounding box with coordinates
        stations = FuelStation.objects.filter(
            latitude__gte=min_lat,
            latitude__lte=max_lat,
            longitude__gte=min_lon,
            longitude__lte=max_lon,
            latitude__isnull=False,
            longitude__isnull=False,
        )

        # Filter to stations actually near the route (more precise)
        # Also compute distance along route for sorting
        candidates_with_distance = []
        for station in stations:
            if self._is_station_near_route(station, sample_points):
                # Compute approximate distance from start along route
                dist_along_route = self._distance_along_route(station, route_result)
                candidates_with_distance.append((station, dist_along_route))

        # Sort by distance along route (not price!)
        candidates_with_distance.sort(key=lambda x: x[1])
        return [s for s, _ in candidates_with_distance]

    def _sample_route(self, coords: List[List[float]]) -> List[Tuple[float, float]]:
        """
        Sample route coordinates at regular distance intervals.

        Returns list of (lat, lon) tuples approximately every sample_interval miles.
        """
        if len(coords) < 2:
            return [(coords[0][1], coords[0][0])] if coords else []

        # Calculate cumulative distances
        distances = [0.0]
        for i in range(1, len(coords)):
            d = self._haversine_distance(
                coords[i-1][1], coords[i-1][0],  # lat, lon
                coords[i][1], coords[i][0]
            )
            distances.append(distances[-1] + d)

        total_distance = distances[-1]
        if total_distance == 0:
            return [(coords[0][1], coords[0][0])]

        # Sample at intervals
        sample_points = []
        num_samples = max(2, int(total_distance / self.sample_interval) + 1)

        for i in range(num_samples):
            target_dist = (i / (num_samples - 1)) * total_distance if num_samples > 1 else 0

            # Find segment containing target distance
            for j in range(1, len(distances)):
                if distances[j] >= target_dist:
                    # Interpolate
                    if distances[j] == distances[j-1]:
                        lat, lon = coords[j][1], coords[j][0]
                    else:
                        ratio = (target_dist - distances[j-1]) / (distances[j] - distances[j-1])
                        lat = coords[j-1][1] + ratio * (coords[j][1] - coords[j-1][1])
                        lon = coords[j-1][0] + ratio * (coords[j][0] - coords[j-1][0])
                    sample_points.append((lat, lon))
                    break

        return sample_points

    def _is_station_near_route(self, station: FuelStation, sample_points: List[Tuple[float, float]]) -> bool:
        """Check if station is within max_detour miles of any sample point."""
        station_lat = float(station.latitude)
        station_lon = float(station.longitude)

        for lat, lon in sample_points:
            dist = self._haversine_distance(station_lat, station_lon, lat, lon)
            if dist <= self.max_detour:
                return True
        return False

    def _distance_along_route(self, station: FuelStation, route_result: RouteResult) -> float:
        """
        Calculate approximate distance from route start to the point on route
        closest to the station.
        """
        station_lat = float(station.latitude)
        station_lon = float(station.longitude)

        coords = route_result.geometry.get('coordinates', [])
        if not coords or len(coords) < 2:
            return 0.0

        # Find the closest point on the route to the station
        min_dist = float('inf')
        closest_point = None
        closest_segment_idx = 0

        for i in range(len(coords) - 1):
            # Project station onto line segment
            lat1, lon1 = coords[i][1], coords[i][0]
            lat2, lon2 = coords[i+1][1], coords[i+1][0]

            # Distance from point to line segment
            dist = self._point_to_segment_distance(
                station_lat, station_lon, lat1, lon1, lat2, lon2
            )

            if dist < min_dist:
                min_dist = dist
                closest_segment_idx = i
                # Find the projection point
                # Vector from segment start to station
                dx = station_lon - lon1
                dy = station_lat - lat1
                # Segment vector
                seg_dx = lon2 - lon1
                seg_dy = lat2 - lat1
                seg_len_sq = seg_dx**2 + seg_dy**2

                if seg_len_sq > 0:
                    t = max(0, min(1, (dx * seg_dx + dy * seg_dy) / seg_len_sq))
                    proj_lat = lat1 + t * seg_dy
                    proj_lon = lon1 + t * seg_dx
                    closest_point = (proj_lat, proj_lon)
                else:
                    closest_point = (lat1, lon1)

        if closest_point is None:
            return 0.0

        # Calculate distance from start to this point along the route
        # Sum all complete segments before the closest one, then add partial segment
        total = 0.0
        for i in range(closest_segment_idx):
            total += self._haversine_distance(
                coords[i][1], coords[i][0],
                coords[i+1][1], coords[i+1][0]
            )

        # Add distance from segment start to projection point
        if closest_point:
            total += self._haversine_distance(
                coords[closest_segment_idx][1], coords[closest_segment_idx][0],
                closest_point[0], closest_point[1]
            )

        return total

    def _haversine_distance(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """Calculate distance in miles between two lat/lon points."""
        R = 3958.8  # Earth radius in miles

        lat1_r = math.radians(lat1)
        lat2_r = math.radians(lat2)
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)

        a = math.sin(dlat/2)**2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon/2)**2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

        return R * c

    def _point_to_segment_distance(self, lat, lon, lat1, lon1, lat2, lon2) -> float:
        """Distance from point to line segment (in degrees, approximate)."""
        # Project point onto segment
        dx = lon - lon1
        dy = lat - lat1
        seg_dx = lon2 - lon1
        seg_dy = lat2 - lat1
        seg_len_sq = seg_dx**2 + seg_dy**2

        if seg_len_sq == 0:
            return math.sqrt(dx**2 + dy**2) * 69  # Convert to approximate miles

        t = max(0, min(1, (dx * seg_dx + dy * seg_dy) / seg_len_sq))
        proj_lat = lat1 + t * seg_dy
        proj_lon = lon1 + t * seg_dx

        return self._haversine_distance(lat, lon, proj_lat, proj_lon)

    def _run_optimization(
        self,
        start: Tuple[float, float],
        end: Tuple[float, float],
        route_result: RouteResult,
        candidate_stations: List[FuelStation]
    ) -> Optional[OptimizationResult]:
        """
        Run Dijkstra's algorithm on the fuel stop graph.

        Graph construction:
        - Nodes: start, each candidate station, end
        - Edges: between all pairs where distance <= vehicle_range
        - Edge weight: fuel cost = (distance / MPG) * price_at_source_station
        """
        # Build nodes
        nodes = []

        # Start node (no price - we assume starting with full tank or price doesn't matter)
        start_node = GraphNode(
            lat=start[0], lon=start[1],
            is_start=True,
            price=Decimal('0')  # Price at start doesn't matter (assume full tank)
        )
        nodes.append(start_node)

        # Station nodes
        station_nodes = {}
        for station in candidate_stations:
            node = GraphNode(
                station=station,
                lat=float(station.latitude),
                lon=float(station.longitude),
                price=station.retail_price
            )
            nodes.append(node)
            station_nodes[station.id] = node

        # End node
        end_node = GraphNode(
            lat=end[0], lon=end[1],
            is_end=True,
            price=None
        )
        nodes.append(end_node)

        # Build adjacency list: node_id -> list of (neighbor_node, edge)
        adj = {node.node_id: [] for node in nodes}

        # Add edges between all reachable pairs
        for i, node_a in enumerate(nodes):
            for node_b in nodes[i+1:]:
                distance = self._haversine_distance(
                    node_a.lat, node_a.lon,
                    node_b.lat, node_b.lon
                )

                if distance <= self.vehicle_range:
                    # Fuel needed for this leg
                    gallons_needed = distance / self.vehicle_mpg

                    # Cost = gallons * price at source station
                    # For start node, assume we fill up at first station's price (conservative)
                    # Or we could use average price - using first reachable station's price
                    if node_a.is_start:
                        # Find first station on route to estimate start price
                        # Use cheapest reachable station price as estimate
                        reachable_prices = [
                            n.price for n in nodes
                            if not n.is_start and not n.is_end and n.price
                            and self._haversine_distance(node_a.lat, node_a.lon, n.lat, n.lon) <= self.vehicle_range
                        ]
                        source_price = min(reachable_prices) if reachable_prices else Decimal('3.50')
                    elif node_a.price:
                        source_price = node_a.price
                    else:
                        source_price = Decimal('3.50')  # Fallback

                    fuel_cost = Decimal(str(gallons_needed)) * source_price

                    edge = GraphEdge(
                        from_node=node_a,
                        to_node=node_b,
                        distance_miles=distance,
                        fuel_cost=fuel_cost
                    )
                    adj[node_a.node_id].append((node_b, edge))

                    # Also add reverse edge for completeness (though we only go forward)
                    # Actually, we don't need reverse since we only travel forward

        # Dijkstra's algorithm
        return self._dijkstra(start_node, end_node, adj, route_result)

    def _dijkstra(
        self,
        start_node: GraphNode,
        end_node: GraphNode,
        adj: Dict[str, List[Tuple[GraphNode, GraphEdge]]],
        route_result: RouteResult
    ) -> Optional[OptimizationResult]:
        """Dijkstra's algorithm to find minimum cost path."""

        # Distance/cost to each node
        dist = {node_id: float('inf') for node_id in adj}
        dist[start_node.node_id] = Decimal('0')

        # Previous node and edge for path reconstruction
        prev = {node_id: None for node_id in adj}
        prev_edge = {node_id: None for node_id in adj}

        # Priority queue: (cost, node_id)
        pq = [(Decimal('0'), start_node.node_id)]
        visited = set()

        while pq:
            current_cost, current_id = heapq.heappop(pq)

            if current_id in visited:
                continue
            visited.add(current_id)

            if current_id == end_node.node_id:
                break  # Found optimal path to end

            if current_cost > dist[current_id]:
                continue

            for neighbor, edge in adj[current_id]:
                neighbor_id = neighbor.node_id
                if neighbor_id in visited:
                    continue

                new_cost = dist[current_id] + edge.fuel_cost
                if new_cost < dist[neighbor_id]:
                    dist[neighbor_id] = new_cost
                    prev[neighbor_id] = current_id
                    prev_edge[neighbor_id] = edge
                    heapq.heappush(pq, (new_cost, neighbor_id))

        # Check if path exists
        if dist[end_node.node_id] == float('inf'):
            logger.warning("No valid path found - route may exceed vehicle range")
            return None

        # Reconstruct path
        path_nodes = []
        path_edges = []
        current = end_node.node_id

        while current != start_node.node_id:
            path_nodes.append(current)
            if prev_edge[current]:
                path_edges.append(prev_edge[current])
            current = prev[current]
            if current is None:
                break

        path_nodes.append(start_node.node_id)
        path_nodes.reverse()
        path_edges.reverse()

        # Build fuel stop results
        fuel_stops = []
        cumulative_cost = Decimal('0')
        distance_so_far = 0.0

        for i, edge in enumerate(path_edges):
            if edge.to_node.is_end:
                break

            if edge.to_node.station:
                station = edge.to_node.station
                distance_so_far += edge.distance_miles
                gallons = edge.distance_miles / self.vehicle_mpg
                cost = Decimal(str(gallons)) * edge.from_node.price if edge.from_node.price else Decimal('0')
                cumulative_cost += cost

                # Find location on route geometry (approximate)
                location_on_route = self._find_location_on_route(
                    route_result.geometry,
                    distance_so_far,
                    route_result.distance_miles
                )

                fuel_stops.append(FuelStopResult(
                    station=station,
                    sequence=len(fuel_stops),
                    distance_from_start=distance_so_far,
                    fuel_needed_gallons=gallons,
                    fuel_cost=cost,
                    cumulative_cost=cumulative_cost,
                    location_on_route=location_on_route
                ))

        # Add final leg to end
        total_distance = route_result.distance_miles

        return OptimizationResult(
            total_distance_miles=total_distance,
            total_fuel_cost=dist[end_node.node_id],
            fuel_stops=fuel_stops,
            route_geometry=route_result.geometry,
            route_result=route_result
        )

    def _find_location_on_route(
        self,
        geometry: Dict[str, Any],
        target_distance: float,
        total_distance: float
    ) -> Dict[str, Any]:
        """
        Find approximate point on route geometry at given distance from start.
        Returns GeoJSON Point.
        """
        coords = geometry.get('coordinates', [])
        if not coords:
            return {"type": "Point", "coordinates": [0, 0]}

        # Simple linear interpolation along route
        ratio = min(1.0, target_distance / total_distance) if total_distance > 0 else 0
        index = ratio * (len(coords) - 1)
        idx = int(index)

        if idx >= len(coords) - 1:
            lon, lat = coords[-1]
        else:
            # Interpolate
            frac = index - idx
            lon1, lat1 = coords[idx]
            lon2, lat2 = coords[idx + 1]
            lon = lon1 + frac * (lon2 - lon1)
            lat = lat1 + frac * (lat2 - lat1)

        return {"type": "Point", "coordinates": [lon, lat]}


# Singleton instance
fuel_optimizer = FuelOptimizer()
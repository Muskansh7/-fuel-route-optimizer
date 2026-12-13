"""
API Views for Fuel Route Optimizer.

Main endpoint: POST /api/route/ - Calculate optimal route with fuel stops
"""
import time
import logging
from decimal import Decimal

from django.conf import settings
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator

from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.renderers import JSONRenderer, TemplateHTMLRenderer

from routes.serializers import (
    RouteRequestSerializer,
    RouteResponseSerializer,
    ErrorResponseSerializer,
)
from routes.services.geocoding import geocoding_service, GeocodeResult
from routes.services.routing import routing_service, RouteResult
from routes.services.fuel_optimizer import fuel_optimizer, OptimizationResult
from routes.models import RouteQuery, FuelStop, FuelStation

logger = logging.getLogger(__name__)


def parse_location(location_str: str) -> tuple:
    """
    Parse location string to (lat, lon) tuple.

    Accepts:
    - "lat,lon" coordinates
    - Address string (geocoded via Nominatim)
    """
    location_str = location_str.strip()

    # Try parsing as coordinates first
    if ',' in location_str:
        parts = [p.strip() for p in location_str.split(',')]
        if len(parts) == 2:
            try:
                lat = float(parts[0])
                lon = float(parts[1])
                # Validate coordinate ranges
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    return (lat, lon)
            except ValueError:
                pass

    # Otherwise treat as address and geocode
    return None


def geocode_location(location_str: str) -> tuple:
    """Geocode an address string to coordinates."""
    result = geocoding_service.geocode_address(location_str)
    if result:
        return (result.latitude, result.longitude)
    return None


@method_decorator(csrf_exempt, name='dispatch')
class RouteCalculateView(APIView):
    """
    Calculate optimal route with fuel stops.

    POST /api/route/
    {
        "start_location": "New York, NY",
        "finish_location": "Los Angeles, CA",
        "vehicle_range_miles": 500,  // optional
        "vehicle_mpg": 10            // optional
    }
    """

    renderer_classes = [JSONRenderer, TemplateHTMLRenderer]
    template_name = 'routes/demo.html'

    def get(self, request):
        """Render demo page for GET requests."""
        return Response({'message': 'Use POST to calculate routes'}, template_name='routes/demo.html')

    def post(self, request):
        """Calculate route with optimal fuel stops."""
        start_time = time.time()

        # Validate request
        serializer = RouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                ErrorResponseSerializer({
                    'success': False,
                    'error': 'Invalid request',
                    'details': serializer.errors
                }).data,
                status=status.HTTP_400_BAD_REQUEST
            )

        data = serializer.validated_data
        start_loc = data['start_location']
        finish_loc = data['finish_location']

        # Override vehicle params if provided
        vehicle_range = data.get('vehicle_range_miles',
                                 settings.FUEL_OPTIMIZER.get('VEHICLE_RANGE_MILES', 500))
        vehicle_mpg = data.get('vehicle_mpg',
                               settings.FUEL_OPTIMIZER.get('VEHICLE_MPG', 10))

        # Parse/geocode locations
        start_coords = parse_location(start_loc)
        if not start_coords:
            start_coords = geocode_location(start_loc)

        finish_coords = parse_location(finish_loc)
        if not finish_coords:
            finish_coords = geocode_location(finish_loc)

        if not start_coords:
            return Response(
                ErrorResponseSerializer({
                    'success': False,
                    'error': f'Could not geocode start location: {start_loc}'
                }).data,
                status=status.HTTP_400_BAD_REQUEST
            )

        if not finish_coords:
            return Response(
                ErrorResponseSerializer({
                    'success': False,
                    'error': f'Could not geocode finish location: {finish_loc}'
                }).data,
                status=status.HTTP_400_BAD_REQUEST
            )

        logger.info(f"Route request: {start_loc} ({start_coords}) → {finish_loc} ({finish_coords})")

        # Temporarily override optimizer settings if different from defaults
        original_range = fuel_optimizer.vehicle_range
        original_mpg = fuel_optimizer.vehicle_mpg

        if vehicle_range != original_range or vehicle_mpg != original_mpg:
            fuel_optimizer.vehicle_range = vehicle_range
            fuel_optimizer.vehicle_mpg = vehicle_mpg
            fuel_optimizer.tank_capacity = vehicle_range / vehicle_mpg

        try:
            # Run optimization
            result = fuel_optimizer.optimize(start_coords, finish_coords)

            # Restore original settings
            fuel_optimizer.vehicle_range = original_range
            fuel_optimizer.vehicle_mpg = original_mpg
            fuel_optimizer.tank_capacity = original_range / original_mpg

            if not result:
                return Response(
                    ErrorResponseSerializer({
                        'success': False,
                        'error': 'No valid route found. Route may exceed vehicle range or no fuel stations available.'
                    }).data,
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Build response
            response_data = self._build_response(
                start_loc, finish_loc, start_coords, finish_coords,
                result, vehicle_range, vehicle_mpg, time.time() - start_time
            )

            # Save to database for analytics
            self._save_route_query(
                start_loc, finish_loc, start_coords, finish_coords,
                result, vehicle_range, vehicle_mpg, time.time() - start_time
            )

            return Response(response_data, status=status.HTTP_200_OK)

        except Exception as e:
            logger.exception("Route calculation failed")
            return Response(
                ErrorResponseSerializer({
                    'success': False,
                    'error': 'Route calculation failed',
                    'details': str(e)
                }).data,
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def _build_response(
        self,
        start_loc: str,
        finish_loc: str,
        start_coords: tuple,
        finish_coords: tuple,
        result: OptimizationResult,
        vehicle_range: int,
        vehicle_mpg: int,
        processing_time: float
    ) -> dict:
        """Build the API response dictionary."""

        # Format fuel stops
        fuel_stops_data = []
        for stop in result.fuel_stops:
            fuel_stops_data.append({
                'sequence': stop.sequence,
                'station_name': stop.station.name,
                'station_address': stop.station.address,
                'city': stop.station.city,
                'state': stop.station.state,
                'price_per_gallon': str(stop.station.retail_price),
                'distance_from_start_miles': str(round(stop.distance_from_start, 2)),
                'fuel_needed_gallons': str(round(stop.fuel_needed_gallons, 2)),
                'fuel_cost': str(round(stop.fuel_cost, 2)),
                'cumulative_cost': str(round(stop.cumulative_cost, 2)),
                'location': stop.location_on_route,
            })

        return {
            'success': True,
            'start_location': start_loc,
            'finish_location': finish_loc,
            'start_coordinates': [start_coords[0], start_coords[1]],
            'finish_coordinates': [finish_coords[0], finish_coords[1]],
            'total_distance_miles': str(round(result.total_distance_miles, 2)),
            'total_duration_hours': str(round(result.route_result.duration_seconds / 3600, 2)),
            'total_fuel_cost': str(round(result.total_fuel_cost, 2)),
            'fuel_stops_count': len(result.fuel_stops),
            'fuel_stops': fuel_stops_data,
            'route_geometry': result.route_geometry,
            'vehicle_range_miles': vehicle_range,
            'vehicle_mpg': vehicle_mpg,
            'processing_time_ms': int(processing_time * 1000),
        }

    def _save_route_query(
        self,
        start_loc: str,
        finish_loc: str,
        start_coords: tuple,
        finish_coords: tuple,
        result: OptimizationResult,
        vehicle_range: int,
        vehicle_mpg: int,
        processing_time: float
    ):
        """Save route query for analytics."""
        try:
            route_query = RouteQuery.objects.create(
                start_location=start_loc,
                finish_location=finish_loc,
                start_lat=start_coords[0],
                start_lon=start_coords[1],
                finish_lat=finish_coords[0],
                finish_lon=finish_coords[1],
                total_distance_miles=Decimal(str(round(result.total_distance_miles, 2))),
                total_fuel_cost=result.total_fuel_cost,
                fuel_stops_count=len(result.fuel_stops),
                route_geometry=result.route_geometry,
                processing_time_ms=int(processing_time * 1000),
            )

            # Save fuel stops
            for stop in result.fuel_stops:
                FuelStop.objects.create(
                    route_query=route_query,
                    station=stop.station,
                    sequence=stop.sequence,
                    distance_from_start_miles=Decimal(str(round(stop.distance_from_start, 2))),
                    fuel_needed_gallons=Decimal(str(round(stop.fuel_needed_gallons, 2))),
                    fuel_cost=stop.fuel_cost,
                    cumulative_cost=stop.cumulative_cost,
                    location_on_route=stop.location_on_route,
                )

        except Exception as e:
            logger.warning(f"Failed to save route query: {e}")


class RouteDemoView(APIView):
    """Demo page for testing the API."""

    renderer_classes = [TemplateHTMLRenderer]
    template_name = 'routes/demo.html'

    def get(self, request):
        return Response({})


class HealthCheckView(APIView):
    """Health check endpoint."""

    def get(self, request):
        return Response({
            'status': 'healthy',
            'service': 'fuel-route-optimizer',
            'version': '1.0.0'
        })
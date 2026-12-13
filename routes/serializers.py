"""
Serializers for the Fuel Route Optimizer API.
"""
from rest_framework import serializers
from decimal import Decimal


class RouteRequestSerializer(serializers.Serializer):
    """Serializer for route calculation request."""

    # Accept either address strings or coordinates
    start_location = serializers.CharField(
        help_text="Start address (e.g., 'New York, NY') or 'lat,lon' coordinates"
    )
    finish_location = serializers.CharField(
        help_text="Finish address (e.g., 'Los Angeles, CA') or 'lat,lon' coordinates"
    )

    # Optional vehicle parameters (override defaults)
    vehicle_range_miles = serializers.IntegerField(
        required=False,
        min_value=1,
        max_value=1000,
        help_text="Vehicle range in miles (default: 500)"
    )
    vehicle_mpg = serializers.IntegerField(
        required=False,
        min_value=1,
        max_value=50,
        help_text="Vehicle fuel efficiency in MPG (default: 10)"
    )

    def validate_start_location(self, value):
        return value.strip()

    def validate_finish_location(self, value):
        return value.strip()


class FuelStopSerializer(serializers.Serializer):
    """Serializer for a single fuel stop."""

    sequence = serializers.IntegerField()
    station_name = serializers.CharField()
    station_address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    price_per_gallon = serializers.DecimalField(max_digits=10, decimal_places=6)
    distance_from_start_miles = serializers.DecimalField(max_digits=10, decimal_places=2)
    fuel_needed_gallons = serializers.DecimalField(max_digits=8, decimal_places=2)
    fuel_cost = serializers.DecimalField(max_digits=10, decimal_places=2)
    cumulative_cost = serializers.DecimalField(max_digits=10, decimal_places=2)
    location = serializers.DictField(child=serializers.FloatField())  # GeoJSON Point


class RouteResponseSerializer(serializers.Serializer):
    """Serializer for route calculation response."""

    success = serializers.BooleanField()
    message = serializers.CharField(required=False)

    # Route info
    start_location = serializers.CharField()
    finish_location = serializers.CharField()
    start_coordinates = serializers.ListField(
        child=serializers.FloatField(),
        min_length=2,
        max_length=2
    )
    finish_coordinates = serializers.ListField(
        child=serializers.FloatField(),
        min_length=2,
        max_length=2
    )
    total_distance_miles = serializers.DecimalField(max_digits=10, decimal_places=2)
    total_duration_hours = serializers.DecimalField(max_digits=6, decimal_places=2)

    # Fuel optimization
    total_fuel_cost = serializers.DecimalField(max_digits=10, decimal_places=2)
    fuel_stops_count = serializers.IntegerField()
    fuel_stops = FuelStopSerializer(many=True)

    # Map data
    route_geometry = serializers.DictField()  # GeoJSON LineString

    # Metadata
    vehicle_range_miles = serializers.IntegerField()
    vehicle_mpg = serializers.IntegerField()
    processing_time_ms = serializers.IntegerField()


class ErrorResponseSerializer(serializers.Serializer):
    """Serializer for error responses."""

    success = serializers.BooleanField(default=False)
    error = serializers.CharField()
    details = serializers.DictField(required=False)


class StationSerializer(serializers.ModelSerializer):
    """Serializer for FuelStation model (for admin/debug)."""

    class Meta:
        model = 'routes.FuelStation'
        fields = [
            'opis_id', 'name', 'address', 'city', 'state',
            'rack_id', 'retail_price',
            'latitude', 'longitude', 'geocoded_at'
        ]
        read_only_fields = fields


# Import at bottom
from routes.models import FuelStation
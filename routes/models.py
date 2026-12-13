"""
Models for the Fuel Route Optimizer.

Stores fuel station data imported from CSV with geocoded coordinates
for efficient spatial queries during route optimization.
"""
from django.db import models
from django.db.models import Index


class FuelStation(models.Model):
    """
    Represents a fuel station from the OPIS dataset.

    All 8,151 stations are imported from the CSV and geocoded
    at import time for fast spatial lookups during routing.
    """
    opis_id = models.IntegerField(db_index=True, help_text="OPIS Truckstop ID")
    name = models.CharField(max_length=255, help_text="Truckstop Name")
    address = models.TextField(help_text="Full address including highway exits")
    city = models.CharField(max_length=100, db_index=True)
    state = models.CharField(max_length=2, db_index=True, help_text="US state abbreviation")
    rack_id = models.IntegerField(null=True, blank=True, help_text="Rack ID for wholesale pricing")
    retail_price = models.DecimalField(
        max_digits=10,
        decimal_places=6,
        db_index=True,
        help_text="Retail price per gallon in USD"
    )

    # Geocoded coordinates (populated during import)
    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        db_index=True,
        help_text="Latitude coordinate"
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        db_index=True,
        help_text="Longitude coordinate"
    )

    # Metadata
    geocoded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'fuel_stations'
        indexes = [
            Index(fields=['state', 'retail_price'], name='idx_state_price'),
            Index(fields=['latitude', 'longitude'], name='idx_coordinates'),
            Index(fields=['opis_id'], name='idx_opis_id'),
        ]
        ordering = ['state', 'city', 'name']
        verbose_name = 'Fuel Station'
        verbose_name_plural = 'Fuel Stations'

    def __str__(self):
        return f"{self.name} - {self.city}, {self.state} (${self.retail_price}/gal)"

    @property
    def has_coordinates(self):
        """Check if station has been geocoded."""
        return self.latitude is not None and self.longitude is not None

    @property
    def coordinates(self):
        """Return (lat, lon) tuple if available."""
        if self.has_coordinates:
            return (float(self.latitude), float(self.longitude))
        return None


class RouteQuery(models.Model):
    """
    Logs route queries for analytics and caching.
    """
    start_location = models.CharField(max_length=500)
    finish_location = models.CharField(max_length=500)
    start_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    start_lon = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    finish_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    finish_lon = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    # Results
    total_distance_miles = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    total_fuel_cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    fuel_stops_count = models.IntegerField(default=0)

    # Route geometry (GeoJSON LineString)
    route_geometry = models.JSONField(null=True, blank=True)

    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    processing_time_ms = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = 'route_queries'
        ordering = ['-created_at']
        indexes = [
            Index(fields=['-created_at'], name='idx_route_created'),
        ]

    def __str__(self):
        return f"Route: {self.start_location} → {self.finish_location}"


class FuelStop(models.Model):
    """
    Represents a fuel stop in a calculated route.
    """
    route_query = models.ForeignKey(
        RouteQuery,
        on_delete=models.CASCADE,
        related_name='fuel_stops'
    )
    station = models.ForeignKey(
        FuelStation,
        on_delete=models.CASCADE,
        related_name='route_stops'
    )
    sequence = models.IntegerField(help_text="Order of stop in route (0 = first stop)")

    # Calculated values
    distance_from_start_miles = models.DecimalField(max_digits=10, decimal_places=2)
    fuel_needed_gallons = models.DecimalField(max_digits=8, decimal_places=2)
    fuel_cost = models.DecimalField(max_digits=10, decimal_places=2)
    cumulative_cost = models.DecimalField(max_digits=10, decimal_places=2)

    # Geometry
    location_on_route = models.JSONField(
        help_text="GeoJSON Point where route reaches this station"
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'fuel_stops'
        ordering = ['route_query', 'sequence']
        unique_together = ['route_query', 'sequence']

    def __str__(self):
        return f"Stop {self.sequence}: {self.station.name} (${self.fuel_cost})"
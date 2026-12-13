"""
Django Admin configuration for Fuel Route Optimizer.
"""
from django.contrib import admin
from routes.models import FuelStation, RouteQuery, FuelStop


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = ['opis_id', 'name', 'city', 'state', 'retail_price', 'has_coordinates', 'geocoded_at']
    list_filter = ['state', 'geocoded_at']
    search_fields = ['opis_id', 'name', 'city', 'address']
    readonly_fields = ['created_at', 'updated_at', 'geocoded_at', 'has_coordinates']
    list_per_page = 50
    ordering = ['state', 'city', 'name']

    def has_coordinates(self, obj):
        return obj.has_coordinates
    has_coordinates.boolean = True
    has_coordinates.short_description = 'Geocoded'


@admin.register(RouteQuery)
class RouteQueryAdmin(admin.ModelAdmin):
    list_display = ['id', 'start_location', 'finish_location', 'total_distance_miles',
                    'total_fuel_cost', 'fuel_stops_count', 'created_at']
    list_filter = ['created_at']
    search_fields = ['start_location', 'finish_location']
    readonly_fields = ['created_at', 'route_geometry']
    list_per_page = 20
    ordering = ['-created_at']


@admin.register(FuelStop)
class FuelStopAdmin(admin.ModelAdmin):
    list_display = ['route_query', 'sequence', 'station', 'distance_from_start_miles',
                    'fuel_cost', 'cumulative_cost']
    list_filter = ['route_query__created_at']
    search_fields = ['station__name', 'route_query__start_location']
    readonly_fields = ['created_at']
    list_per_page = 50
"""
Geocoding service using Nominatim (OpenStreetMap).

Free, no API key required. Rate limited to 1 request/second.
Caches results in database to avoid repeated lookups.
"""
import time
import logging
from typing import Optional, Tuple, List
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from routes.models import FuelStation

logger = logging.getLogger(__name__)


@dataclass
class GeocodeResult:
    """Result of a geocoding request."""
    latitude: float
    longitude: float
    display_name: str
    confidence: float  # 0-1, higher is better


class GeocodingService:
    """
    Service for geocoding addresses using Nominatim.

    Features:
    - Rate limiting (1 req/sec) to respect Nominatim policy
    - Caching in Redis/Django cache
    - Batch geocoding for fuel station imports
    - Address formatting for US addresses
    """

    def __init__(self):
        self.base_url = getattr(settings, 'FUEL_OPTIMIZER', {}).get(
            'NOMINATIM_BASE_URL',
            'https://nominatim.openstreetmap.org'
        )
        self.rate_limit = getattr(settings, 'FUEL_OPTIMIZER', {}).get(
            'GEOCODING_RATE_LIMIT',
            1.0
        )
        self._last_request_time = 0
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'FuelRouteOptimizer/1.0 (contact@example.com)'
        })

    def _rate_limit(self):
        """Enforce rate limiting between requests."""
        elapsed = time.time() - self._last_request_time
        if elapsed < self.rate_limit:
            time.sleep(self.rate_limit - elapsed)
        self._last_request_time = time.time()

    def _build_address_query(self, station: FuelStation) -> str:
        """Build a search query from station address fields."""
        parts = []

        # Use address if available (often has highway exit info)
        if station.address:
            parts.append(station.address)

        # Add city, state
        if station.city:
            parts.append(station.city)
        if station.state:
            parts.append(station.state)

        # Add country
        parts.append("USA")

        return ", ".join(parts)

    def geocode_address(self, address: str) -> Optional[GeocodeResult]:
        """
        Geocode a single address string.

        Args:
            address: Full address string

        Returns:
            GeocodeResult or None if not found
        """
        cache_key = f"geocode:{address}"
        cached = cache.get(cache_key)
        if cached:
            logger.debug(f"Cache hit for: {address}")
            return GeocodeResult(**cached)

        self._rate_limit()

        params = {
            'q': address,
            'format': 'json',
            'limit': 1,
            'countrycodes': 'us',  # Restrict to US
            'addressdetails': 1,
        }

        try:
            response = self.session.get(
                f"{self.base_url}/search",
                params=params,
                timeout=10
            )
            response.raise_for_status()
            results = response.json()

            if not results:
                logger.warning(f"No results for address: {address}")
                return None

            result = results[0]
            geocode_result = GeocodeResult(
                latitude=float(result['lat']),
                longitude=float(result['lon']),
                display_name=result.get('display_name', address),
                confidence=float(result.get('importance', 0.5))
            )

            # Cache for 30 days
            cache.set(cache_key, geocode_result.__dict__, 60 * 60 * 24 * 30)
            return geocode_result

        except requests.RequestException as e:
            logger.error(f"Geocoding request failed for '{address}': {e}")
            return None
        except (KeyError, ValueError) as e:
            logger.error(f"Failed to parse geocoding response for '{address}': {e}")
            return None

    def geocode_station(self, station: FuelStation) -> Optional[GeocodeResult]:
        """
        Geocode a fuel station using its address fields.

        Args:
            station: FuelStation instance

        Returns:
            GeocodeResult or None
        """
        address = self._build_address_query(station)
        return self.geocode_address(address)

    def reverse_geocode(self, lat: float, lon: float) -> Optional[str]:
        """
        Reverse geocode coordinates to address.

        Args:
            lat: Latitude
            lon: Longitude

        Returns:
            Formatted address string or None
        """
        cache_key = f"reverse_geocode:{lat}:{lon}"
        cached = cache.get(cache_key)
        if cached:
            return cached

        self._rate_limit()

        params = {
            'lat': lat,
            'lon': lon,
            'format': 'json',
            'addressdetails': 1,
        }

        try:
            response = self.session.get(
                f"{self.base_url}/reverse",
                params=params,
                timeout=10
            )
            response.raise_for_status()
            result = response.json()

            address = result.get('display_name', '')
            cache.set(cache_key, address, 60 * 60 * 24 * 30)
            return address

        except requests.RequestException as e:
            logger.error(f"Reverse geocoding failed for ({lat}, {lon}): {e}")
            return None

    def batch_geocode_stations(
        self,
        stations: List[FuelStation],
        progress_callback=None
    ) -> dict:
        """
        Batch geocode multiple stations with progress tracking.

        Args:
            stations: List of FuelStation instances without coordinates
            progress_callback: Optional function(current, total, station_name)

        Returns:
            Dict with 'success', 'failed', 'skipped' counts
        """
        results = {'success': 0, 'failed': 0, 'skipped': 0}

        for i, station in enumerate(stations):
            if progress_callback:
                progress_callback(i + 1, len(stations), station.name)

            # Skip if already geocoded
            if station.has_coordinates:
                results['skipped'] += 1
                continue

            result = self.geocode_station(station)
            if result:
                station.latitude = result.latitude
                station.longitude = result.longitude
                station.geocoded_at = timezone.now()
                station.save(update_fields=['latitude', 'longitude', 'geocoded_at'])
                results['success'] += 1
                logger.info(f"Geocoded: {station.name} ({result.latitude}, {result.longitude})")
            else:
                results['failed'] += 1
                logger.warning(f"Failed to geocode: {station.name}")

        return results


# Singleton instance
geocoding_service = GeocodingService()


# Import at bottom to avoid circular imports
from django.utils import timezone
"""
Geocoding service using Nominatim (OpenStreetMap).

Free, no API key required. Rate limited to 1 request/second.
Caches results in database to avoid repeated lookups.
Includes fallback coordinates for major US cities when Nominatim is blocked.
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


# Fallback coordinates for major US cities (lat, lon)
# Used when Nominatim is unavailable (e.g., blocked on cloud providers)
FALLBACK_CITY_COORDS = {
    # Format: "city, state": (lat, lon)
    "chicago, il": (41.8781, -87.6298),
    "denver, co": (39.7392, -104.9903),
    "new york, ny": (40.7128, -74.0060),
    "los angeles, ca": (34.0522, -118.2437),
    "houston, tx": (29.7604, -95.3698),
    "phoenix, az": (33.4484, -112.0740),
    "philadelphia, pa": (39.9526, -75.1652),
    "san antonio, tx": (29.4241, -98.4936),
    "san diego, ca": (32.7157, -117.1611),
    "dallas, tx": (32.7767, -96.7970),
    "san jose, ca": (37.3382, -121.8863),
    "austin, tx": (30.2672, -97.7431),
    "jacksonville, fl": (30.3322, -81.6557),
    "fort worth, tx": (32.7555, -97.3308),
    "columbus, oh": (39.9612, -82.9988),
    "charlotte, nc": (35.2271, -80.8431),
    "san francisco, ca": (37.7749, -122.4194),
    "indianapolis, in": (39.7684, -86.1581),
    "seattle, wa": (47.6062, -122.3321),
    "washington, dc": (38.9072, -77.0369),
    "boston, ma": (42.3601, -71.0589),
    "nashville, tn": (36.1627, -86.7816),
    "baltimore, md": (39.2904, -76.6122),
    "oklahoma city, ok": (35.4676, -97.5164),
    "portland, or": (45.5152, -122.6784),
    "las vegas, nv": (36.1699, -115.1398),
    "detroit, mi": (42.3314, -83.0458),
    "memphis, tn": (35.1495, -90.0490),
    "louisville, ky": (38.2527, -85.7585),
    "milwaukee, wi": (43.0389, -87.9065),
    "albuquerque, nm": (35.0844, -106.6504),
    "tucson, az": (32.2226, -110.9747),
    "fresno, ca": (36.7378, -119.7871),
    "sacramento, ca": (38.5816, -121.4944),
    "kansas city, mo": (39.0997, -94.5786),
    "long beach, ca": (33.7701, -118.1937),
    "mesa, az": (33.4152, -111.8315),
    "atlanta, ga": (33.7490, -84.3880),
    "colorado springs, co": (38.8339, -104.8214),
    "raleigh, nc": (35.7796, -78.6382),
    "omaha, ne": (41.2565, -95.9345),
    "miami, fl": (25.7617, -80.1918),
    "oakland, ca": (37.8044, -122.2712),
    "minneapolis, mn": (44.9778, -93.2650),
    "tulsa, ok": (36.1540, -95.9928),
    "cleveland, oh": (41.4993, -81.6944),
    "wichita, ks": (37.6872, -97.3301),
    "arlington, tx": (32.7357, -97.1081),
    "new orleans, la": (29.9511, -90.0715),
    "bakersfield, ca": (35.3733, -119.0187),
    "tampa, fl": (27.9506, -82.4572),
    "honolulu, hi": (21.3099, -157.8581),
    "anaheim, ca": (33.8366, -117.9143),
    "aurora, co": (39.7294, -104.8319),
    "santa ana, ca": (33.7455, -117.8677),
    "corpus christi, tx": (27.8006, -97.3964),
    "riverside, ca": (33.9533, -117.3962),
    "lexington, ky": (38.0406, -84.5037),
    "stockton, ca": (37.9577, -121.2908),
    "henderson, nv": (36.0395, -114.9817),
    "saint paul, mn": (44.9537, -93.0900),
    "cincinnati, oh": (39.1031, -84.5120),
    "pittsburgh, pa": (40.4406, -79.9959),
    "greensboro, nc": (36.0726, -79.7920),
    "anchorage, ak": (61.2181, -149.9003),
    "plano, tx": (33.0198, -96.6989),
    "lincoln, ne": (40.8136, -96.7026),
    "orlando, fl": (28.5383, -81.3792),
    "irvine, ca": (33.6846, -117.8265),
    "newark, nj": (40.7357, -74.1724),
    "toledo, oh": (41.6528, -83.5379),
    "durham, nc": (35.9940, -78.8986),
    "chula vista, ca": (32.6401, -117.0842),
    "fort wayne, in": (41.1306, -85.1289),
    "jersey city, nj": (40.7282, -74.0776),
    "st. petersburg, fl": (27.7731, -82.6400),
    "lubbock, tx": (33.5779, -101.8552),
    "madison, wi": (43.0731, -89.4012),
    "gilbert, az": (33.3528, -111.7890),
    "reno, nv": (39.5296, -119.8138),
    "norfolk, va": (36.8468, -76.2859),
    "winston-salem, nc": (36.0999, -80.2442),
    "glendale, az": (33.5387, -112.1860),
    "hialeah, fl": (25.8576, -80.2781),
    "garland, tx": (32.9126, -96.6389),
    "chandler, az": (33.3062, -111.8413),
    "laredo, tx": (27.5306, -99.4803),
    "frisco, tx": (33.1507, -96.8236),

    # I-80 Corridor (NY to SF/LA) - critical for cross-country routes
    "newark, nj": (40.7357, -74.1724),
    "jersey city, nj": (40.7282, -74.0776),
    "paterson, nj": (40.9168, -74.1718),
    "elizabeth, nj": (40.6640, -74.2107),
    "edison, nj": (40.5187, -74.4119),
    "new brunswick, nj": (40.4862, -74.4518),
    "princeton, nj": (40.3487, -74.6590),
    "trenton, nj": (40.2206, -74.7585),
    "philadelphia, pa": (39.9526, -75.1652),
    "lancaster, pa": (40.0379, -76.3055),
    "harrisburg, pa": (40.2732, -76.8867),
    "lewistown, pa": (40.5987, -77.5743),
    "state college, pa": (40.7934, -77.8600),
    "clearfield, pa": (41.0251, -78.4396),
    "dubois, pa": (41.1181, -78.7589),
    "sharon, pa": (41.2398, -80.5009),
    "youngstown, oh": (41.0998, -80.6495),
    "warren, oh": (41.2376, -80.8184),
    "akron, oh": (41.0814, -81.5190),
    "cleveland, oh": (41.4993, -81.6944),
    "elyria, oh": (41.3684, -82.1077),
    "toledo, oh": (41.6528, -83.5379),
    "south bend, in": (41.6834, -86.2500),
    "elkhart, in": (41.6834, -85.9767),
    "gary, in": (41.5934, -87.3464),
    "joliet, il": (41.5250, -88.0817),
    "chicago, il": (41.8781, -87.6298),
    "des moines, ia": (41.5868, -93.6250),
    "amana, ia": (41.8097, -91.9475),
    "iowa city, ia": (41.6611, -91.5302),
    "davenport, ia": (41.5236, -90.5776),
    "moline, il": (41.5067, -90.5151),
    "omaha, ne": (41.2565, -95.9345),
    "lincoln, ne": (40.8136, -96.7026),
    "york, ne": (40.8670, -97.5920),
    "grand island, ne": (40.9264, -98.3420),
    "kearney, ne": (40.6995, -99.0817),
    "north platte, ne": (41.1339, -100.7654),
    "sidney, ne": (41.1394, -102.9789),
    "cheyenne, wy": (41.1399, -104.8202),
    "laramie, wy": (41.3114, -105.5911),
    "rawlins, wy": (41.7911, -107.2386),
    "rock springs, wy": (41.5872, -109.2025),
    "evanston, wy": (41.2683, -110.9636),
    "salt lake city, ut": (40.7608, -111.8910),
    "toole, ut": (40.5805, -112.3005),
    "wendover, ut": (40.7380, -114.0389),
    "west wendover, nv": (40.7380, -114.0389),
    "elko, nv": (40.8324, -115.7631),
    "winnemucca, nv": (40.9729, -117.7356),
    "lovelock, nv": (40.1780, -118.4734),
    "ferndale, nv": (40.5738, -118.8569),
    "reno, nv": (39.5296, -119.8138),
    "sparks, nv": (39.5349, -119.7527),
    "truckee, ca": (39.3280, -120.1833),
    "auburn, ca": (38.8966, -121.0769),
    "roseville, ca": (38.7516, -121.2880),
    "sacramento, ca": (38.5816, -121.4944),
    "davis, ca": (38.5449, -121.7405),
    "vacaville, ca": (38.3566, -121.9877),
    "fairfield, ca": (38.2494, -122.0400),
    "vallejo, ca": (38.1041, -122.2566),
    "richmond, ca": (37.9358, -122.3478),
    "berkeley, ca": (37.8716, -122.2727),
    "oakland, ca": (37.8044, -122.2712),
    "san francisco, ca": (37.7749, -122.4194),
    "san jose, ca": (37.3382, -121.8863),
    "los angeles, ca": (34.0522, -118.2437),

    # I-70 Corridor (alternate cross-country)
    "columbus, oh": (39.9612, -82.9988),
    "springfield, oh": (39.9242, -83.8088),
    "dayton, oh": (39.7589, -84.1916),
    "richmond, in": (39.8289, -84.8903),
    "indianapolis, in": (39.7684, -86.1581),
    "terre haute, in": (39.4667, -87.4139),
    "effingham, il": (39.1200, -88.5433),
    "st louis, mo": (38.6270, -90.1994),
    "columbia, mo": (38.9517, -92.3341),
    "kansas city, mo": (39.0997, -94.5786),
    "topeka, ks": (39.0558, -95.6890),
    "manhattan, ks": (39.1836, -96.5717),
    "salina, ks": (38.8403, -97.6114),
    "hays, ks": (38.8792, -99.3267),
    "colby, ks": (39.3950, -101.0464),
    "limon, co": (39.2636, -103.6925),
    "denver, co": (39.7392, -104.9903),
    "grand junction, co": (39.0639, -108.5507),
    "green river, ut": (38.9956, -110.1630),
    "richfield, ut": (38.7705, -112.0803),
    "cove fort, ut": (38.6008, -112.5914),
    "beaver, ut": (38.2744, -112.6419),
    "cedar city, ut": (37.6775, -113.0619),
    "st george, ut": (37.1042, -113.5841),
    "las vegas, nv": (36.1699, -115.1398),
    "barstow, ca": (34.8958, -117.0173),
    "san bernardino, ca": (34.1083, -117.2898),
    "riverside, ca": (33.9533, -117.3962),
    "pomona, ca": (34.0551, -117.7523),
    "los angeles, ca": (34.0522, -118.2437),

    # I-40 Corridor (southern cross-country)
    "wilmington, nc": (34.2257, -77.9447),
    "raleigh, nc": (35.7796, -78.6382),
    "durham, nc": (35.9940, -78.8986),
    "greensboro, nc": (36.0726, -79.7920),
    "winston-salem, nc": (36.0999, -80.2442),
    "statesville, nc": (35.7826, -80.8879),
    "asheville, nc": (35.5951, -82.5515),
    "knoxville, tn": (35.9606, -83.9207),
    "nashville, tn": (36.1627, -86.7816),
    "memphis, tn": (35.1495, -90.0490),
    "little rock, ar": (34.7465, -92.2896),
    "fort smith, ar": (35.3859, -94.3985),
    "oklahoma city, ok": (35.4676, -97.5164),
    "amarillo, tx": (35.2211, -101.8313),
    "albuquerque, nm": (35.0844, -106.6504),
    "flagstaff, az": (35.1981, -111.6481),
    "kingman, az": (35.1894, -114.0531),
    "needles, ca": (34.8481, -114.6142),
    "barstow, ca": (34.8958, -117.0173),
    "los angeles, ca": (34.0522, -118.2437),
}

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

        # Check fallback coordinates first (for cloud deployments where Nominatim is blocked)
        address_lower = address.lower().strip()
        if address_lower in FALLBACK_CITY_COORDS:
            lat, lon = FALLBACK_CITY_COORDS[address_lower]
            geocode_result = GeocodeResult(
                latitude=lat,
                longitude=lon,
                display_name=address,
                confidence=0.9  # High confidence for known cities
            )
            logger.info(f"Using fallback coordinates for: {address}")
            cache.set(cache_key, geocode_result.__dict__, 60 * 60 * 24 * 30)
            return geocode_result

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
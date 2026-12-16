#!/bin/sh
set -e

echo "=== ENTRYPOINT START ==="

echo "Running database migrations..."
python manage.py migrate --noinput

# Import ALL fuel prices (no limit - get all 8151 stations)
echo "Checking fuel stations..."
STATION_COUNT=$(python manage.py shell -c "from routes.models import FuelStation; print(FuelStation.objects.count())" 2>/dev/null || echo "0")
if [ "$STATION_COUNT" -lt 8000 ]; then
    echo "Found $STATION_COUNT fuel stations. Importing ALL data (without geocoding for speed)..."
    python manage.py import_fuel_prices --no-geocode
else
    echo "Found $STATION_COUNT fuel stations. Skipping import."
fi

# Apply fallback coordinates to stations without lat/lon
echo "Applying fallback coordinates to stations..."
python manage.py shell -c "
from routes.models import FuelStation
from routes.services.geocoding import FALLBACK_CITY_COORDS
updated = 0
for station in FuelStation.objects.filter(latitude__isnull=True).iterator():
    key = f'{station.city.lower()}, {station.state.lower()}'
    if key in FALLBACK_CITY_COORDS:
        lat, lon = FALLBACK_CITY_COORDS[key]
        station.latitude = lat
        station.longitude = lon
        station.save(update_fields=['latitude', 'longitude'])
        updated += 1
        if updated % 100 == 0:
            print(f'Updated {updated} stations...')
print(f'Total updated with fallback coordinates: {updated}')
"

echo "Collecting static files..."
python manage.py collectstatic --noinput

echo "Starting gunicorn..."
exec gunicorn fuel_route_optimizer.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 120
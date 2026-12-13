#!/bin/sh
set -e

echo "=== ENTRYPOINT START ==="

echo "Running database migrations..."
python manage.py migrate --noinput

# Import fuel prices if table is empty (one-time setup)
echo "Checking fuel stations..."
STATION_COUNT=$(python manage.py shell -c "from routes.models import FuelStation; print(FuelStation.objects.count())" 2>/dev/null || echo "0")
if [ "$STATION_COUNT" = "0" ]; then
    echo "No fuel stations found. Importing data (without geocoding for speed)..."
    python manage.py import_fuel_prices --no-geocode --limit 2000
else
    echo "Found $STATION_COUNT fuel stations. Skipping import."
fi

echo "Collecting static files..."
python manage.py collectstatic --noinput

echo "Starting gunicorn..."
exec gunicorn fuel_route_optimizer.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 120
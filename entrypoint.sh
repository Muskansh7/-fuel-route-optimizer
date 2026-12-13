#!/bin/sh
set -e

echo "=== ENTRYPOINT START ==="
echo "Current directory: $(pwd)"
echo "Files in /app: $(ls -la /app)"
echo "Files in /app/routes: $(ls -la /app/routes)"
echo "Files in /app/routes/migrations: $(ls -la /app/routes/migrations)"

echo "Running database migrations..."
python manage.py showmigrations --verbosity=2
python manage.py migrate --noinput --verbosity=2

echo "Collecting static files..."
python manage.py collectstatic --noinput

echo "Starting gunicorn..."
exec gunicorn fuel_route_optimizer.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 120
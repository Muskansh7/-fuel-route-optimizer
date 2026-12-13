#!/bin/sh
set -e

echo "Running database migrations..."
python manage.py showmigrations
python manage.py migrate --noinput --verbosity=2

echo "Collecting static files..."
python manage.py collectstatic --noinput

echo "Starting gunicorn..."
exec gunicorn fuel_route_optimizer.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 120
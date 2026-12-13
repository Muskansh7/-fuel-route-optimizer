# Fuel Route Optimizer

A Django REST API that calculates optimal fuel stops for routes across the USA, minimizing total fuel cost based on real fuel prices from 8,151 truck stops.

## Features

- **Route Calculation**: Uses OSRM (OpenStreetMap) for free, fast routing
- **Fuel Optimization**: Dijkstra's algorithm finds globally optimal fuel stops
- **Real Fuel Prices**: 8,151 stations from OPIS dataset with geocoded coordinates
- **Vehicle Config**: Default 500-mile range, 10 MPG (customizable)
- **Single API Call**: One OSRM call per route request
- **Interactive Demo**: Web interface with Leaflet map visualization

## Quick Start

### 1. Clone and Setup

```bash
cd fuel_route_optimizer
python -m venv venv
venv\Scripts\activate  # Windows
# source venv/bin/activate  # Linux/Mac

pip install -r requirements.txt
cp .env.example .env
# Edit .env with your settings
```

### 2. Initialize Database

```bash
python manage.py migrate
python manage.py createsuperuser  # Optional admin user
```

### 3. Import Fuel Prices

```bash
# Copy CSV to project root first
copy C:\Users\shour\Downloads\fuel-prices-for-be-assessment.csv .

# Full import with geocoding (takes ~2-3 hours for all 8,151 stations)
python manage.py import_fuel_prices

# Or test with first 100 stations
python manage.py import_fuel_prices --limit 100

# Import without geocoding (fast, but routing won't work)
python manage.py import_fuel_prices --no-geocode

# Geocode existing stations later
python manage.py import_fuel_prices --geocode-only --batch-size 50
```

### 4. Run Server

```bash
python manage.py runserver
```

Visit `http://localhost:8000/demo/` for the interactive demo, or `http://localhost:8000/api/route/` for the API.

## API Usage

### Calculate Route

```bash
curl -X POST http://localhost:8000/api/route/ \
  -H "Content-Type: application/json" \
  -d '{
    "start_location": "New York, NY",
    "finish_location": "Los Angeles, CA",
    "vehicle_range_miles": 500,
    "vehicle_mpg": 10
  }'
```

### Request Parameters

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `start_location` | string | Yes | - | Address or "lat,lon" |
| `finish_location` | string | Yes | - | Address or "lat,lon" |
| `vehicle_range_miles` | integer | No | 500 | Max distance per tank |
| `vehicle_mpg` | integer | No | 10 | Fuel efficiency |

### Response Format

```json
{
  "success": true,
  "start_location": "New York, NY",
  "finish_location": "Los Angeles, CA",
  "start_coordinates": [40.7128, -74.0060],
  "finish_coordinates": [34.0522, -118.2437],
  "total_distance_miles": "2789.45",
  "total_duration_hours": "41.23",
  "total_fuel_cost": "837.42",
  "fuel_stops_count": 5,
  "fuel_stops": [
    {
      "sequence": 0,
      "station_name": "PILOT TRAVEL CENTER #123",
      "station_address": "I-80, EXIT 123",
      "city": "Omaha",
      "state": "NE",
      "price_per_gallon": "3.159000",
      "distance_from_start_miles": "485.20",
      "fuel_needed_gallons": "48.52",
      "fuel_cost": "153.28",
      "cumulative_cost": "153.28",
      "location": {"type": "Point", "coordinates": [-95.93, 41.25]}
    }
  ],
  "route_geometry": {"type": "LineString", "coordinates": [[-74.006, 40.7128], ...]},
  "vehicle_range_miles": 500,
  "vehicle_mpg": 10,
  "processing_time_ms": 1250
}
```

## Architecture

### Free APIs Used

| Service | Purpose | Cost | Rate Limit |
|---------|---------|------|------------|
| **Nominatim** | Geocoding addresses → coordinates | Free | 1 req/sec |
| **OSRM Demo** | Routing (start → finish) | Free | Generous |

### Fuel Optimization Algorithm

1. **Get Route**: Single OSRM call returns full route geometry + distance
2. **Find Candidates**: Sample route every 50 miles, find stations within 10 miles
3. **Build Graph**: Nodes = start + stations + end; Edges = reachable pairs (≤500 mi)
4. **Weight Edges**: Cost = (distance / MPG) × price at source station
5. **Dijkstra**: Find minimum-cost path from start to end
6. **Reconstruct**: Output fuel stops with prices, gallons, cumulative cost

This guarantees **globally optimal** solution for the given station set.

### Performance Optimizations

- **Pre-geocode all stations** at import (one-time cost)
- **Spatial DB queries** with bounding boxes
- **Single OSRM call** per request
- **In-memory price lookup** for nearby stations
- **Django cache** for repeated routes (1 hour TTL)

## Project Structure

```
fuel_route_optimizer/
├── fuel_route_optimizer/     # Django project settings
├── routes/                   # Main app
│   ├── models.py             # FuelStation, RouteQuery, FuelStop
│   ├── views.py              # API endpoints
│   ├── serializers.py        # DRF serializers
│   ├── admin.py              # Django admin
│   ├── urls.py               # URL routing
│   ├── services/
│   │   ├── geocoding.py      # Nominatim geocoding
│   │   ├── routing.py        # OSRM routing
│   │   ├── fuel_optimizer.py # Dijkstra optimization
│   │   └── fuel_importer.py  # CSV import
│   └── management/commands/
│       └── import_fuel_prices.py
├── templates/routes/demo.html # Interactive demo page
├── requirements.txt
├── manage.py
└── .env.example
```

## Management Commands

```bash
# Full import with geocoding
python manage.py import_fuel_prices

# Test import (first 100 rows)
python manage.py import_fuel_prices --limit 100

# Skip geocoding (fast import)
python manage.py import_fuel_prices --no-geocode

# Geocode existing stations in batches
python manage.py import_fuel_prices --geocode-only --batch-size 100

# Show database stats
python manage.py import_fuel_prices --stats
```

## Testing

```bash
# Run tests
python manage.py test routes

# Test specific route
curl -X POST http://localhost:8000/api/route/ \
  -H "Content-Type: application/json" \
  -d '{"start_location": "Chicago, IL", "finish_location": "Denver, CO"}'
```

## Deployment Notes

1. **Database**: Use PostgreSQL for production
2. **Caching**: Add Redis for route caching
3. **OSRM**: Host your own OSRM instance for production reliability
4. **Nominatim**: Consider self-hosting for high volume
5. **Static Files**: Run `collectstatic` for production
6. **Gunicorn**: Use with Nginx reverse proxy

## License

MIT License - Built for Spotter Backend Django Engineer Assessment
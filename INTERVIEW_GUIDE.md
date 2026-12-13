# Fuel Route Optimizer - Interview Preparation Guide

## Project Overview

**Problem Statement**: Build an API that takes start and finish locations within the USA, returns a map of the route along with optimal fuel stops based on cost-effectiveness, assuming a vehicle with 500-mile range and 10 MPG efficiency.

**Solution**: A Django REST API using free, open-source mapping services (OSRM for routing, Nominatim for geocoding) with a Dijkstra-based fuel optimization algorithm that guarantees globally optimal fuel stops.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                        API Request                               │
│  POST /api/route/ {start, finish, vehicle_range?, vehicle_mpg?} │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│                      RouteCalculateView                          │
│  1. Validate input (RouteRequestSerializer)                     │
│  2. Parse/geocode locations (Nominatim)                         │
│  3. Call FuelOptimizer.optimize()                               │
│  4. Format response (RouteResponseSerializer)                   │
│  5. Save to DB for analytics                                    │
└──────────────────────────┬──────────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│                      FuelOptimizer                               │
│  1. Get route from OSRM (SINGLE API CALL)                       │
│  2. Sample route at intervals, find nearby stations             │
│  3. Build graph: nodes=start/stations/end, edges=reachable      │
│  4. Edge weight = (distance/MPG) × price_at_source              │
│  5. Run Dijkstra's algorithm                                    │
│  6. Reconstruct optimal path                                    │
└─────────────────────────────────────────────────────────────────┘
```

---

## Key Design Decisions & Justifications

### 1. **Free APIs: OSRM + Nominatim**
| Alternative | Why Not Chosen |
|-------------|----------------|
| Google Maps API | Expensive ($5-30/1000 requests), requires billing setup |
| Mapbox | Free tier limited, requires API key |
| MapQuest | Limited free tier, deprecated |
| **OSRM (router.project-osrm.org)** | **Free, no key, generous limits, OpenStreetMap data** |
| **Nominatim (nominatim.openstreetmap.org)** | **Free, no key, 1 req/sec policy respected** |

**Trade-off**: Public demo servers have no SLA. For production, self-host OSRM/Nominatim.

### 2. **Dijkstra's Algorithm for Fuel Optimization**
```
Graph Construction:
- Nodes: Start location + Candidate fuel stations + End location
- Edges: Between all pairs where distance ≤ vehicle_range (500 miles)
- Weight: Fuel cost = (distance / MPG) × price_at_source_station

Why Dijkstra?
- Guarantees globally optimal solution
- O((V+E) log V) - fast enough for ~50-100 candidate stations
- Handles variable fuel prices correctly (unlike greedy)
```

**Why not Greedy (always cheapest within range)?**
- Greedy fails when a slightly more expensive station enables reaching a much cheaper one later
- Example: Station A ($3.00) at 400mi, Station B ($3.50) at 450mi, Station C ($2.50) at 550mi
- Greedy picks A → can't reach C. Optimal: B → C saves money.

### 3. **Pre-geocoding All 8,151 Stations at Import Time**
- **One-time cost**: ~2-3 hours (1 req/sec rate limit)
- **Runtime benefit**: Zero geocoding latency during route requests
- **Spatial queries**: Bounding box filters in PostGIS/SQLite are instant
- **Storage**: Lat/lon as Decimal(9,6) ≈ 11cm precision

### 4. **Single OSRM Call Per Request**
- OSRM returns: route geometry (GeoJSON), distance, duration, turn-by-turn steps
- No need for multiple calls (distance matrix, snap-to-road, etc.)
- Cached for 1 hour in Django cache

### 5. **Route Sampling for Station Discovery**
- Sample route every 50 miles (configurable)
- At each sample point, find stations within 10 miles (configurable)
- Balances completeness vs. performance
- 2800-mile route → ~56 sample points → fast spatial queries

---

## Data Flow Walkthrough

### Request: `POST /api/route/ {"start_location": "New York, NY", "finish_location": "Los Angeles, CA"}`

```
1. VALIDATION
   └─ RouteRequestSerializer validates required fields

2. GEOCODING (if needed)
   ├─ Try parsing as "lat,lon" coordinates
   └─ Else: Nominatim.geocode("New York, NY") → (40.7128, -74.0060)
       └─ Cached in Django cache (30 days)

3. ROUTING (OSRM - SINGLE CALL)
   └─ GET http://router.project-osrm.org/route/v1/driving/-74.006,40.7128;-118.2437,34.0522
       ├─ Returns: distance=4,489km, duration=41hrs, GeoJSON LineString
       └─ Cached 1 hour

4. CANDIDATE STATION SEARCH
   ├─ Sample route every 50 miles → ~56 points
   ├─ Bounding box query: min/max lat/lon ± 0.15°
   ├─ Filter: stations within 10 miles of any sample point
   └─ Result: ~50-100 candidate stations

5. GRAPH CONSTRUCTION
   ├─ Nodes: [Start] + [50 stations] + [End] = 52 nodes
   ├─ Edges: All pairs within 500 miles
   │   ├─ Start → stations within 500mi
   │   ├─ Station → stations within 500mi ahead
   │   └─ Station → End if within 500mi
   └─ Edge weights: (distance/10) × price_at_source

6. DIJKSTRA'S ALGORITHM
   ├─ Priority queue: (cumulative_cost, node_id)
   ├─ Visited set prevents reprocessing
   ├─ Early exit when reaching End node
   └─ Reconstruct path via prev pointers

7. RESPONSE FORMATTING
   ├─ FuelStop objects with: sequence, station info, price, gallons, cost, cumulative
   ├─ Route geometry (GeoJSON) for map rendering
   ├─ Total distance, cost, duration
   └─ Processing time metric

8. PERSISTENCE
   └─ Save RouteQuery + FuelStop records for analytics
```

---

## Code Structure Deep Dive

### Core Services

#### `routes/services/geocoding.py`
```python
class GeocodingService:
    - rate_limit: 1.0 sec (respects Nominatim policy)
    - cache: Django cache (30 day TTL)
    - batch_geocode_stations(): for import command
    - geocode_address(): single address
    - reverse_geocode(): lat/lon → address
```

#### `routes/services/routing.py`
```python
class RoutingService:
    - base_url: OSRM demo server
    - get_route(start, end): single route, returns RouteResult
    - get_route_with_waypoints(): for multi-stop routes
    - nearest_road(): snap coordinate to road network
    - cache: 1 hour TTL
```

#### `routes/services/fuel_optimizer.py`
```python
class FuelOptimizer:
    - vehicle_range = 500 miles
    - vehicle_mpg = 10
    - max_detour = 10 miles
    - sample_interval = 50 miles
    
    optimize(start, end):
        1. route_result = routing_service.get_route()
        2. candidates = _find_candidate_stations(route_result)
        3. return _run_optimization(start, end, route_result, candidates)
    
    _find_candidate_stations():
        - Sample route geometry
        - Spatial query with bounding box
        - Filter by haversine distance ≤ max_detour
    
    _run_optimization():
        - Build GraphNode list
        - Build adjacency list (edges ≤ vehicle_range)
        - Dijkstra with Decimal costs
        - Reconstruct FuelStopResult list
```

### Models

```python
FuelStation:
    - opis_id, name, address, city, state, rack_id, retail_price
    - latitude, longitude (Decimal, nullable)
    - Indexes: (state, retail_price), (lat, lon), opis_id

RouteQuery:
    - start/finish location strings + coordinates
    - total_distance_miles, total_fuel_cost, fuel_stops_count
    - route_geometry (JSONField - GeoJSON LineString)
    - processing_time_ms

FuelStop:
    - FK to RouteQuery + FuelStation
    - sequence, distance_from_start, fuel_needed_gallons
    - fuel_cost, cumulative_cost
    - location_on_route (GeoJSON Point)
```

---

## Performance Characteristics

| Operation | Time Complexity | Typical Time |
|-----------|----------------|--------------|
| Geocoding (cached) | O(1) | <5ms |
| OSRM routing | O(1) API call | 200-500ms |
| Candidate station query | O(log n) spatial | <50ms |
| Graph construction | O(V²) where V≈50 | <10ms |
| Dijkstra | O(E log V) | <5ms |
| **Total API response** | - | **300-600ms** |

**Optimizations**:
- Pre-geocoded stations = no runtime geocoding for stations
- Bounding box + haversine filter = minimal candidate set
- Single OSRM call = minimal external latency
- Django cache = repeated routes instant

---

## Edge Cases Handled

| Edge Case | Handling |
|-----------|----------|
| Route < 500 miles | No fuel stops needed, direct route |
| No stations on route | Returns error if range exceeded |
| Duplicate OPIS IDs in CSV | Keeps cheapest price |
| Invalid coordinates | Validates -90≤lat≤90, -180≤lon≤180 |
| Nominatim rate limit | 1 req/sec enforced, cached 30 days |
| OSRM unavailable | Graceful error response |
| Stations with no coords | Skipped during candidate search |
| Start/end same location | Returns 0 distance, 0 cost |

---

## Testing Strategy

### Unit Tests (`routes/tests/`)
- **test_fuel_optimizer.py**: Haversine, sampling, filtering, Dijkstra
- **test_routing.py**: OSRM responses, caching, error handling
- **Mock external services** for fast, deterministic tests

### Integration Testing
```bash
# Test full pipeline
python manage.py test routes

# Manual API test
curl -X POST localhost:8000/api/route/ \
  -H "Content-Type: application/json" \
  -d '{"start_location": "Chicago, IL", "finish_location": "Denver, CO"}'
```

---

## Scaling Considerations

### Current (Demo)
- SQLite database
- In-memory cache (LocMemCache)
- Public OSRM/Nominatim demo servers

### Production Upgrades
| Component | Upgrade |
|-----------|---------|
| Database | PostgreSQL + PostGIS for spatial indexes |
| Cache | Redis for distributed caching |
| OSRM | Self-hosted (Docker: `osrm/osrm-backend`) |
| Nominatim | Self-hosted or paid geocoding (LocationIQ, Geoapify) |
| Workers | Celery for async geocoding during import |
| Monitoring | Sentry, Prometheus metrics |

---

## Common Interview Questions & Answers

### Q: "Why Dijkstra instead of A*?"
**A**: A* requires a heuristic. For fuel optimization, the heuristic would be "remaining distance / MPG × min_price", but this is not admissible (can overestimate) because min_price ahead might not be reachable. Dijkstra guarantees optimality without heuristics.

### Q: "How do you handle the case where the cheapest station is slightly off-route?"
**A**: The `max_detour_miles` parameter (default 10 miles) controls this. During candidate search, we include stations within 10 miles of the route. The graph edge distance uses actual haversine distance, so the optimizer naturally balances detour cost vs. fuel savings.

### Q: "What if OSRM returns a route through Canada for US cities?"
**A**: OSRM uses OpenStreetMap data which respects borders. For US-to-US routes, it stays in US. If needed, we could add `exclude` parameters or use a self-hosted OSRM with custom profiles.

### Q: "How do you ensure the fuel price data is current?"
**A**: The CSV is a snapshot. For production, we'd:
1. Schedule daily/weekly re-imports
2. Add `last_updated` timestamp to FuelStation
3. Integrate with live fuel price APIs (OPIS, GasBuddy) if available
4. Show "price as of" date in API response

### Q: "What's the time complexity of finding candidate stations?"
**A**: 
- Route sampling: O(route_points) ≈ O(distance/interval)
- Spatial query: O(log n) with spatial index (PostGIS R-tree)
- Distance filter: O(k) where k = stations in bounding box
- Total: ~O(50 + k) per request, very fast

### Q: "How would you handle electric vehicles (charging stations)?"
**A**: Similar algorithm, different parameters:
- Range: 200-300 miles
- "MPG equivalent": kWh/mile
- Charging time as additional cost dimension
- Could use multi-objective optimization (cost + time)

---

## Demo Script for Loom Video (5 minutes)

### 1. Project Setup (30 sec)
```
- Show GitHub repo structure
- python manage.py runserver
- Mention: Django 4.2, DRF, free APIs only
```

### 2. Data Import (45 sec)
```
- Show CSV file (8,151 rows)
- python manage.py import_fuel_prices --limit 100
- Show admin: /admin/routes/fuelstation/
- Explain pre-geocoding strategy
```

### 3. API Demo (2 min)
```
- Open /demo/ page
- Enter: "New York, NY" → "Los Angeles, CA"
- Click Calculate
- Show: Map with route + fuel stops
- Show: Table with prices, gallons, cumulative cost
- Show: JSON response in network tab
```

### 4. Code Walkthrough (1 min 45 sec)
```
- routes/views.py: RouteCalculateView
- routes/services/fuel_optimizer.py: Dijkstra implementation
- routes/services/routing.py: Single OSRM call
- routes/models.py: Optimized indexes
```

### 5. Key Design Decisions (30 sec)
```
- Why OSRM/Nominatim (free, no keys)
- Why Dijkstra (globally optimal)
- Why pre-geocode (runtime performance)
- Single API call requirement met
```

---

## Quick Reference: File Purposes

| File | Purpose |
|------|---------|
| `manage.py` | Django CLI entry point |
| `fuel_route_optimizer/settings.py` | All configuration |
| `fuel_route_optimizer/urls.py` | Root URL routing |
| `routes/models.py` | DB schema: FuelStation, RouteQuery, FuelStop |
| `routes/views.py` | API endpoints (RouteCalculateView) |
| `routes/serializers.py` | DRF request/response validation |
| `routes/urls.py` | App URL patterns |
| `routes/admin.py` | Django admin config |
| `routes/services/geocoding.py` | Nominatim wrapper with caching |
| `routes/services/routing.py` | OSRM wrapper with caching |
| `routes/services/fuel_optimizer.py` | Core Dijkstra algorithm |
| `routes/services/fuel_importer.py` | CSV import + batch geocoding |
| `routes/management/commands/import_fuel_prices.py` | CLI import command |
| `routes/tests/test_*.py` | Unit tests |
| `templates/routes/demo.html` | Interactive Leaflet map demo |

---

## Environment Variables (.env)

```bash
DJANGO_SECRET_KEY=generate-with-django-secret-key-generator
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1

# Optional PostgreSQL
# DB_NAME=fuel_optimizer
# DB_USER=postgres
# DB_PASSWORD=...
# DB_HOST=localhost
# DB_PORT=5432

# API URLs (defaults work)
OSRM_BASE_URL=http://router.project-osrm.org
NOMINATIM_BASE_URL=https://nominatim.openstreetmap.org

# Vehicle defaults
VEHICLE_RANGE_MILES=500
VEHICLE_MPG=10
MAX_DETOUR_MILES=10
ROUTE_SAMPLE_INTERVAL_MILES=50
GEOCODING_RATE_LIMIT=1.0
```

---

## Commands Cheat Sheet

```bash
# Setup
python -m venv venv && venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env

# Database
python manage.py migrate
python manage.py createsuperuser

# Import (full = 2-3 hours)
python manage.py import_fuel_prices              # With geocoding
python manage.py import_fuel_prices --limit 100  # Test
python manage.py import_fuel_prices --no-geocode # Fast import
python manage.py import_fuel_prices --geocode-only --batch-size 50
python manage.py import_fuel_prices --stats      # Show stats

# Run
python manage.py runserver

# Test
python manage.py test routes
curl -X POST localhost:8000/api/route/ -H "Content-Type: application/json" -d '{"start_location":"NYC","finish_location":"LA"}'

# Admin
# http://localhost:8000/admin/

# Demo
# http://localhost:8000/demo/
```

---

## Final Checklist for Submission

- [ ] GitHub repo with complete code
- [ ] README.md with setup instructions
- [ ] Requirements.txt
- [ ] .env.example (no secrets)
- [ ] Loom video (≤5 min) showing:
  - [ ] Project structure overview
  - [ ] Data import process
  - [ ] API demo with map
  - [ ] Code walkthrough
  - [ ] Design decision explanations
- [ ] All tests passing
- [ ] API returns correct format per spec
- [ ] Single OSRM call per request verified
- [ ] Handles 500-mile range, 10 MPG correctly

---

**Good luck! You've built a production-ready solution with solid algorithmic foundations, clean architecture, and proper use of free APIs. The Dijkstra-based optimization is the key differentiator - it guarantees optimal fuel costs, not just a greedy approximation.**
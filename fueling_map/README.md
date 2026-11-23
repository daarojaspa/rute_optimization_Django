# Fueling Map

API that plans cost-effective fuel stops along a US route. This part of the project builds the
station data the planner reads and resolves routes between two cities.

## Build the station data

```bash
uv sync
uv run python manage.py migrate
uv run python manage.py migrate --database=cities
uv run python manage.py build_data \
    --fuel-csv ../fuel-prices-for-be-assessment.csv --cities-csv ../us_cities.csv
```

`build_data` is offline. It cleans both CSVs, deduplicates stations by OPIS Truckstop ID
(lowest price wins), attaches coordinates, writes `stations_locations.sqlite3` (table
`stations`) and `cities.sqlite3` (table `us_cities`), and lists stations it could not place in
`unmatched.csv`. It exits non-zero and writes nothing to the databases when the match rate is
below `--fail-under` (default 0.95). Details: `specs/001-build-data-pipeline/`.

## Accuracy: coordinates are approximations

The fuel file has no coordinates, so each station gets the coordinates of its **city**, not of
the truck stop. Expect an error of a few miles per station, more in large cities. To keep
stations in one city from sharing a single point, all but one station per city (the lowest OPIS
ID) is moved by a deterministic offset of at most 5 miles. This is a spreading heuristic, not a
real location. Given a 469-mile usable range this is acceptable, but fuel costs the API reports are
**estimates, not quotes**.

## Route endpoint

```
GET /api/route/?start=City,%20ST&finish=City,%20ST
```

Resolves both cities against the prepared `cities` database, fetches the driving route from
OSRM (one call per uncached request), and returns the route's geometry, total miles, and the
cost-optimal fuel stops. Trips up to the usable range (469.375 miles: a full 50 gal tank minus the
fixed detour reserve and the 1 gal minimum, at 10 mpg) need no fill-up and return `"stops": []`,
`"stop_count": 0`, `"total_cost": 0.0` without reading any station. Details:
`specs/002-route-orchestrator/` and `specs/003-fuel-stop-planner/`.

Longer trips return one row per stop, in travel order:

```json
{"stops": [{"name": "PILOT TRAVEL CENTER", "city": "Amarillo", "state": "TX", "lat": 35.22,
            "lon": -101.83, "mile": 412.37, "price_per_gallon": 3.15, "gallons": 38.5,
            "cost": 121.28}],
 "stop_count": 1, "total_cost": 121.28}
```

`total_cost` is exactly the sum of the `cost` values shown. Prices and miles are shown to two
decimals, but the cost uses the exact price, so `price_per_gallon x gallons` can differ from `cost`
by a cent. The last stop fills the tank and is charged for it (constitution, terminal leg).

When no plan exists the answer is HTTP 422 with an `error` code and a `detail`:

| `error` | Meaning | Extra field |
|---|---|---|
| `route_too_long` | needs more than 200 search boxes (about 10,000 miles); split the trip | `total_miles`, `max_miles` |
| `no_stations_near_route` | no station within 6.875 miles of the route | `nearest_station_miles` |
| `trip_infeasible` | a gap between stations is longer than the usable range | `gap_after_mile` |

If the station table was never built the answer is 503 `stations_data_missing` (run `build_data`).
The planner's design choices are explained in `specs/003-fuel-stop-planner/decision-log.md`.

**The route cache is per-worker and lost on restart.** Repeated requests for the same city pair
(in the same direction) are served from an in-memory cache for 24 hours, so the free OSRM API is
called at most once per uncached request. That cache lives in the Django worker process's
memory (`LocMemCache`): it is not shared between workers and does not survive a restart.
Production would use a shared store (e.g. Redis) instead; acceptable here, since this is an MVP.

## Development

```bash
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy .
```

One test (`test_planner_performance.py`, marked `slow`) reads a real clock; skip it with
`-m "not slow"`.

# Contract: GET /api/route/ (planner additions)

Extends `specs/002-route-orchestrator` only where the planner changes the response. Existing fields (`start`, `finish`, `total_miles`, `geometry`) are unchanged.

## 200 response (changed fields)

```json
{
  "stops": [
    {
      "name": "PILOT TRAVEL CENTER",
      "city": "Amarillo",
      "state": "TX",
      "lat": 35.22,
      "lon": -101.83,
      "mile": 412.37,
      "price_per_gallon": 3.15,
      "gallons": 38.5,
      "cost": 121.28
    }
  ],
  "stop_count": 1,
  "total_cost": 121.28
}
```

- `stops` is in travel order, strictly increasing `mile`; empty for trips no longer than the usable range (469.375 miles today), with `stop_count: 0` and `total_cost: 0.0`.
- `total_cost` equals the exact sum of the `cost` values shown.
- Trip start and end are the existing `start` and `finish` objects (city, state, lat, lon).

## 422 responses (all new)

| `error` | Extra fields | When |
|---------|--------------|------|
| `route_too_long` | `total_miles`, `max_miles` (~10000) | more than 200 boxes needed; `detail` recommends splitting the trip or changing the box spacing |
| `no_stations_near_route` | `nearest_station_miles` | no station inside any box; value is the sideways distance of the closest station |
| `trip_infeasible` | `gap_after_mile` | a gap between reachable stations exceeds usable range |

| `stations_data_missing` (503) | none | the station table is missing or empty; run `manage.py build_data` |

Body shape matches existing errors: `{"error": code, "detail": text, ...extras}`.

## Internal interface (not HTTP)

`plan_fuel_stops(route: Route, start_coord, finish_coord, stations: Sequence[StationRecord]) -> tuple[list[ReceiptRow], Decimal]`, bound with `functools.partial(stations=...)` into the existing `Planner` seam. Pure; raises only the three errors above.

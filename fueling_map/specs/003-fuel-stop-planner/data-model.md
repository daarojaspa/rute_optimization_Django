# Data Model: Fuel-Stop Planner

All types are frozen dataclasses in `routing/`; none is persisted. Distances are miles, volumes US gallons.

## RouteProfile (internal, `corridor.py`)

| Field | Meaning |
|-------|---------|
| points | route geometry `(lat, lon)` in travel order |
| cumulative | miles from origin at each point; `cumulative[0] == 0`; non-decreasing; `cumulative[-1] == total_miles` |
| total_miles | OSRM's official distance in miles |

Rule: raw haversine sums are scaled by `official / summed` (spec FR-001/002).

## Candidate (internal, `corridor.py`)

| Field | Meaning |
|-------|---------|
| station | the `Station` value (opis_id, name, city, state, lat, lon, price), a frozen dataclass defined in the leaf module `routing/station.py` (imported by both `corridor.py` and `planner.py`, so there is no circular import, and `routing/` never imports `stations/`) |
| offset | miles along the route, exact (shown to 2 decimals) |
| detour | sideways miles from the route, exact (shown to 2 decimals), at most `MAX_DETOUR_MI` |
| price | USD per gallon, exact (shown to 2 decimals) |

Ordering: offset, then detour, then opis_id. Duplicates (same offset, detour, price within 0.001) removed.

## Purchase (input to the receipt, `pricing.py`)

`station` (the `Station`), `mile` (its offset), `gallons` (Decimal). Defined in `pricing.py`, not `planner.py`, so the planner can import the receipt module without a cycle. Strictly increasing offsets; the free origin fill is never a purchase.

## ReceiptRow (output, `pricing.py`)

`name, city, state, lat, lon, mile, price_per_gallon, gallons, cost` (see contracts/route-api-planner.md).

## Errors (`errors.py`)

| Exception | HTTP | code | Extra fields |
|-----------|------|------|--------------|
| RouteTooLong | 422 | route_too_long | total_miles, max_miles |
| NoStationsNearRoute | 422 | no_stations_near_route | nearest_station_miles |
| TripInfeasible | 422 | trip_infeasible | gap_after_mile |
| StationsDataMissing | 503 | stations_data_missing | none (station table missing or empty; mirrors `CitiesDataMissing`) |

## Trip conditions (constants)

`TANK_GAL=50, MPG=10, MIN_GAL=1, SAFETY=1.5, DETOUR_LEGS=2, BOX_SPACING_MI=50, BOX_LENGTH_FACTOR=1.1, BOX_WIDTH_FACTOR=0.25, MAX_BOXES=200`.

Derived (never literals): `MAX_DETOUR_MI = BOX_SPACING_MI * BOX_LENGTH_FACTOR * BOX_WIDTH_FACTOR / 2` (6.875), `RESERVE_GAL = MAX_DETOUR_MI * DETOUR_LEGS * SAFETY / MPG` (2.0625), `USABLE_RANGE_MI = (TANK_GAL - RESERVE_GAL - MIN_GAL) * MPG` (469.375).

# Research: Fuel-Stop Planner

## D1. Module boundary (human-selected)

- **Decision**: Design B. One deep public function `plan_fuel_stops(route, start_coord, finish_coord, stations)` in `routing/planner.py`; `corridor.py` and `pricing.py` are internal helpers.
- **Rationale**: Principle III (small interface, substantial behavior). The pipeline needs no knowledge of profiles, boxes or Decimal rounding.
- **Alternatives**: Design A, four shallow public modules called in turn by the pipeline. Easier isolated tests, but exposes three intermediate shapes and grows `plan_route`. Rejected by the human.

## D2. Where stations come from

- **Decision**: `api/repo.load_stations()` reads the `Station` table once per process (memoized, like the city index); `api/views.py` binds the list into the planner with `functools.partial`, matching the existing seam `planner(route, start, finish)`.
- **Rationale**: The planner stays ORM-free (Principle I). Nothing in `routing/` or `api/` reads stations today, so this one read is new.
- **Alternatives**: Loading inside `plan_route` (leaks the repo into the core); passing a loader callable (more indirection than a list).

## D3. Distance math and geometry

- **Decision**: Haversine with R = 3958.8 mi; scale cumulative distances by `official_miles / summed_miles`. Station offset/detour via projection onto route segments in a local equirectangular frame (accurate over the few miles of a detour). Standard library only.
- **Rationale**: Hundreds of points; spec FR-001/002. numpy or shapely would be a new dependency for no measurable gain at this scale.
- **Alternatives**: KD-tree/numpy (dependency, ARCHITECTURE.md mentions it as a future option); planar degrees (rejected, ~25% error east-west).

## D4. Boxes

- **Decision**: `n_boxes = clamp(ceil(total/50), 1, 200)`, spacing 50 mi, box length 55 mi (1.1x), full width 13.75 mi centered on the route (clarification Q2), so a station qualifies at up to 6.875 mi sideways. If `ceil(total/50) > 200` raise `RouteTooLong`. Boxes are a coarse filter: a station is tested only against segments of the boxes whose latitude/longitude bounds it falls in; the exact projection then gives offset and detour.
- **Rationale**: Overlap (1.1x) guarantees no gap at box joints.
- **Alternatives**: Test every station against every segment (O(stations x points), too slow at the high end).

## D5. Dedupe and float handling

- **Decision**: Sort by offset (then detour, then opis_id for determinism); drop a candidate when offset, detour and price all match the previous kept one under `math.isclose(abs_tol=0.001)`. Prices, offsets and detours stay exact during planning (constitution Unit discipline: round only at serialization); they are shown to two decimals in the response only, and the `isclose` tolerance is used only for equality tests.
- **Rationale**: Spec FR-006/007; constitution determinism.

## D6. Reserve and range

- **Decision**: Fixed reserve (human decision 2026-10-07, constitution v3.0.0). `max_detour_mi = box_width / 2` (6.875 mi today, computed from the box constants, never hard-coded); `reserve_gal = max_detour_mi * 2 * 1.5 / mpg` = 2.0625 gal; `unusable = reserve + 1`; `usable_range = (50 - unusable) * mpg` = 469.375 mi, the same for every hop. Detour miles are not consumed and not purchased.
- **Rationale**: One range for the whole trip makes reachability a plain offset comparison and keeps the planner simple; any candidate (detour at most `max_detour_mi`) is covered by the reserve. `v2.py` used a flat 10-mile reserve and added `2*dtour` to the gap, which contradicts "detour miles excluded from consumption and purchases".
- **Alternatives**: per-station reserve from its own detour (the previous constitution text), rejected by the human.

- **Short-trip threshold**: the existing `_SHORT_TRIP_MAX_MILES = 500` in `routing/pipeline.py` ignores the reserve; it is replaced by `USABLE_RANGE_MI` so trips between 469.375 and 500 miles are planned (FR-016).

## D7. Terminal leg

- **Decision**: The constitution's rule stands: at the final stop the vehicle refuels the tank and that fuel is charged. The destination has no price, so this plan defines "final stop" as follows (human decision, 2026-11-19): The final stop is the station with the lowest price among those within usable range of the destination (ties broken by lower route mile, then lower detour, then lower OPIS ID); the tank is filled to capacity there and charged at that station's price.
- **Destination price (human-confirmed 2026-10-07)**: `v2.py` gave the destination price 0.0, so it always looked cheapest to the nearest-cheaper rule. Once the candidates are known, the destination gets an artificial price equal to the cheapest candidate within `USABLE_RANGE_MI` of it. It is internal and never billed. At the final stop (the one from which the destination is reachable) the search is overridden: fill the tank, charged at that station's real price.
- **Assumption to confirm**: "near the end" means within usable range of the destination.

## D8. Money

- **Decision**: `Decimal` for price, gallons (quantized to 3 places) and cost; each stop's cost quantized to cents with ROUND_HALF_UP, and the total is the exact sum of the displayed stop costs (SC-005). Serialized as JSON numbers with two decimals.

## D9. Failure reasons

- **Decision**: three `RouteError` subclasses, all HTTP 422: `RouteTooLong` (`route_too_long`), `NoStationsNearRoute` (`no_stations_near_route`, carries the nearest station's sideways distance in miles), `TripInfeasible` (`trip_infeasible`, carries the route mile where the gap exceeds usable range). `PlannerNotAvailable` (501) becomes unreachable in production but stays for `planner=None`.

## D10. Verification

- **Decision**: brute-force oracle (enumerate all feasible stop subsets with optimal buy amounts) on random small instances; planner total must equal it (SC-001). The greedy "nearest cheaper else fill and go to cheapest" rule is the constitution's policy; if the oracle finds a counterexample, the finding goes to the human, not a silent rule change.

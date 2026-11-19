# Implementation Plan: Fuel-Stop Planner

**Branch**: `003-fuel-stop-planner` | **Date**: 2026-10-06 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/003-fuel-stop-planner/spec.md`

## Summary

Fill the `planner=` seam that `routing/pipeline.py` already exposes. One deep entry point,
`plan_fuel_stops(route, start_coord, finish_coord, stations)`, turns the OSRM route and the full
station list into the stops, gallons and costs of a cost-optimal fuel plan. Inside: cumulative
route miles scaled to OSRM's official distance (phase 0), a box-based corridor filter that
yields `(station, offset, detour, price)` candidates (phase 1), the nearest-cheaper greedy plan
(phase 3, from `v2.py`, corrected to the constitution's fixed-reserve rule), and an exact-decimal
receipt (phase 4). Failures are three new 422 errors with distinct reasons, plus a 503 when the station table is missing. Design B was chosen
by the human on 2026-10-06 (see research.md D1).

## Technical Context

**Language/Version**: Python 3.12+ (Django 6.1)

**Primary Dependencies**: standard library only for this feature (`math`, `bisect`, `decimal`, `functools`); `httpx` and Django already present

**Storage**: SQLite `Station` table (built by feature 001), read once per process at the boundary; no new tables

**Testing**: pytest, pytest-mock, respx (no real network); an exhaustive-search oracle in the tests for SC-001

**Target Platform**: Linux server (uvicorn)

**Project Type**: web-service (existing Django API)

**Performance Goals**: plan and receipt for a cross-country route in under 2.5 s excluding the OSRM call and the one-time station load (SC-004); the OSRM call stays one per uncached request

**Constraints**: `routing/` has zero Django imports and never touches the ORM; money in `Decimal`; floats kept exact during computation, shown to two decimals only when serialized, and compared with `math.isclose(abs_tol=0.001)`

**Scale/Scope**: hundreds of route points, up to 200 boxes, a few thousand stations

## Constitution Check

*GATE: passed before Phase 0; re-checked after Phase 1 design.*

| Principle | Status | Note |
|-----------|--------|------|
| I. Pure Routing Core | Pass | All new code in `routing/`, stations handed in as an argument; one repo function `load_stations` at the boundary, bound into the seam in `api/views.py`. |
| II. Correctness Guarantees | Pass | Fixed reserve per constitution v3.0.0, look-ahead, tie-breaks, monotonicity, infeasibility 422, terminal-leg refuel all implemented. |
| III. Simple, Deep Modules | Pass | Two designs weighed, B chosen by the human (research D1). One public function; helpers private. |
| IV. Errors and Comments | Pass | Three named `RouteError` subclasses; no broad excepts; interface comments written first. |
| V. Tests as Specification | Pass, one documented exception | Behavior-named pytest tests, brute-force oracle, no real network. Exception (human-accepted 2026-11-19): T025 reads the real clock to enforce SC-004 (under 2.5 s). It is the only such test, runs offline, is marked `slow`, and has a margin over the target to limit flakiness. |
| VI. Safety and Human Gates | Pass | No push or merge by the agent. |
| Dependencies | Pass | None added; numpy/shapely rejected (research D3). |
| Commits | Pass | Task list will keep each commit one change, under 300 lines. |

## Project Structure

### Documentation (this feature)

```text
specs/003-fuel-stop-planner/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── route-api-planner.md
└── tasks.md             # /speckit-tasks, not created here
```

### Source Code (repository root: `fueling_map/`)

```text
routing/
├── station.py        # NEW  frozen Station value (leaf module: no routing imports)
├── planner.py        # NEW  public plan_fuel_stops(); greedy plan; strategy interface; Purchase/Candidate types
├── corridor.py       # NEW  phase 0 (cumulative miles) + phase 1 (boxes, offset, detour, dedupe)
├── pricing.py        # NEW  Decimal receipt rows and total (phase 4)
├── errors.py         # EDIT RouteTooLong, NoStationsNearRoute, TripInfeasible (422); StationsDataMissing (503)
└── pipeline.py       # EDIT Planner seam: stops become receipt rows; no other change
api/
├── repo.py           # EDIT load_stations()
└── views.py          # EDIT bind stations into the planner seam; add stop_count; error extras
tests/
├── unit/routing/     # test_corridor.py, test_planner.py, test_pricing.py
└── integration/      # test_route_endpoint.py extended for the 422s and a planned trip
```

**Structure Decision**: the existing Django project with a plain-Python `routing/` core. Design B
keeps phases 0, 1, 3 and 4 behind one function; `corridor.py` and `pricing.py` are internal
helpers, not part of the public interface.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| None | | The reserve conflict was resolved by amending the constitution to v3.0.0 (human-approved 2026-10-07) |

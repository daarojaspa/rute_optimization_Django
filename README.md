# Spotter — Fuel-Stop Route Planner

An API that takes a **start** and a **finish** city in the USA and returns the route map, the
**cost-optimal fuel stops** along it, the fuel bought and money spent at each stop, and the total
fuel bill. Latency is a first-class requirement: the expensive work (cleaning, geocoding, indexing)
happens offline or once per process, never per request.

> **Status: the API is built and tested locally; it is not deployed.** Features 001 (data
> pipeline), 002 (route orchestrator) and 003 (fuel-stop planner) are implemented with 200+ tests.
> Still to do: a live check against OSRM, Docker and CI. See [Project status](#project-status).

## Vehicle model

| Parameter | Value |
|---|---|
| Tank | 50 gal, starts **full** (that initial fuel is not billed) |
| Efficiency | 10 mpg |
| Minimum in tank | 1 gal, never empty |
| Detour reserve | `max_detour_mi × detour_legs × safety_factor / mpg`, with `max_detour_mi` = half the search-box width (6.875 mi × 2 × 1.5 / 10 = 2.0625 gal) |
| Usable range | `(tank − reserve − minimum) × mpg` → **469.375 mi** between fill-ups with the defaults |

Detour miles are covered by the reserve and are excluded from consumption and from fuel billed.

## Fuel policy (look-ahead greedy)

At each station buy only enough to reach the **nearest cheaper** station within usable range. If none
is in range, fill the tank and drive to the cheapest reachable station. Ties break by lower route
mile, then lower detour, then lower OPIS ID (deterministic). The final stop is the cheapest station
within range of the destination; the tank is filled and charged there. If no plan exists the request
fails with **HTTP 422** and a machine-readable reason (`route_too_long`, `no_stations_near_route`,
`trip_infeasible`). The planner is checked against an exhaustive search on 1,500 random small trips.
Full rules: [constitution](fueling_map/.specify/memory/constitution.md); why the code is shaped this
way: [decision log](fueling_map/specs/003-fuel-stop-planner/decision-log.md).

## Architecture (C4)

Legend: 🟩 built (document/spec/data exists) · 🟨 specified, code not written · ⬜ planned, not yet specified.
Mermaid C4 renders natively on GitHub.

### Level 1 — System Context

```mermaid
C4Context
    title Spotter — System Context

    Person(driver, "Client / Driver", "Requests a route between two US cities (Postman, Leaflet page)")
    System(spotter, "Spotter API", "Returns route map, optimal fuel stops, fuel and cost per stop, total cost. 🟩 BUILT (not deployed)")
    System_Ext(osrm, "OSRM Public API", "Free routing service: route geometry and distance. 1 call per request, 3 max")
    SystemDb_Ext(fuelcsv, "Fuel prices CSV", "8,151 truckstop rows (OPIS ID, name, city, state, price). 🟩 PROVIDED")
    SystemDb_Ext(citiescsv, "us_cities.csv", "29,880 US cities with lat/lon. 🟩 PROVIDED")

    Rel(driver, spotter, "GET /api/route/?start=&finish=", "HTTPS / JSON")
    Rel(spotter, osrm, "Fetches route geometry", "HTTPS / httpx")
    Rel(fuelcsv, spotter, "Loaded offline (build_data)")
    Rel(citiescsv, spotter, "Loaded offline (build_data)")

    UpdateElementStyle(spotter, $bgColor="#c9a227", $fontColor="#000000")
    UpdateElementStyle(fuelcsv, $bgColor="#2e7d32", $fontColor="#ffffff")
    UpdateElementStyle(citiescsv, $bgColor="#2e7d32", $fontColor="#ffffff")
```

### Level 2 — Containers

```mermaid
C4Container
    title Spotter — Containers

    Person(driver, "Client", "Postman / optional static Leaflet page")

    System_Boundary(spotter, "Spotter (Django + uvicorn, Docker)") {
        Container(api, "API layer", "Django view (api/views.py)", "Thin: parse → call pipeline → serialize. 🟩 BUILT")
        Container(routing, "Routing core", "Plain Python, zero Django imports", "OSRM client, corridor filter, planner, pricing, pipeline orchestrator. 🟩 BUILT")
        Container(indexes, "In-memory indexes", "dict + tuple (standard library only)", "CityIndex (city,state)→coords; the station tuple. Built once per process. 🟩 BUILT")
        Container(build, "build_data command", "Django management command (stations app)", "Offline: clean, dedupe, geocode by city, quality gate, write SQLite. 🟩 BUILT")
        ContainerDb(stationsdb, "stations_locations", "SQLite", "opis_id, name, address, city, state, latitude, longitude, retail_price. 🟩 BUILT")
        ContainerDb(citiesdb, "cities DB", "SQLite", "Deduplicated cities with coordinates. 🟩 BUILT")
    }

    System_Ext(osrm, "OSRM API", "Route geometry")
    SystemDb_Ext(csv, "Raw CSVs", "fuel prices + us_cities. 🟩 PROVIDED")

    Rel(driver, api, "Start & end city", "JSON/HTTPS")
    Rel(api, routing, "Calls pipeline")
    Rel(api, indexes, "Repository function loads arrays at startup")
    Rel(routing, indexes, "Reads")
    Rel(routing, osrm, "1 call per request", "httpx")
    Rel(csv, build, "Reads")
    Rel(build, stationsdb, "Truncate & reload")
    Rel(build, citiesdb, "Truncate & reload")
    Rel(indexes, stationsdb, "Loaded once from")
    Rel(indexes, citiesdb, "Loaded once from")

    UpdateElementStyle(api, $bgColor="#6b6b6b", $fontColor="#ffffff")
    UpdateElementStyle(routing, $bgColor="#6b6b6b", $fontColor="#ffffff")
    UpdateElementStyle(indexes, $bgColor="#6b6b6b", $fontColor="#ffffff")
    UpdateElementStyle(build, $bgColor="#c9a227", $fontColor="#000000")
    UpdateElementStyle(stationsdb, $bgColor="#c9a227", $fontColor="#000000")
    UpdateElementStyle(citiesdb, $bgColor="#c9a227", $fontColor="#000000")
    UpdateElementStyle(csv, $bgColor="#2e7d32", $fontColor="#ffffff")
```

### Level 3 — Components of the Routing core

Request flow: `views → pipeline → (city lookup) → osrm ‖ prefilter → corridor → planner → pricing → serializer`.

```mermaid
C4Component
    title Spotter — Routing core components (routing/)

    Container(api, "API layer", "views.py", "Parse → pipeline → serialize")
    Container(indexes, "Indexes", "CityIndex / StationIndex", "In-memory, built once")
    System_Ext(osrm, "OSRM API", "Route geometry")

    Container_Boundary(routing, "routing/ (pure Python, no ORM)") {
        Component(pipeline, "pipeline.py", "Orchestrator", "Resolves cities, fetches or reuses the route, plans stops, returns a dataclass. 🟩 BUILT")
        Component(osrmc, "osrm.py", "httpx client", "Single call: geometry + distance. Mocked with respx in tests. 🟩 BUILT")
        Component(prefilter, "search boxes", "Bounding filter (in corridor.py)", "Overlapping boxes drop stations obviously off route (NY→NH needs no Texas stop). 🟩 BUILT")
        Component(corridor, "corridor.py", "Projection", "Per station: nearest route mile (offset) and sideways detour; keeps those within 6.875 mi. 🟩 BUILT")
        Component(planner, "planner.py", "Look-ahead greedy", "Chooses stops and fuel per stop; 422 on infeasible. Checked against an exhaustive search. 🟩 BUILT")
        Component(pricing, "pricing.py", "Cost calculation", "gallons × price per stop in exact Decimal; total is the sum of displayed rows. 🟩 BUILT")
    }

    Rel(api, pipeline, "start, end, station arrays")
    Rel(pipeline, indexes, "City → coords; station candidates")
    Rel(pipeline, osrmc, "Route request")
    Rel(osrmc, osrm, "HTTPS")
    Rel(pipeline, prefilter, "Candidates")
    Rel(prefilter, corridor, "Nearby stations")
    Rel(corridor, planner, "Stations with price, mile, offset")
    Rel(planner, pricing, "Stops + fuel")
    Rel(pricing, api, "Result dataclass")

    UpdateElementStyle(planner, $bgColor="#c9a227", $fontColor="#000000")
    UpdateElementStyle(pipeline, $bgColor="#6b6b6b", $fontColor="#ffffff")
    UpdateElementStyle(osrmc, $bgColor="#6b6b6b", $fontColor="#ffffff")
    UpdateElementStyle(prefilter, $bgColor="#6b6b6b", $fontColor="#ffffff")
    UpdateElementStyle(corridor, $bgColor="#6b6b6b", $fontColor="#ffffff")
    UpdateElementStyle(pricing, $bgColor="#6b6b6b", $fontColor="#ffffff")
```

## Project status

| Area | State | Where |
|---|---|---|
| Constitution v3.0.1, architecture, agent safety rules | ✅ Done | [`constitution.md`](fueling_map/.specify/memory/constitution.md), [`ARCHITECTURE.md`](ARCHITECTURE.md), [`CLAUDE.md`](CLAUDE.md) |
| Feature 001: `build_data` command and the two SQLite databases | ✅ Built, tested | `specs/001-build-data-pipeline/` |
| Feature 002: route endpoint, OSRM client, cities index, 24 h route cache, error responses | ✅ Built, tested | `specs/002-route-orchestrator/` |
| Feature 003: route profile, search boxes, candidate stations, fuel-stop planner, receipt | ✅ Built, tested (exhaustive-search check, speed check) | `specs/003-fuel-stop-planner/` |
| Live check against the real OSRM service | 🟡 Human-run, not done yet | `specs/003-fuel-stop-planner/quickstart.md` section 2 |
| Docker | ❌ Not started | |
| CI (GitHub Actions: ruff, mypy, pytest) | ❌ Not started | |
| Sentry | ❌ Not started | |
| Leaflet map page | ❌ Optional | |
| Postman check and demo video | ❌ Not started | |

### Suggested next steps

1. Run the live check (quickstart section 2) and review the output.
2. Merge the feature branches after human review (every push and merge is approved by the human).
3. Add a Dockerfile and a GitHub Actions workflow that runs ruff, mypy and pytest.

## Known limitations

- **City-level coordinates.** Stations are located at their city's coordinates, not their real
  position. To avoid stacking, all but one station per city are shifted deterministically by at most
  5 miles. This is a spreading heuristic, not a real location, so **reported costs are estimates, not
  quotes**.
- Names must come from `us_cities.csv`; no fuzzy matching (a misspelled city is reported in
  `unmatched.csv`). Cities in the 50 states plus DC only.
- Open items: the CI config (`TODO(CI_CONFIG)` in the constitution).

## Planned stack

Django (latest) · uv · uvicorn · httpx · SQLite · pytest, pytest-mock, respx · ruff, mypy · Docker · Sentry · GitHub Actions (the last three are not set up yet). The routing core uses only the standard library. OSRM supplies route geometry
([docs](https://project-osrm.org/docs/v5.24.0/api/#route-service)). No auth (MVP).

## Data

| File | Rows | Columns |
|---|---|---|
| `fuel-prices-for-be-assessment.csv` | ~8,150 | OPIS Truckstop ID, Truckstop Name, Address, City, State, Rack ID, Retail Price |
| `us_cities.csv` | ~29,880 | ID, STATE_CODE, STATE_NAME, CITY, COUNTY, LATITUDE, LONGITUDE |

## Working agreements

Spec Kit flow (specify → plan → tasks → implement); one logical change per PR, ≤300 lines;
conventional commits `type(scope): summary`; green ruff/mypy/pytest before review; the human approves
every push and merge. Details in the constitution and `CLAUDE.md`.

### Core data flow

The API is called with a start and an end location. Both parameters are strings
drawn from the list of cities and states predefined in the `us_cities.csv`
dataset.

The orchestrator fires the process:

1. Cross-reference each string with the coordinates established in the dataset —
   not against the database directly, but against a cached view of the data, for
   performance.
2. With those coordinates, two jobs are performed:
   - Call the OSRM API with the coordinates to obtain the shortest route.
   - Prefilter every stop that is, at first glance, obviously off the route (a
     New York → New Hampshire trip does not need a stop in Texas).
3. A cached database of stops — built beforehand from a list of stops with city
   and state, cleaned and normalized, then joined with the `us_cities` dataset to
   add coordinates, and filtered in the previous step — is the input to a module
   that returns, for each station, the route mile it is nearest to, its offset,
   and how long the detour is. This module identifies the stations that are on
   the way and cherry-picks them by offset.

note : cached view means
for cities it's a coordinate lookup
CityIndex (dict keyed by (city, state));
for stations it's an immutable tuple of `Station` values, built once per process from the DB
(`get_stations`). Both are standard library only; no numpy or KD-tree was needed. Candidate
stations are found with overlapping search boxes, then projected onto the route.

4. That list, carrying price, mile and distance-to-route attributes, is the input
   to the route-calculation module: the algorithm that selects the best prices
   along the route. It returns an array of the stops that must be made and their
   prices.
5. A final module serializes that array into the output, adding the map data and,
   for each stop, the state, city, mile and any other meaningful information,
   plus the price and the fuel added.

Folder structure as built:

    config/            settings, urls
    stations/          Django app: models, db router, build_data command (offline)
    routing/           plain Python, zero Django imports (a test enforces it)
      osrm.py          OSRM client (HTTP only)
      city_index.py    once-per-process city lookup
      normalize.py     city-name normalizer shared with build_data
      params.py        trip constants and the derived reserve and usable range
      station.py       the Station value (a leaf module: imports nothing from routing/)
      corridor.py      route profile, search boxes, candidate stations (offset, detour)
      planner.py       plan_fuel_stops(); the buying walk; strategy interface; station cache
      pricing.py       Decimal receipt rows and total
      pipeline.py      orchestrator: resolve cities, fetch or reuse route, plan, return a dataclass
      errors.py        domain errors, each carrying its HTTP status and code
    api/
      views.py         thin: parse -> plan_route -> serialize
      repo.py          the only ORM reads (cities, stations)

Why the planner is shaped this way: `fueling_map/specs/003-fuel-stop-planner/decision-log.md`.

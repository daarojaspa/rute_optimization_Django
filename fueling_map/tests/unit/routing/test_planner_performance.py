"""Speed of the whole plan on a cross-country route (SC-004: under 2.5 seconds).

The one test in the suite that reads a real clock, which Principle V otherwise keeps out of
tests: a hard time limit cannot be checked any other way. The exception is recorded in plan.md
(Constitution Check) and the limit leaves room over the measured time so a slow machine does
not make it flaky. No network, no database: the route and the stations are synthetic.
"""

import random
import time

import pytest

from routing.osrm import Route
from routing.planner import plan_fuel_stops
from routing.station import Station

STATIONS = 5000
LIMIT_SECONDS = 2.5


def _route(points: int = 400) -> Route:
    """A 3000-mile west-to-east route of several hundred points that wanders north and south."""
    geometry = [
        (36.0 + 3.0 * ((i % 40) / 40), -120.0 + 45.0 * i / (points - 1)) for i in range(points)
    ]
    return Route(geometry=geometry, total_miles=3000.0)


def _stations(route: Route, count: int, rng: random.Random) -> list[Station]:
    stations = []
    for opis_id in range(count):
        lat, lon = rng.choice(route.geometry)
        stations.append(
            Station(
                opis_id,
                f"STOP {opis_id}",
                "Town",
                "TX",
                lat + rng.uniform(-0.25, 0.25),
                lon + rng.uniform(-0.25, 0.25),
                round(rng.uniform(2.9, 4.2), 3),
            )  # fmt: skip
        )
    return stations


@pytest.mark.slow
def test_cross_country_plan_with_5000_stations_finishes_in_under_2_5_seconds() -> None:
    route = _route()
    stations = _stations(route, STATIONS, random.Random(7))

    started = time.perf_counter()
    rows, total = plan_fuel_stops(route, route.geometry[0], route.geometry[-1], stations)
    elapsed = time.perf_counter() - started

    assert rows, "a 3000-mile trip needs fuel stops"
    assert total > 0
    assert elapsed < LIMIT_SECONDS, f"plan took {elapsed:.2f}s"

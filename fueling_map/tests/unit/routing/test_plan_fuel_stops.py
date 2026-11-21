"""Behavior spec for the public planner entry point (spec 003 FR-001..FR-016; contracts).

`plan_fuel_stops` chains profile, candidates, planner and receipt. The route lies along the
equator so every station's mile is easy to read off its longitude. No Django, no network.
"""

import math
from decimal import Decimal

import pytest

from routing.errors import NoStationsNearRoute, TripInfeasible
from routing.osrm import Route
from routing.planner import plan_fuel_stops
from routing.station import Station

MILES_PER_DEG = 3958.8 * math.pi / 180  # on the equator, R = 3958.8 mi
START = (0.0, 0.0)


def _route(total_miles: float) -> Route:
    end = total_miles / MILES_PER_DEG
    return Route(geometry=[START, (0.0, end / 2), (0.0, end)], total_miles=total_miles)


def _stop(opis_id: int, mile: float, price: float, north_miles: float = 0.0) -> Station:
    return Station(
        opis_id, f"STOP {opis_id}", "Town", "TX",
        north_miles / MILES_PER_DEG, mile / MILES_PER_DEG, price,
    )  # fmt: skip


def _plan(total: float, stations: list[Station]):  # type: ignore[no-untyped-def]
    route = _route(total)
    return plan_fuel_stops(route, route.geometry[0], route.geometry[-1], stations)


def test_long_trip_returns_receipt_rows_in_travel_order_and_their_total() -> None:
    stations = [_stop(1, 300, 3.0), _stop(2, 500, 2.5), _stop(3, 700, 3.2)]

    rows, total = _plan(800.0, stations)

    # 300 -> 500 is cheaper, so buy only the 30.625 miles missing (3.0625 gal at 3.00); the
    # final stop is 500 (cheapest within range of the end) and the tank is topped up there.
    assert [row.name for row in rows] == ["STOP 1", "STOP 2"]
    assert [row.gallons for row in rows] == [Decimal("3.063"), Decimal("46.938")]
    assert [row.cost for row in rows] == [Decimal("9.19"), Decimal("117.35")]
    assert total == Decimal("126.54")
    assert rows[0].mile == pytest.approx(300.0, abs=0.05)


def test_stations_off_the_route_are_ignored() -> None:
    near = [_stop(1, 300, 3.0), _stop(2, 500, 2.5)]
    far = [_stop(9, 400, 0.5, north_miles=60.0)]  # cheap, but 60 miles from the road

    assert _plan(800.0, [*near, *far]) == _plan(800.0, near)


def test_trip_within_usable_range_needs_no_station_at_all() -> None:
    rows, total = _plan(400.0, [])

    assert rows == []
    assert total == Decimal("0.00")


def test_no_station_near_the_route_raises_NoStationsNearRoute() -> None:
    with pytest.raises(NoStationsNearRoute):
        _plan(800.0, [_stop(1, 400, 3.0, north_miles=200.0)])


def test_gap_beyond_the_usable_range_raises_TripInfeasible() -> None:
    with pytest.raises(TripInfeasible):
        _plan(1200.0, [_stop(1, 100, 3.0), _stop(2, 900, 3.0)])

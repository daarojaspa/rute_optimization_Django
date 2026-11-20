"""The planner's domain errors carry their HTTP status, code and the extras the API reports."""

import pytest

from routing.errors import (
    NoStationsNearRoute,
    RouteError,
    RouteTooLong,
    StationsDataMissing,
    TripInfeasible,
)


def test_route_too_long_is_a_422_route_error() -> None:
    err = RouteTooLong(total_miles=12000.0, max_miles=10000.0)

    assert isinstance(err, RouteError)
    assert (err.status, err.code) == (422, "route_too_long")
    assert (err.total_miles, err.max_miles) == (12000.0, 10000.0)
    assert "split" in err.detail


def test_no_stations_near_route_carries_nearest_distance() -> None:
    err = NoStationsNearRoute(nearest_station_miles=42.5)

    assert (err.status, err.code) == (422, "no_stations_near_route")
    assert err.nearest_station_miles == 42.5
    assert "42.5" in err.detail


def test_no_stations_near_route_without_any_station_omits_the_distance() -> None:
    err = NoStationsNearRoute(nearest_station_miles=float("inf"))

    assert "inf" not in err.detail
    assert "no fuel station near the route" in err.detail


def test_trip_infeasible_carries_the_gap_mile() -> None:
    err = TripInfeasible(gap_after_mile=812.0)

    assert (err.status, err.code) == (422, "trip_infeasible")
    assert err.gap_after_mile == 812.0
    assert "812" in err.detail


def test_stations_data_missing_is_a_503_route_error() -> None:
    err = StationsDataMissing()

    assert isinstance(err, RouteError)
    assert (err.status, err.code) == (503, "stations_data_missing")
    assert "build_data" in err.detail


@pytest.mark.parametrize("cls", [RouteTooLong, NoStationsNearRoute, TripInfeasible])
def test_422_errors_are_not_server_errors(cls: type[RouteError]) -> None:
    assert cls.status == 422

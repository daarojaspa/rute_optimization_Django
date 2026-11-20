"""Domain exceptions for the route lookup and orchestration request path (spec data-model.md).

Each `RouteError` carries its own HTTP `status` as plain data, so `routing/` stays free of
Django and the view (api/views.py) can map any of them with one `except RouteError` handler
(constitution Principle IV: one handler high in the stack, named exceptions only).
"""

import math


class RouteError(Exception):
    """Base for every error the request path can raise.

    Carries the HTTP `status` and the `code` string contracts/route-api.md's `error` field
    uses, both as plain data, so api/views.py maps any subclass with one handler and no
    per-type if/elif chain for the common fields.
    """

    status: int = 500
    code: str = "route_error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class InvalidParameter(RouteError):
    """`start`/`finish` is missing or has no comma (FR-007). `detail` names the parameter."""

    status = 400
    code = "invalid_parameter"


class SameEndpoints(RouteError):
    """Start and finish normalize to the same city (FR-009)."""

    status = 400
    code = "same_endpoints"

    def __init__(self) -> None:
        super().__init__("start and finish must differ")


class CityNotFound(RouteError):
    """The parsed (city_key, state) is absent from the CityIndex (FR-008)."""

    status = 404
    code = "city_not_found"

    def __init__(self, city_key: str, state: str) -> None:
        super().__init__(f"city not found: {city_key}, {state}")
        self.city_key = city_key
        self.state = state


class OsrmRejected(RouteError):
    """OSRM answered with a non-"Ok" code, e.g. NoRoute (FR-012)."""

    status = 502
    code = "osrm_rejected"

    def __init__(self, osrm_code: str) -> None:
        super().__init__(f"routing service rejected the request: {osrm_code}")
        self.osrm_code = osrm_code


class OsrmUnavailable(RouteError):
    """OSRM timed out or was unreachable; never retried (FR-011, FR-012)."""

    status = 504
    code = "osrm_unavailable"

    def __init__(self) -> None:
        super().__init__("routing service is unavailable")


class CitiesDataMissing(RouteError):
    """The cities database is absent or empty (FR-005). Never served from an empty lookup."""

    status = 503
    code = "cities_data_missing"

    def __init__(self) -> None:
        super().__init__("cities data has not been built; run `manage.py build_data` first")


class PlannerNotAvailable(RouteError):
    """The trip is over 500 miles but no fuel-stop algorithm is wired in yet (research.md D8)."""

    status = 501
    code = "planner_not_available"

    def __init__(self) -> None:
        super().__init__("the fuel-stop planner is not available yet")


class RouteTooLong(RouteError):
    """The route would need more than `MAX_BOXES` search boxes (FR-003a)."""

    status = 422
    code = "route_too_long"

    def __init__(self, total_miles: float, max_miles: float) -> None:
        super().__init__(
            f"route is {total_miles:.0f} miles, longer than the supported {max_miles:.0f}; "
            "split the trip into shorter trips or change the search-box spacing"
        )
        self.total_miles = total_miles
        self.max_miles = max_miles


class NoStationsNearRoute(RouteError):
    """No station lies inside any search box (FR-007a). Carries how far the closest one is."""

    status = 422
    code = "no_stations_near_route"

    def __init__(self, nearest_station_miles: float) -> None:
        detail = "no fuel station near the route"
        if math.isfinite(nearest_station_miles):  # inf means there were no stations to measure
            detail += f"; the nearest is {nearest_station_miles:.1f} miles from it"
        super().__init__(detail)
        self.nearest_station_miles = nearest_station_miles


class TripInfeasible(RouteError):
    """A gap between reachable stations is longer than the usable range (FR-011).

    `gap_after_mile` is the route mile after which no station can be reached.
    """

    status = 422
    code = "trip_infeasible"

    def __init__(self, gap_after_mile: float) -> None:
        super().__init__(
            f"the trip cannot be made: no station within range after mile {gap_after_mile:.0f}"
        )
        self.gap_after_mile = gap_after_mile


class StationsDataMissing(RouteError):
    """The stations database is absent or empty. Mirrors `CitiesDataMissing`."""

    status = 503
    code = "stations_data_missing"

    def __init__(self) -> None:
        super().__init__("station data has not been built; run `manage.py build_data` first")

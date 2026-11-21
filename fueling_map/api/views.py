"""GET /api/route/: parse -> call plan_route -> serialize (Principle I).

One `except RouteError` handler covers every error class the contracts define (Principle IV):
the status and `error` code are carried on the exception itself; only the errors that carry
extra data (CityNotFound, OsrmRejected and the planner's 422s) add fields to the body.
Money and distances are rounded to two decimals here and nowhere else (spec 003 FR-007).
"""

from decimal import Decimal

import httpx
from django.core.cache import cache
from django.http import HttpRequest, JsonResponse

from api.repo import load_cities, load_stations
from routing.city_index import get_city_index
from routing.errors import (
    CityNotFound,
    NoStationsNearRoute,
    OsrmRejected,
    RouteError,
    RouteTooLong,
    TripInfeasible,
)
from routing.osrm import Route
from routing.pipeline import plan_route
from routing.planner import get_stations, plan_fuel_stops
from routing.pricing import ReceiptRow

_http_client = httpx.Client()  # module-level: one pooled client per worker process


def _planner(
    route: Route, start: tuple[float, float], finish: tuple[float, float]
) -> tuple[list[ReceiptRow], Decimal]:
    """The planner seam: stations load once per process, and only for trips that need a plan."""
    return plan_fuel_stops(route, start, finish, get_stations(load_stations))


def route_view(request: HttpRequest) -> JsonResponse:
    try:
        cities = get_city_index(load_cities)
        result = plan_route(
            request.GET.get("start", ""),
            request.GET.get("finish", ""),
            cities,
            cache=cache,
            http=_http_client,
            planner=_planner,
        )
    except RouteError as err:
        return JsonResponse(_error_body(err), status=err.status)

    return JsonResponse(
        {
            "start": _endpoint(result.start_city, result.start_state, result.start_coord),
            "finish": _endpoint(result.finish_city, result.finish_state, result.finish_coord),
            "total_miles": result.route.total_miles,
            "geometry": result.route.geometry,
            "stops": [_stop(row) for row in result.stops],
            "stop_count": len(result.stops),
            "total_cost": float(result.total_cost),
        }
    )


def _endpoint(city: str, state: str, coord: tuple[float, float]) -> dict[str, object]:
    return {"city": city, "state": state, "lat": coord[0], "lon": coord[1]}


def _stop(row: ReceiptRow) -> dict[str, object]:
    return {
        "name": row.name,
        "city": row.city,
        "state": row.state,
        "lat": row.lat,
        "lon": row.lon,
        "mile": round(row.mile, 2),
        "price_per_gallon": float(row.price_per_gallon.quantize(Decimal("0.01"))),
        "gallons": float(row.gallons),
        "cost": float(row.cost),
    }


def _error_body(err: RouteError) -> dict[str, object]:
    body: dict[str, object] = {"error": err.code, "detail": err.detail}
    if isinstance(err, CityNotFound):
        body["city_key"] = err.city_key
        body["state"] = err.state
    elif isinstance(err, OsrmRejected):
        body["osrm_code"] = err.osrm_code
    elif isinstance(err, RouteTooLong):
        body["total_miles"] = round(err.total_miles, 2)
        body["max_miles"] = err.max_miles
    elif isinstance(err, NoStationsNearRoute):
        body["nearest_station_miles"] = round(err.nearest_station_miles, 2)
    elif isinstance(err, TripInfeasible):
        body["gap_after_mile"] = round(err.gap_after_mile, 2)
    return body

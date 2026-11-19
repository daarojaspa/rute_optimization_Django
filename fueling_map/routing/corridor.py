"""Distance along the route and the candidate stations near it (spec 003 phases 0 and 1;
data-model.md RouteProfile and Candidate; research.md D3, D4, D5).

Interface (this change): `_build_profile(route)` turns OSRM's route into a `RouteProfile`: the
route points with the cumulative road miles at each. Box placement, offsets and candidate
selection are added in later changes. Units: miles, decimal degrees. Plain computation, no
Django (Principle I). The leading underscore marks module-internal helpers: the public entry
point of the feature is `routing.planner.plan_fuel_stops`.
"""

import math
from dataclasses import dataclass

from routing.osrm import Route

_EARTH_RADIUS_MI = 3958.8  # mean Earth radius


@dataclass(frozen=True)
class RouteProfile:
    """The route geometry with the miles driven from the origin at each point."""

    points: list[tuple[float, float]]  # (lat, lon) in travel order
    cumulative: list[float]  # miles from origin; [0] == 0.0; non-decreasing
    total_miles: float  # OSRM's official distance; equals cumulative[-1] unless the geometry
    # has zero length (then every cumulative value is 0.0 and there is nothing to scale)


def _haversine_miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance in miles between two (lat, lon) points.

    Haversine, not a flat lat/lon formula: a degree of longitude is about 0.77 of a degree of
    latitude at 40 N, so a planar formula is off by roughly 25% on east-west legs.
    """
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * (
        math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_MI * math.asin(math.sqrt(h))


def _build_profile(route: Route) -> RouteProfile:
    """Cumulative miles at each geometry point, scaled so the last equals the official total.

    The route geometry is simplified, so summed haversine legs slightly underestimate the road
    distance (corners are cut). Every cumulative value is multiplied by official / summed so
    station offsets line up with real road miles (FR-002). A geometry of zero length keeps all
    distances at zero instead of dividing by zero.
    """
    points = route.geometry
    summed = [0.0]
    for previous, current in zip(points, points[1:], strict=False):
        summed.append(summed[-1] + _haversine_miles(previous, current))

    if summed[-1] == 0.0:
        return RouteProfile(points, summed, route.total_miles)
    ratio = route.total_miles / summed[-1]
    return RouteProfile(points, [miles * ratio for miles in summed], route.total_miles)

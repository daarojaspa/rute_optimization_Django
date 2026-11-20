"""Distance along the route and the candidate stations near it (spec 003 phases 0 and 1;
data-model.md RouteProfile and Candidate; research.md D3, D4, D5).

Interface (so far): `_build_profile(route)` turns OSRM's route into a `RouteProfile`: the route
points with the cumulative road miles at each. `_boxes(profile)` covers the route with
overlapping search boxes, the coarse filter for candidate stations. Offsets and candidate
selection are added in later changes. Units: miles, decimal degrees. Plain computation, no
Django (Principle I). The leading underscore marks module-internal helpers: the public entry
point of the feature is `routing.planner.plan_fuel_stops`.
"""

import math
from bisect import bisect_right
from dataclasses import dataclass

from routing import params
from routing.errors import RouteTooLong
from routing.osrm import Route

_EARTH_RADIUS_MI = 3958.8  # mean Earth radius
_MILES_PER_DEG_LAT = _EARTH_RADIUS_MI * math.pi / 180  # about 69.09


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


@dataclass(frozen=True)
class _Box:
    """A window of the route (a mile range) and a lat/lon rectangle that contains it.

    The rectangle is a coarse filter: it holds every point within `MAX_DETOUR_MI` of the
    window, plus some extra at the corners. Whether a station really is within reach is
    decided later by projecting it onto the route.
    """

    start_mile: float
    end_mile: float
    width_mi: float  # the full band centred on the route; half of it is MAX_DETOUR_MI
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float

    def contains(self, lat: float, lon: float) -> bool:
        """True if (lat, lon) lies inside the coarse rectangle."""
        return self.lat_min <= lat <= self.lat_max and self.lon_min <= lon <= self.lon_max


def _point_at(profile: RouteProfile, mile: float) -> tuple[float, float]:
    """The (lat, lon) at `mile` along the route, interpolated linearly inside a segment."""
    cumulative = profile.cumulative
    index = min(max(bisect_right(cumulative, mile) - 1, 0), len(cumulative) - 1)
    if index == len(cumulative) - 1:
        return profile.points[-1]
    span = cumulative[index + 1] - cumulative[index]
    if span == 0.0:
        return profile.points[index]
    t = (mile - cumulative[index]) / span
    (lat1, lon1), (lat2, lon2) = profile.points[index], profile.points[index + 1]
    return lat1 + t * (lat2 - lat1), lon1 + t * (lon2 - lon1)


def _make_box(profile: RouteProfile, start_mile: float, end_mile: float) -> _Box:
    """Build the box for one mile window: bound the window's points, then widen by the detour."""
    lo = bisect_right(profile.cumulative, start_mile)
    hi = bisect_right(profile.cumulative, end_mile)
    window = [
        _point_at(profile, start_mile),
        *profile.points[lo:hi],
        _point_at(profile, end_mile),
    ]
    lats = [lat for lat, _ in window]
    lons = [lon for _, lon in window]

    lat_margin = params.MAX_DETOUR_MI / _MILES_PER_DEG_LAT
    # A degree of longitude shrinks toward the poles; use the most poleward latitude so the
    # margin is never too small. Capped just short of 90 so the division stays finite.
    widest_lat = min(max(abs(min(lats)), abs(max(lats))) + lat_margin, 89.0)
    lon_margin = lat_margin / math.cos(math.radians(widest_lat))
    return _Box(
        start_mile=start_mile,
        end_mile=end_mile,
        width_mi=params.BOX_WIDTH_MI,
        lat_min=min(lats) - lat_margin,
        lat_max=max(lats) + lat_margin,
        lon_min=min(lons) - lon_margin,
        lon_max=max(lons) + lon_margin,
    )


def _boxes(profile: RouteProfile) -> list[_Box]:
    """Cover the route with overlapping boxes, one every `BOX_SPACING_MI` miles.

    Count is ceil(total / spacing), at least 1. Each box is `BOX_LENGTH_MI` long (1.1 x the
    spacing), so neighbours overlap and no route mile is uncovered; the last box is cut at
    the end of the route. More than `MAX_BOXES` boxes raises `RouteTooLong` (FR-003a): the
    cap bounds the work per request, and the message tells the client how to proceed.
    """
    total = profile.total_miles
    count = max(1, math.ceil(total / params.BOX_SPACING_MI))
    if count > params.MAX_BOXES:
        raise RouteTooLong(total, params.MAX_BOXES * params.BOX_SPACING_MI)
    return [
        _make_box(
            profile,
            i * params.BOX_SPACING_MI,
            min(i * params.BOX_SPACING_MI + params.BOX_LENGTH_MI, total),
        )
        for i in range(count)
    ]

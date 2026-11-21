"""Distance along the route and the candidate stations near it (spec 003 phases 0 and 1;
data-model.md RouteProfile and Candidate; research.md D3, D4, D5).

Interface (so far): `_build_profile(route)` turns OSRM's route into a `RouteProfile`: the route
points with the cumulative road miles at each. `_boxes(profile)` covers the route with
overlapping search boxes, the coarse filter for candidate stations. `candidates(profile,
stations)` returns the stations that are really near the route, each with its offset (miles
along the route) and detour (sideways miles), sorted in travel order.
Units: miles, decimal degrees. Plain computation, no Django (Principle I). The leading
underscore marks module-internal helpers: the public entry point of the feature is
`routing.planner.plan_fuel_stops`.
"""

import math
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from routing import params
from routing.errors import NoStationsNearRoute, RouteTooLong
from routing.osrm import Route
from routing.station import Station

_EARTH_RADIUS_MI = 3958.8  # mean Earth radius
_MILES_PER_DEG_LAT = _EARTH_RADIUS_MI * math.pi / 180  # about 69.09
_TOLERANCE = 0.001  # absolute tolerance for comparing two exact float values (FR-007)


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


@dataclass(frozen=True)
class Candidate:
    """A station near the route, with where it sits (data-model.md Candidate)."""

    station: Station
    offset: float  # miles along the route to the point nearest the station; exact
    detour: float  # sideways miles from the route to the station; exact, <= MAX_DETOUR_MI
    price: float  # USD per gallon, same as station.price; exact


def _project(
    profile: RouteProfile, station: Station, segments: Iterable[int]
) -> tuple[float, float]:
    """(offset, detour) of the station against the best of the given route segments.

    Each segment is projected in a local flat frame centred on it (miles east and north). That
    is accurate over the few miles of a detour, while a flat frame over the whole route would
    not be (research D3). The nearest segment wins; on equal distance the lower offset wins.
    Segment `i` runs from point `i` to point `i + 1`.
    """
    best: tuple[float, float] | None = None
    for i in segments:
        (lat1, lon1), (lat2, lon2) = profile.points[i], profile.points[i + 1]
        east = math.cos(math.radians((lat1 + lat2) / 2)) * _MILES_PER_DEG_LAT
        ax, ay = 0.0, 0.0
        bx, by = (lon2 - lon1) * east, (lat2 - lat1) * _MILES_PER_DEG_LAT
        px, py = (station.lon - lon1) * east, (station.lat - lat1) * _MILES_PER_DEG_LAT
        length_sq = (bx - ax) ** 2 + (by - ay) ** 2
        t = 0.0 if length_sq == 0.0 else max(0.0, min(1.0, (px * bx + py * by) / length_sq))
        detour = math.hypot(px - t * bx, py - t * by)
        offset = profile.cumulative[i] + t * (profile.cumulative[i + 1] - profile.cumulative[i])
        if best is None or (detour, offset) < (best[1], best[0]):
            best = (offset, detour)
    assert best is not None  # callers always pass at least one segment
    return best


def _segments_in(profile: RouteProfile, box: _Box) -> range:
    """Indices of the route segments that touch the box's mile window (at least one)."""
    last = len(profile.points) - 2
    first = min(max(bisect_right(profile.cumulative, box.start_mile) - 1, 0), last)
    stop = min(max(bisect_right(profile.cumulative, box.end_mile), first + 1), last + 1)
    return range(first, stop)


def _rect_miles(box: _Box, station: Station) -> float:
    """Miles from the station to the box's rectangle; 0 inside. Never above the true distance
    to the route stretch the box holds, because the rectangle contains that stretch."""
    dlat = max(box.lat_min - station.lat, 0.0, station.lat - box.lat_max)
    dlon = max(box.lon_min - station.lon, 0.0, station.lon - box.lon_max)
    return _MILES_PER_DEG_LAT * math.hypot(dlat, dlon * math.cos(math.radians(station.lat)))


def _nearest_miles(profile: RouteProfile, stations: Sequence[Station]) -> float:
    """Sideways miles from the route to the closest station; only used to explain a failure.

    Projecting every station onto every segment is exact but slow (seconds for thousands of
    stations on a long route). Stations are tried nearest-rectangle first and the search stops
    once the next rectangle is already farther than the best distance found, so the answer is
    the same and only a handful of stations are projected.
    """
    boxes = _boxes(profile)
    ranked = sorted((min(_rect_miles(box, s) for box in boxes), i) for i, s in enumerate(stations))
    best = math.inf
    for lower_bound, i in ranked:
        if lower_bound >= best:
            break
        for box in boxes:
            if _rect_miles(box, stations[i]) < best:
                _, detour = _project(profile, stations[i], _segments_in(profile, box))
                best = min(best, detour)
    return best


def candidates(profile: RouteProfile, stations: Sequence[Station]) -> list[Candidate]:
    """The stations within `MAX_DETOUR_MI` of the route, in travel order (FR-004 to FR-008).

    A station is kept if it falls in at least one search box and then lies within half the box
    width of the route; a station in two overlapping boxes is projected once, against the
    segments of every box it falls in. Values stay exact (never rounded here). Sorted by offset,
    then detour, then OPIS id, so identical input gives identical output; twins are removed. Raises
    `NoStationsNearRoute`, carrying the closest station's sideways distance, if none qualifies.
    """
    boxes = _boxes(profile)
    kept: list[Candidate] = []
    for station in stations:
        hit = [box for box in boxes if box.contains(station.lat, station.lon)]
        if not hit:
            continue
        segments = sorted({i for box in hit for i in _segments_in(profile, box)})
        offset, detour = _project(profile, station, segments)
        if detour <= params.MAX_DETOUR_MI or math.isclose(
            detour, params.MAX_DETOUR_MI, abs_tol=_TOLERANCE
        ):
            kept.append(Candidate(station, offset, detour, station.price))

    if not kept:
        raise NoStationsNearRoute(_nearest_miles(profile, stations))
    kept.sort(key=lambda c: (c.offset, c.detour, c.station.opis_id))
    return _dedupe(kept)


def _dedupe(sorted_candidates: list[Candidate]) -> list[Candidate]:
    """Drop a candidate that matches the previous kept one on offset, detour and price (FR-006).

    "Matches" is `math.isclose` with an absolute tolerance of 0.001 (FR-007). The input is
    already sorted by offset, detour and OPIS id, so twins are adjacent and the lowest OPIS id
    of a group is the one that stays.
    """
    unique: list[Candidate] = []
    for current in sorted_candidates:
        if unique and all(
            math.isclose(a, b, abs_tol=_TOLERANCE)
            for a, b in (
                (current.offset, unique[-1].offset),
                (current.detour, unique[-1].detour),
                (current.price, unique[-1].price),
            )
        ):
            continue
        unique.append(current)
    return unique

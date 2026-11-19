"""Behavior spec for the route profile and the candidate-station corridor (spec 003).

Distances along the route are real road miles: haversine sums scaled to OSRM's official total
(FR-001, FR-002, research D3). No Django, no database, no network.
"""

import pytest

from routing.corridor import _build_profile, _haversine_miles
from routing.osrm import Route

EQUATOR_DEG_MILES = 69.0933  # one degree of longitude on the equator, R = 3958.8 mi


def _route(geometry: list[tuple[float, float]], total_miles: float) -> Route:
    return Route(geometry=geometry, total_miles=total_miles)


# ---- User Story 3: accurate distance along the route -------------------------------------


def test_first_point_is_at_mile_zero() -> None:
    profile = _build_profile(_route([(0.0, 0.0), (0.0, 1.0), (0.0, 2.0)], 150.0))

    assert profile.cumulative[0] == 0.0


def test_cumulative_miles_never_decrease() -> None:
    geometry = [(0.0, 0.0), (0.5, 1.0), (0.5, 1.0), (1.0, 3.0), (0.2, 4.0)]

    cumulative = _build_profile(_route(geometry, 500.0)).cumulative

    assert all(a <= b for a, b in zip(cumulative, cumulative[1:], strict=False))


def test_last_point_equals_official_total_miles() -> None:
    profile = _build_profile(_route([(0.0, 0.0), (0.3, 1.0), (1.0, 2.5)], 321.987))

    assert profile.cumulative[-1] == pytest.approx(321.987, abs=0.01)
    assert profile.total_miles == 321.987


def test_scaling_ratio_applied_to_every_point() -> None:
    # Two equal legs; the official distance is 10% longer than the straight-line sum, so every
    # cumulative value is scaled by 1.1, not just the last one.
    leg = EQUATOR_DEG_MILES
    profile = _build_profile(_route([(0.0, 0.0), (0.0, 1.0), (0.0, 2.0)], 2 * leg * 1.1))

    assert profile.cumulative[1] == pytest.approx(leg * 1.1, abs=0.01)
    assert profile.cumulative[2] == pytest.approx(2 * leg * 1.1, abs=0.01)


def test_east_west_leg_at_40_north_uses_great_circle_distance() -> None:
    miles = _haversine_miles((40.0, -100.0), (40.0, -99.0))

    # cos(40 degrees) * 69.09 = 52.9; a flat lat/lon formula would give about 69.
    assert miles == pytest.approx(52.9, abs=0.2)


def test_haversine_of_one_degree_of_latitude_is_69_miles() -> None:
    assert _haversine_miles((10.0, 0.0), (11.0, 0.0)) == pytest.approx(69.09, abs=0.01)


def test_two_point_route_gives_two_entries() -> None:
    profile = _build_profile(_route([(0.0, 0.0), (0.0, 1.0)], 80.0))

    assert len(profile.cumulative) == 2
    assert profile.points == [(0.0, 0.0), (0.0, 1.0)]


def test_zero_length_geometry_leaves_distances_zero_without_dividing_by_zero() -> None:
    profile = _build_profile(_route([(5.0, 5.0), (5.0, 5.0), (5.0, 5.0)], 12.0))

    assert profile.cumulative == [0.0, 0.0, 0.0]
    assert profile.total_miles == 12.0

"""Behavior spec for the route profile and the candidate-station corridor (spec 003).

Distances along the route are real road miles: haversine sums scaled to OSRM's official total
(FR-001, FR-002, research D3). No Django, no database, no network.
"""

import pytest

from routing import params
from routing.corridor import RouteProfile, _boxes, _build_profile, _haversine_miles
from routing.errors import RouteTooLong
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


# ---- User Story 2: search boxes along the route -------------------------------------------


def _straight_profile(total_miles: float) -> RouteProfile:
    """A west-to-east route along the equator with `total_miles` of road."""
    degrees = total_miles / EQUATOR_DEG_MILES
    geometry = [(0.0, 0.0), (0.0, degrees / 2), (0.0, degrees)]
    return _build_profile(_route(geometry, total_miles))


@pytest.mark.parametrize(("total", "expected"), [(120.0, 3), (100.0, 2), (100.5, 3), (49.0, 1)])
def test_box_count_is_total_miles_over_50_rounded_up(total: float, expected: int) -> None:
    assert len(_boxes(_straight_profile(total))) == expected


def test_box_count_is_clamped_to_at_least_one() -> None:
    assert len(_boxes(_straight_profile(0.5))) == 1


def test_route_of_exactly_10000_miles_needs_200_boxes_and_is_accepted() -> None:
    assert len(_boxes(_straight_profile(10000.0))) == 200


def test_route_needing_more_than_200_boxes_raises_RouteTooLong() -> None:
    with pytest.raises(RouteTooLong, match="split") as caught:
        _boxes(_straight_profile(10000.5))

    assert caught.value.total_miles == pytest.approx(10000.5)
    assert caught.value.max_miles == 10000.0


def test_boxes_overlap_so_no_route_mile_is_uncovered() -> None:
    profile = _straight_profile(237.0)

    boxes = _boxes(profile)

    assert boxes[0].start_mile == 0.0
    assert boxes[-1].end_mile == pytest.approx(237.0)
    for previous, following in zip(boxes, boxes[1:], strict=False):
        assert following.start_mile <= previous.end_mile  # windows touch or overlap
        assert following.start_mile > previous.start_mile


def test_box_length_is_1_point_1_times_spacing_and_width_a_quarter_of_length() -> None:
    first = _boxes(_straight_profile(500.0))[0]

    assert first.end_mile - first.start_mile == pytest.approx(55.0)
    assert first.width_mi == pytest.approx(13.75)
    assert first.width_mi == pytest.approx(0.25 * (first.end_mile - first.start_mile))


def test_coarse_bound_contains_points_within_max_detour_of_the_window() -> None:
    first = _boxes(_straight_profile(200.0))[0]
    side = params.MAX_DETOUR_MI / EQUATOR_DEG_MILES  # degrees of latitude at the detour limit

    assert first.contains(side * 0.99, 25.0 / EQUATOR_DEG_MILES)
    assert first.contains(-side * 0.99, 25.0 / EQUATOR_DEG_MILES)


def test_coarse_bound_excludes_points_far_from_the_window() -> None:
    first = _boxes(_straight_profile(200.0))[0]

    assert not first.contains(2.0, 25.0 / EQUATOR_DEG_MILES)  # 138 miles north
    assert not first.contains(0.0, 150.0 / EQUATOR_DEG_MILES)  # beyond the window's east end


def test_box_bound_on_a_bent_route_covers_the_interior_vertices() -> None:
    # The route bends north in the middle of the first window; the bound must include the bend.
    geometry = [(0.0, 0.0), (0.4, 0.4), (0.0, 0.8)]
    profile = _build_profile(_route(geometry, 78.0))

    first = _boxes(profile)[0]

    assert first.contains(0.4, 0.4)

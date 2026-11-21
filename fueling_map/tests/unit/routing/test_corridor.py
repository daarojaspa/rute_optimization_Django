"""Behavior spec for the route profile and the candidate-station corridor (spec 003).

Distances along the route are real road miles: haversine sums scaled to OSRM's official total
(FR-001, FR-002, research D3). No Django, no database, no network.
"""

import math
import random

import pytest

from routing import params
from routing.corridor import (
    RouteProfile,
    _boxes,
    _build_profile,
    _haversine_miles,
    _nearest_miles,
    _project,
    candidates,
)
from routing.errors import NoStationsNearRoute, RouteTooLong
from routing.osrm import Route
from routing.station import Station

EQUATOR_DEG_MILES = 3958.8 * math.pi / 180  # miles per degree on the equator, R = 3958.8 mi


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


# ---- User Story 2: which stations are candidates, and where they sit on the route ---------

MAX_DETOUR_DEG = params.MAX_DETOUR_MI / EQUATOR_DEG_MILES  # degrees of latitude


def _stop(opis_id: int, lat: float, lon: float, price: float = 3.5) -> Station:
    return Station(opis_id, f"STOP {opis_id}", "Town", "TX", lat, lon, price)


def _at_mile(mile: float, north_miles: float = 0.0) -> tuple[float, float]:
    """(lat, lon) of a point `mile` along the equator route and `north_miles` off it."""
    return north_miles / EQUATOR_DEG_MILES, mile / EQUATOR_DEG_MILES


def test_station_within_half_box_width_of_route_is_kept() -> None:
    result = candidates(_straight_profile(200.0), [_stop(1, *_at_mile(80.0, north_miles=6.0))])

    assert [c.station.opis_id for c in result] == [1]


def test_station_beyond_half_box_width_is_dropped() -> None:
    near = _stop(1, *_at_mile(80.0, north_miles=1.0))
    too_far = _stop(2, *_at_mile(80.0, north_miles=7.5))

    result = candidates(_straight_profile(200.0), [near, too_far])

    assert [c.station.opis_id for c in result] == [1]


def test_station_exactly_on_the_half_width_edge_is_kept() -> None:
    edge = _stop(1, MAX_DETOUR_DEG, 80.0 / EQUATOR_DEG_MILES)

    result = candidates(_straight_profile(200.0), [edge, _stop(2, *_at_mile(10.0))])

    assert 1 in [c.station.opis_id for c in result]


def test_station_beyond_route_end_is_dropped() -> None:
    past_the_end = _stop(1, *_at_mile(230.0))  # 30 miles beyond the destination
    on_route = _stop(2, *_at_mile(100.0))

    result = candidates(_straight_profile(200.0), [past_the_end, on_route])

    assert [c.station.opis_id for c in result] == [2]


def test_no_station_in_any_box_raises_NoStationsNearRoute_with_nearest_distance() -> None:
    far = [_stop(1, 3.0, 1.0), _stop(2, -5.0, 1.5)]  # about 207 and 345 miles off the route

    with pytest.raises(NoStationsNearRoute) as caught:
        candidates(_straight_profile(200.0), far)

    assert caught.value.nearest_station_miles == pytest.approx(3.0 * EQUATOR_DEG_MILES, abs=1.0)


def test_offset_is_miles_along_route_to_the_projected_point() -> None:
    result = candidates(_straight_profile(200.0), [_stop(1, *_at_mile(75.0, north_miles=3.0))])

    assert result[0].offset == pytest.approx(75.0, abs=0.05)


def test_detour_is_perpendicular_distance_to_the_route() -> None:
    result = candidates(_straight_profile(200.0), [_stop(1, *_at_mile(75.0, north_miles=3.0))])

    assert result[0].detour == pytest.approx(3.0, abs=0.05)


def test_candidates_are_sorted_by_offset_then_detour_then_opis_id() -> None:
    stations = [
        _stop(4, *_at_mile(120.0)),
        _stop(3, *_at_mile(60.0, north_miles=2.0)),
        _stop(2, *_at_mile(60.0, north_miles=1.0), price=3.1),
        _stop(1, *_at_mile(10.0)),
    ]

    result = candidates(_straight_profile(200.0), stations)

    assert [c.station.opis_id for c in result] == [1, 2, 3, 4]


def test_station_in_two_overlapping_boxes_appears_once() -> None:
    stations = [_stop(1, *_at_mile(52.0, north_miles=2.0)), _stop(2, *_at_mile(150.0))]

    result = candidates(_straight_profile(200.0), stations)

    assert [c.station.opis_id for c in result] == [1, 2]


def test_prices_offsets_and_detours_are_not_rounded_during_computation() -> None:
    result = candidates(
        _straight_profile(200.0), [_stop(1, *_at_mile(33.3333, north_miles=2.2222), price=3.4567)]
    )

    assert result[0].price == 3.4567
    assert result[0].offset != round(result[0].offset, 2)
    assert result[0].detour != round(result[0].detour, 2)


def test_same_offset_detour_and_price_keeps_one_station() -> None:
    twins = [_stop(7, *_at_mile(60.0, north_miles=2.0)), _stop(5, *_at_mile(60.0, north_miles=2.0))]

    result = candidates(_straight_profile(200.0), twins)

    assert [c.station.opis_id for c in result] == [5]  # the lower OPIS id survives


def test_prices_within_0_001_count_as_equal() -> None:
    same = [
        _stop(1, *_at_mile(60.0, north_miles=2.0), price=3.5000),
        _stop(2, *_at_mile(60.0, north_miles=2.0), price=3.5004),
    ]
    different = [
        _stop(1, *_at_mile(60.0, north_miles=2.0), price=3.500),
        _stop(2, *_at_mile(60.0, north_miles=2.0), price=3.502),
    ]

    assert len(candidates(_straight_profile(200.0), same)) == 1
    assert len(candidates(_straight_profile(200.0), different)) == 2


def test_stations_at_the_same_offset_with_different_detours_are_both_kept() -> None:
    pair = [_stop(1, *_at_mile(60.0, north_miles=1.0)), _stop(2, *_at_mile(60.0, north_miles=4.0))]

    assert len(candidates(_straight_profile(200.0), pair)) == 2


def test_nearest_distance_for_the_error_matches_projecting_every_station_on_every_segment() -> None:
    rng = random.Random(3)
    geometry = [(10.0 + 2.0 * math.sin(i / 5), -100.0 + i * 0.3) for i in range(80)]
    profile = _build_profile(_route(geometry, 1500.0))
    stations = [_stop(i, rng.uniform(0.0, 20.0), rng.uniform(-105.0, -70.0)) for i in range(300)]
    all_segments = range(len(profile.points) - 1)

    exact = min(_project(profile, s, all_segments)[1] for s in stations)

    assert _nearest_miles(profile, stations) == pytest.approx(exact, abs=1e-9)

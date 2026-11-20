"""Behavior spec for the fuel-stop planner (spec 003 User Story 1; constitution II).

Tests use a short 100-mile usable range so every plan can be checked by hand: the tank holds
100 miles of usable fuel, 10 mpg, so 1 gallon = 10 miles. Candidates are built directly (the
planner receives them already sorted, FR-009). No Django, no database, no network.
"""

import random
from collections.abc import Sequence
from decimal import Decimal

import pytest

from routing.corridor import Candidate
from routing.errors import NoStationsNearRoute, TripInfeasible
from routing.planner import FuelStrategy, NearestCheaper, _plan
from routing.pricing import Purchase
from routing.station import Station

RANGE = 100.0  # miles of usable fuel in a full tank for these tests


def _c(opis_id: int, offset: float, price: float, detour: float = 0.0) -> Candidate:
    station = Station(opis_id, f"STOP {opis_id}", "Town", "TX", 35.0, -101.0, price)
    return Candidate(station, offset, detour, price)


def _plan_for(
    candidates: list[Candidate], total: float, strategy: FuelStrategy | None = None
) -> list[Purchase]:
    return _plan(candidates, total, RANGE, strategy)


def _summary(purchases: list[Purchase]) -> list[tuple[int, Decimal]]:
    return [(p.station.opis_id, p.gallons) for p in purchases]


def _gal(value: str) -> Decimal:
    return Decimal(value)


# ---- the buying policy --------------------------------------------------------------------


def test_buys_only_enough_to_reach_the_nearest_cheaper_station() -> None:
    stations = [_c(1, 60, 3.0), _c(2, 120, 2.0)]

    purchases = _plan_for(stations, total=200)

    # Origin -> 1 leaves 40 miles in the tank; reaching 2 needs 60, so buy 20 miles (2 gal).
    # Station 2 is the final stop: the 0 left in the tank is topped up to 100 miles (10 gal).
    assert _summary(purchases) == [(1, _gal("2")), (2, _gal("10"))]


def test_nearest_cheaper_wins_over_a_cheaper_one_further_along() -> None:
    stations = [_c(1, 60, 3.0), _c(2, 110, 2.5), _c(3, 150, 2.0), _c(4, 200, 2.2)]

    purchases = _plan_for(stations, total=260)

    # From 1, both 2 (2.5) and 3 (2.0) are cheaper; the plan goes to 2, the nearest, and buys
    # only the 10 miles missing (1 gal), not enough to reach 3.
    assert _summary(purchases) == [(1, _gal("1")), (2, _gal("4")), (3, _gal("10")), (4, _gal("5"))]


def test_fills_to_capacity_and_goes_to_cheapest_when_none_is_cheaper() -> None:
    stations = [_c(1, 50, 2.0), _c(2, 90, 3.0), _c(3, 140, 2.5), _c(4, 200, 2.8)]

    purchases = _plan_for(stations, total=250)

    # Nothing in range of 1 is cheaper, so it fills the tank (50 miles = 5 gal) and drives on
    # to the cheapest station in range (3), skipping the dearer 2 entirely.
    assert _summary(purchases) == [(1, _gal("5")), (3, _gal("9")), (4, _gal("6"))]


def test_station_at_exactly_usable_range_is_reachable() -> None:
    purchases = _plan_for([_c(1, 100.0, 2.0)], total=150)

    assert _summary(purchases) == [(1, _gal("10"))]


def test_station_just_beyond_usable_range_is_not_reachable() -> None:
    with pytest.raises(TripInfeasible) as caught:
        _plan_for([_c(1, 100.01, 2.0)], total=150)

    assert caught.value.gap_after_mile == 0.0


@pytest.mark.parametrize("seed", range(5))
def test_equal_prices_break_by_lower_mile_then_lower_detour_then_lower_opis_id(
    seed: int,
) -> None:
    by_detour = [_c(1, 40, 2.0, detour=2.0), _c(2, 40, 2.0, detour=1.0), _c(3, 40, 2.0, detour=1.0)]
    by_mile = [_c(10, 60, 2.0), _c(11, 30, 2.0)]
    rng = random.Random(seed)

    detour_input = by_detour[:]
    rng.shuffle(detour_input)
    mile_input = by_mile[:]
    rng.shuffle(mile_input)
    detour_input.sort(key=lambda c: (c.offset, c.detour, c.station.opis_id))  # planner input order
    mile_input.sort(key=lambda c: c.offset)

    assert [p.station.opis_id for p in _plan_for(detour_input, total=120)] == [2]
    assert [p.station.opis_id for p in _plan_for(mile_input, total=120)] == [11]


def test_stops_are_strictly_increasing_in_mile() -> None:
    stations = [_c(1, 50, 2.0), _c(2, 90, 3.0), _c(3, 140, 2.5), _c(4, 200, 2.8)]

    miles = [p.mile for p in _plan_for(stations, total=250)]

    assert miles == sorted(set(miles))


def test_origin_fuel_is_free() -> None:
    purchases = _plan_for([_c(1, 60, 2.0)], total=120)

    # The full tank at the origin is not billed: only the 60 miles missing at the final stop.
    assert _summary(purchases) == [(1, _gal("6"))]
    assert all(p.mile > 0 for p in purchases)


def test_final_station_refuels_the_tank_and_is_charged() -> None:
    purchases = _plan_for([_c(1, 60, 2.0)], total=130)

    # Only 70 miles remain after the stop, but the tank is topped up to full and charged.
    assert _summary(purchases) == [(1, _gal("6"))]


def test_final_stop_is_the_cheapest_candidate_within_range_of_the_destination() -> None:
    stations = [_c(1, 70, 3.0), _c(2, 90, 2.0), _c(3, 130, 2.5)]

    purchases = _plan_for(stations, total=160)

    # All three can reach the destination; 2 is the cheapest, so the plan ends there and
    # never visits the dearer 1 or 3.
    assert [p.station.opis_id for p in purchases] == [2]


def test_plan_continues_past_a_cheaper_station_that_is_not_the_final_stop() -> None:
    stations = [_c(1, 60, 3.0), _c(2, 110, 2.5), _c(3, 150, 2.0)]

    purchases = _plan_for(stations, total=200)

    # Station 2 could also reach the destination, but 3 is cheaper and is the final stop.
    assert _summary(purchases) == [(1, _gal("1")), (2, _gal("4")), (3, _gal("10"))]


def test_two_stations_at_the_same_mile_choose_the_cheaper() -> None:
    stations = [_c(1, 60, 3.0), _c(2, 120, 2.5, detour=1.0), _c(3, 120, 2.0, detour=2.0)]

    purchases = _plan_for(stations, total=200)

    assert [p.station.opis_id for p in purchases] == [1, 3]


def test_detour_miles_are_not_consumed_or_purchased() -> None:
    on_route = [_c(1, 60, 3.0), _c(2, 120, 2.0)]
    off_route = [_c(1, 60, 3.0, detour=6.0), _c(2, 120, 2.0, detour=6.5)]

    assert _summary(_plan_for(off_route, total=200)) == _summary(_plan_for(on_route, total=200))


def test_short_trip_within_range_needs_no_stops() -> None:
    assert _plan_for([_c(1, 50, 2.0)], total=100) == []


def test_identical_input_gives_identical_output() -> None:
    stations = [_c(1, 50, 2.0), _c(2, 90, 3.0), _c(3, 140, 2.5), _c(4, 200, 2.8)]

    assert _plan_for(stations, total=250) == _plan_for(stations, total=250)


# ---- failures -----------------------------------------------------------------------------


def test_gap_longer_than_usable_range_raises_TripInfeasible_with_gap_mile() -> None:
    with pytest.raises(TripInfeasible) as caught:
        _plan_for([_c(1, 50, 2.0), _c(2, 200, 2.0)], total=250)

    assert caught.value.gap_after_mile == 50.0


def test_last_station_too_far_from_the_destination_raises_TripInfeasible() -> None:
    with pytest.raises(TripInfeasible) as caught:
        _plan_for([_c(1, 50, 2.0)], total=200)

    assert caught.value.gap_after_mile == 50.0


def test_no_candidate_within_range_of_origin_raises_TripInfeasible() -> None:
    with pytest.raises(TripInfeasible) as caught:
        _plan_for([_c(1, 150, 2.0)], total=250)

    assert caught.value.gap_after_mile == 0.0


def test_empty_candidates_raise_NoStationsNearRoute() -> None:
    with pytest.raises(NoStationsNearRoute):
        _plan_for([], total=250)


# ---- the strategy (FR-012) ----------------------------------------------------------------


def test_default_strategy_is_nearest_cheaper_else_fill_and_go_to_cheapest() -> None:
    strategy = NearestCheaper()
    reachable = [_c(1, 30, 3.0), _c(2, 50, 2.0), _c(3, 70, 1.5)]
    dearer = [_c(1, 30, 3.0), _c(2, 50, 2.5), _c(3, 70, 2.2)]

    assert strategy.next_stop(2.8, reachable).station.opis_id == 2  # nearest cheaper, not 3
    assert strategy.next_stop(1.0, dearer).station.opis_id == 3  # none cheaper: cheapest in range
    assert strategy.miles_to_buy(2.8, reachable[1], gap_mi=50, tank_mi=20, range_mi=RANGE) == 30
    assert strategy.miles_to_buy(1.0, dearer[2], gap_mi=70, tank_mi=20, range_mi=RANGE) == 80


class _AlwaysNextStationAndFill:
    """A deliberately different strategy: stop at every station and fill up each time."""

    def next_stop(self, price_here: float, reachable: Sequence[Candidate]) -> Candidate:
        return reachable[0]

    def miles_to_buy(
        self, price_here: float, pick: Candidate, gap_mi: float, tank_mi: float, range_mi: float
    ) -> float:
        return range_mi - tank_mi


def test_a_different_strategy_changes_the_stops_without_changing_the_planner_flow() -> None:
    stations = [_c(1, 50, 2.0), _c(2, 90, 3.0), _c(3, 140, 2.5), _c(4, 200, 2.8)]

    default = _plan_for(stations, total=250)
    other = _plan_for(stations, total=250, strategy=_AlwaysNextStationAndFill())

    assert [p.station.opis_id for p in default] == [1, 3, 4]
    assert [p.station.opis_id for p in other] == [1, 2, 3, 4]  # visits the dear station 2 too
    assert other[-1].station.opis_id == 4  # both still end at the final stop


def test_strategy_chooses_next_stop_and_gallons_to_buy() -> None:
    calls: list[float] = []

    class Spy(_AlwaysNextStationAndFill):
        def miles_to_buy(
            self, price_here: float, pick: Candidate, gap_mi: float, tank_mi: float, range_mi: float
        ) -> float:
            calls.append(gap_mi)
            return super().miles_to_buy(price_here, pick, gap_mi, tank_mi, range_mi)

    purchases = _plan_for([_c(1, 60, 2.0), _c(2, 120, 2.0)], total=200, strategy=Spy())

    assert calls == [60.0, 60.0]  # asked once per hop: origin->1, 1->2
    # 1: top up the 60 miles used; 2 (the final stop): arrives with 40 left, tops up 60.
    assert _summary(purchases) == [(1, _gal("6")), (2, _gal("6"))]

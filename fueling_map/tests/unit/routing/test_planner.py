"""Behavior spec for the fuel-stop planner (spec 003 User Story 1; constitution II).

Tests use a short 100-mile usable range so every plan can be checked by hand: the tank holds
100 miles of usable fuel, 10 mpg, so 1 gallon = 10 miles. Candidates are built directly (the
planner receives them already sorted, FR-009). No Django, no database, no network.
"""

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

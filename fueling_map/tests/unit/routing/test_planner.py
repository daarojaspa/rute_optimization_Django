"""Behavior spec for the fuel-stop planner's strategy (spec 003 FR-012; constitution II).

Candidates are built directly. No Django, no database, no network.
"""

from routing.corridor import Candidate
from routing.planner import NearestCheaper
from routing.station import Station

RANGE = 100.0  # miles of usable fuel in a full tank for these tests


def _c(opis_id: int, offset: float, price: float, detour: float = 0.0) -> Candidate:
    station = Station(opis_id, f"STOP {opis_id}", "Town", "TX", 35.0, -101.0, price)
    return Candidate(station, offset, detour, price)


def test_default_strategy_is_nearest_cheaper_else_fill_and_go_to_cheapest() -> None:
    strategy = NearestCheaper()
    reachable = [_c(1, 30, 3.0), _c(2, 50, 2.0), _c(3, 70, 1.5)]
    dearer = [_c(1, 30, 3.0), _c(2, 50, 2.5), _c(3, 70, 2.2)]

    assert strategy.next_stop(2.8, reachable).station.opis_id == 2  # nearest cheaper, not 3
    assert strategy.next_stop(1.0, dearer).station.opis_id == 3  # none cheaper: cheapest in range
    assert strategy.miles_to_buy(2.8, reachable[1], gap_mi=50, tank_mi=20, range_mi=RANGE) == 30
    assert strategy.miles_to_buy(1.0, dearer[2], gap_mi=70, tank_mi=20, range_mi=RANGE) == 80

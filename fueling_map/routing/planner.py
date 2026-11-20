"""The fuel-stop planner (spec 003; plan.md; data-model.md).

Interface:
- `get_stations(loader)` returns the process-wide station list, built on the first call only.
  `loader` is a plain callable supplied by `api/repo.py`, so this module never imports Django
  or the ORM (Principle I). `reset_stations()` exists only for tests.
- `FuelStrategy` is how the next stop is chosen and how much to buy (FR-012); `NearestCheaper`
  is the constitution's policy. The planning walk that uses it and the public entry point
  `plan_fuel_stops` are added in later changes.

Model: the tank is tracked in miles of usable fuel (the reserve and the 1 gallon minimum are
already taken out of `usable_range_mi`). Detour miles are never consumed or bought; they are
covered by the reserve (constitution II). The vehicle leaves with a full tank, unbilled.
"""

import math
import threading
from collections.abc import Callable, Iterable, Sequence
from typing import Protocol

from routing.corridor import Candidate
from routing.errors import StationsDataMissing
from routing.station import Station

_TOLERANCE = 0.001  # absolute tolerance for comparing exact floats (FR-007)

_stations: tuple[Station, ...] | None = None
_lock = threading.Lock()


def get_stations(loader: Callable[[], Iterable[Station]]) -> tuple[Station, ...]:
    """Return the process-wide station tuple, building it on the first call only.

    Same check-lock-check as `routing/city_index.py`: the common case takes no lock. Raises
    `StationsDataMissing` if `loader` yields nothing (a missing database and an empty table
    look identical from here); that outcome is never cached, so a later build is picked up.
    """
    global _stations
    if _stations is not None:
        return _stations
    with _lock:
        if _stations is not None:
            return _stations
        rows = tuple(loader())
        if not rows:
            raise StationsDataMissing()
        _stations = rows
        return _stations


def reset_stations() -> None:
    """Clear the built list so the next call to get_stations rebuilds it. Tests only."""
    global _stations
    with _lock:
        _stations = None


class FuelStrategy(Protocol):
    """The two decisions at each stop: where to drive next, and how much to buy here (FR-012).

    The planner's flow (walk from the origin to the final stop, record what is bought) does
    not depend on how these are answered, so another policy can be added without changing it.
    """

    def next_stop(self, price_here: float, reachable: Sequence[Candidate]) -> Candidate:
        """Choose the next station from `reachable` (non-empty, nearest first)."""
        ...

    def miles_to_buy(
        self, price_here: float, pick: Candidate, gap_mi: float, tank_mi: float, range_mi: float
    ) -> float:
        """Miles of fuel to buy here to drive `gap_mi` to `pick`; 0 or more, never past full."""
        ...


def _cheaper(price: float, than: float) -> bool:
    """True if `price` is lower than `than` by more than the comparison tolerance."""
    return price < than and not math.isclose(price, than, abs_tol=_TOLERANCE)


def _cheapest(stations: Sequence[Candidate]) -> Candidate:
    """The lowest price; ties (within tolerance) go to the lower mile, detour, then OPIS id."""
    lowest = min(c.price for c in stations)
    tied = [c for c in stations if math.isclose(c.price, lowest, abs_tol=_TOLERANCE)]
    return min(tied, key=lambda c: (c.offset, c.detour, c.station.opis_id))


class NearestCheaper:
    """The constitution's policy: buy only enough to reach the nearest cheaper station.

    If none in range is cheaper than here, fill the tank and go to the cheapest in range.
    """

    def next_stop(self, price_here: float, reachable: Sequence[Candidate]) -> Candidate:
        for candidate in reachable:  # nearest first
            if _cheaper(candidate.price, price_here):
                # Stations at the same mile are one stop in effect: take the cheaper of them.
                same_mile = [
                    c
                    for c in reachable
                    if math.isclose(c.offset, candidate.offset, abs_tol=_TOLERANCE)
                ]
                return _cheapest(same_mile)
        return _cheapest(reachable)

    def miles_to_buy(
        self, price_here: float, pick: Candidate, gap_mi: float, tank_mi: float, range_mi: float
    ) -> float:
        if _cheaper(pick.price, price_here):
            return max(0.0, gap_mi - tank_mi)  # just enough to arrive
        return max(0.0, range_mi - tank_mi)  # nothing cheaper ahead: fill up

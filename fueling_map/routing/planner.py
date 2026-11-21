"""The fuel-stop planner (spec 003; plan.md; data-model.md).

Interface:
- `get_stations(loader)` returns the process-wide station list, built on the first call only.
  `loader` is a plain callable supplied by `api/repo.py`, so this module never imports Django
  or the ORM (Principle I). `reset_stations()` exists only for tests.
- `_plan(candidates, total_miles, usable_range_mi, strategy)` turns candidates (already sorted
  by route mile, FR-009) into the list of fuel purchases. How the next stop is chosen and how
  much to buy is a `FuelStrategy` (FR-012); `NearestCheaper` is the constitution's policy. The
  public entry point `plan_fuel_stops` is added in a later change.

Model: the tank is tracked in miles of usable fuel (the reserve and the 1 gallon minimum are
already taken out of `usable_range_mi`). Detour miles are never consumed or bought; they are
covered by the reserve (constitution II). The vehicle leaves with a full tank, unbilled.
"""

import math
import threading
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from typing import Protocol

from routing import params
from routing.corridor import Candidate, _build_profile, candidates
from routing.errors import NoStationsNearRoute, StationsDataMissing, TripInfeasible
from routing.osrm import Route
from routing.pricing import Purchase, ReceiptRow, build_receipt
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


def _first_gap(
    candidates: Sequence[Candidate], total_miles: float, range_mi: float
) -> float | None:
    """The route mile after which the next point (a station or the destination) is out of range.

    None if every consecutive gap, from the origin through the destination, fits in the range.
    The trip is feasible exactly when there is no such gap.
    """
    previous = 0.0
    for offset in [*(c.offset for c in candidates), total_miles]:
        if offset - previous > range_mi + _TOLERANCE:
            return previous
        previous = offset
    return None


def _plan(
    candidates: Sequence[Candidate],
    total_miles: float,
    usable_range_mi: float = params.USABLE_RANGE_MI,
    strategy: FuelStrategy | None = None,
) -> list[Purchase]:
    """The fuel purchases of a cost-optimal trip; raises `TripInfeasible` if it cannot be made.

    A trip no longer than the usable range needs no stop. Otherwise the plan walks from the
    origin to the final stop, the cheapest station within range of the destination (ties: lower
    mile, detour, OPIS id), asking `strategy` where to go and how much to buy at each hop, and
    there fills the tank to capacity, charged at that station's price (constitution II, terminal
    leg). Stops are strictly increasing in mile; the free fill at the origin is never recorded.
    """
    if total_miles <= usable_range_mi + _TOLERANCE:
        return []
    if not candidates:
        raise NoStationsNearRoute(math.inf)
    gap = _first_gap(candidates, total_miles, usable_range_mi)
    if gap is not None:
        raise TripInfeasible(gap)

    strategy = strategy or NearestCheaper()
    # The gap check guarantees the last station is within range of the destination.
    final = _cheapest(
        [c for c in candidates if total_miles - c.offset <= usable_range_mi + _TOLERANCE]
    )
    walkable = [c for c in candidates if c.offset <= final.offset + _TOLERANCE]
    offsets = [c.offset for c in walkable]

    purchases: list[Purchase] = []
    here: Candidate | None = None  # None is the origin: price 0, tank full, nothing to buy
    position, tank = 0.0, usable_range_mi
    while not math.isclose(position, final.offset, abs_tol=_TOLERANCE):
        price_here = here.price if here else 0.0
        lo = bisect_right(offsets, position + _TOLERANCE)
        hi = bisect_right(offsets, position + usable_range_mi + _TOLERANCE)
        pick = strategy.next_stop(price_here, walkable[lo:hi])
        gap_mi = pick.offset - position
        buy_mi = strategy.miles_to_buy(price_here, pick, gap_mi, tank, usable_range_mi)
        if here is not None and buy_mi > 0:
            purchases.append(_purchase(here, buy_mi))
        tank = max(0.0, tank + (buy_mi if here else 0.0) - gap_mi)
        position, here = pick.offset, pick

    if usable_range_mi - tank > _TOLERANCE:
        purchases.append(_purchase(final, usable_range_mi - tank))
    return purchases


def _purchase(at: Candidate, miles: float) -> Purchase:
    """Fuel for `miles` of driving, in gallons, bought at the candidate's station."""
    return Purchase(at.station, at.offset, Decimal(str(miles)) / Decimal(params.MPG))


def plan_fuel_stops(
    route: Route,
    start_coord: tuple[float, float],
    finish_coord: tuple[float, float],
    stations: Sequence[Station],
) -> tuple[list[ReceiptRow], Decimal]:
    """The cost-optimal fuel stops for `route` and what they cost: (receipt rows, total).

    Chains the route profile, the candidate stations near the route, the planning walk and the
    receipt (spec 003 phases 0, 1, 3 and 4). A trip within the usable range returns no rows and
    a zero total without looking at any station. Raises `RouteTooLong`, `NoStationsNearRoute`
    or `TripInfeasible` (all 422) when no plan exists. `start_coord` and `finish_coord` complete
    the orchestrator's planner seam; the route geometry already begins and ends there.
    """
    if route.total_miles <= params.USABLE_RANGE_MI + _TOLERANCE:
        return build_receipt([])
    near = candidates(_build_profile(route), stations)
    return build_receipt(_plan(near, route.total_miles))

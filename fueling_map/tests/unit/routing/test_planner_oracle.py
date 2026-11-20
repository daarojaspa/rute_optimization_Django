"""The planner agrees with an exhaustive search on random small instances (SC-001; research D1).

The oracle shares no code with the planner. It works in whole miles and whole mills (1/1000 of
a dollar), where the best plan is also made of whole miles, so a dynamic program over every
(station, fuel level) pair is exact. It tries every subset of stops and every purchase amount
the DP allows, and applies the final-stop rule of spec Assumptions: the plan ends at the
cheapest station within range of the destination (tie: lower mile), and tops the tank up there.
A mismatch is a finding for the human, not something to patch around.
"""

import math
import random
from decimal import Decimal

from routing.corridor import Candidate
from routing.errors import TripInfeasible
from routing.planner import _plan
from routing.station import Station

MPG = 10


def _instance(rng: random.Random) -> tuple[int, int, list[tuple[int, int]]]:
    """(range, total, [(offset, price_in_mills)]) with distinct whole-mile offsets."""
    usable = rng.randint(6, 20)
    total = rng.randint(usable + 1, 4 * usable)
    count = rng.randint(1, min(8, total - 1))
    offsets = sorted(rng.sample(range(1, total), count))
    prices = [rng.choice(range(2000, 2400, 50)) for _ in offsets]  # repeats give price ties
    return usable, total, list(zip(offsets, prices, strict=True))


def _oracle(usable: int, total: int, stations: list[tuple[int, int]]) -> int | None:
    """Cheapest cost in mill-miles (mills x miles bought), or None if the trip is infeasible."""
    in_range = [s for s in stations if total - s[0] <= usable]
    if not in_range:
        return None
    final_offset = min(in_range, key=lambda s: (s[1], s[0]))[0]
    stops = [(0, 0)] + [s for s in stations if s[0] <= final_offset]  # (offset, price); origin
    last = len(stops) - 1

    inf = math.inf
    # best[i][fuel]: cheapest cost to stand at stop i holding `fuel` miles before buying there.
    best = [[inf] * (usable + 1) for _ in stops]
    best[0][usable] = 0
    for i, (offset_i, price_i) in enumerate(stops):
        if i == last:
            break
        for fuel in range(usable + 1):
            if best[i][fuel] == inf:
                continue
            for bought in range(usable - fuel + 1):  # every purchase amount, 0 = not stopping
                cost = best[i][fuel] + (bought * price_i if i > 0 else 0)
                for j in range(i + 1, len(stops)):
                    drive = stops[j][0] - offset_i
                    if drive > fuel + bought:
                        break
                    left = fuel + bought - drive
                    best[j][left] = min(best[j][left], cost)

    final_price = stops[last][1]
    totals = [
        cost + (usable - fuel) * final_price for fuel, cost in enumerate(best[last]) if cost != inf
    ]
    return int(min(totals)) if totals else None


def _planned_cost(usable: int, total: int, stations: list[tuple[int, int]]) -> int | None:
    candidates = [
        Candidate(
            Station(i, f"S{i}", "T", "TX", 0.0, 0.0, mills / 1000), float(offset), 0.0, mills / 1000
        )
        for i, (offset, mills) in enumerate(stations, start=1)
    ]
    try:
        purchases = _plan(candidates, float(total), float(usable))
    except TripInfeasible:
        return None
    exact = sum(
        Decimal(str(p.station.price)) * p.gallons * MPG * 1000 for p in purchases
    )  # mills x miles, exact
    assert exact == int(exact)
    return int(exact)


def test_planner_total_equals_exhaustive_search_on_random_small_instances() -> None:
    rng = random.Random(20261107)
    checked_feasible = 0

    for case in range(1500):
        usable, total, stations = _instance(rng)
        expected = _oracle(usable, total, stations)
        actual = _planned_cost(usable, total, stations)

        assert actual == expected, (
            f"case {case}: range={usable} total={total} stations={stations} "
            f"oracle={expected} planner={actual}"
        )
        checked_feasible += expected is not None

    assert checked_feasible > 300, "too few feasible instances to mean anything"

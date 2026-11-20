"""Trip and search-box parameters for the fuel-stop planner (constitution II, data-model.md).

Interface: the base constants below are the only literals; `MAX_DETOUR_MI`, `RESERVE_GAL` and
`USABLE_RANGE_MI` are derived from them and never typed in. `derive()` recomputes the derived
values from overridden inputs so tests can show that they follow the constants.
Units: miles, US gallons, miles per gallon. No Django import.
"""

from dataclasses import dataclass

TANK_GAL = 50  # gal, tank capacity; the tank is full at the origin (that fuel is not billed)
MPG = 10  # miles per gallon
MIN_GAL = 1  # gal that must always remain in the tank
SAFETY = 1.5  # safety factor on detour fuel, >= 1
DETOUR_LEGS = 2  # a detour is driven off the route and back
BOX_SPACING_MI = 50  # miles between search-box starts along the route (a starting resolution)
BOX_LENGTH_FACTOR = 1.1  # box length / spacing; > 1 so neighbouring boxes overlap
BOX_WIDTH_FACTOR = 0.25  # box width / box length, the full band centred on the route
MAX_BOXES = 200  # cap on boxes per route, about 10,000 miles at the default spacing

# Binary floats turn 50 * 1.1 * 0.25 / 2 into 6.875000000000002; rounding at 9 places keeps
# "a station exactly at the usable range is reachable" (constitution II, `<=`) true for
# exact inputs, and is far below any distance that matters.
_PLACES = 9


@dataclass(frozen=True)
class DerivedParams:
    """The values that follow from the box and vehicle constants."""

    max_detour_mi: float  # farthest a candidate can sit from the route: half the box width
    reserve_gal: float  # fuel held back to cover a worst-case detour there and back
    usable_range_mi: float  # longest distance between fill-ups
    box_length_mi: float  # one search box along the route: spacing x length factor
    box_width_mi: float  # the full band centred on the route: length x width factor


def derive(
    *,
    tank_gal: float = TANK_GAL,
    mpg: float = MPG,
    min_gal: float = MIN_GAL,
    safety: float = SAFETY,
    detour_legs: int = DETOUR_LEGS,
    box_spacing_mi: float = BOX_SPACING_MI,
    box_length_factor: float = BOX_LENGTH_FACTOR,
    box_width_factor: float = BOX_WIDTH_FACTOR,
) -> DerivedParams:
    """Compute the fixed reserve and usable range from the given constants (default: ours)."""
    max_detour_mi = box_spacing_mi * box_length_factor * box_width_factor / 2
    reserve_gal = max_detour_mi * detour_legs * safety / mpg
    usable_range_mi = (tank_gal - reserve_gal - min_gal) * mpg
    box_length_mi = box_spacing_mi * box_length_factor
    box_width_mi = box_length_mi * box_width_factor
    return DerivedParams(
        max_detour_mi=round(max_detour_mi, _PLACES),
        reserve_gal=round(reserve_gal, _PLACES),
        usable_range_mi=round(usable_range_mi, _PLACES),
        box_length_mi=round(box_length_mi, _PLACES),
        box_width_mi=round(box_width_mi, _PLACES),
    )


_DERIVED = derive()
MAX_DETOUR_MI = _DERIVED.max_detour_mi  # 6.875 mi
RESERVE_GAL = _DERIVED.reserve_gal  # 2.0625 gal
USABLE_RANGE_MI = _DERIVED.usable_range_mi  # 469.375 mi
BOX_LENGTH_MI = _DERIVED.box_length_mi  # 55 mi
BOX_WIDTH_MI = _DERIVED.box_width_mi  # 13.75 mi

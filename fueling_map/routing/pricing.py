"""The itemized receipt: one row per fuel stop and an exact total (spec 003 phase 4; research
D8; FR-013, FR-014).

Interface: `build_receipt(purchases) -> (rows, total)`. A `Purchase` says where fuel was bought
and how many gallons; the receipt prices it. All money is `Decimal`: gallons are rounded to 3
places, each row's cost to cents (half up) once, and the total is the sum of those displayed
costs, so the receipt always adds up. Floats exist only on the way in (the station's price) and
at serialization (api/views.py). `Purchase` lives here, not in planner.py, so the planner can
import this module without a cycle. Plain computation, no Django (Principle I).
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from routing.station import Station

_CENT = Decimal("0.01")
_MILLI_GALLON = Decimal("0.001")


@dataclass(frozen=True)
class Purchase:
    """Fuel bought at one station. The free fill at the origin is never a purchase."""

    station: Station
    mile: float  # route mile of the station (its candidate offset); strictly increasing
    gallons: Decimal


@dataclass(frozen=True)
class ReceiptRow:
    """One stop as the client sees it (contracts/route-api-planner.md)."""

    name: str
    city: str
    state: str
    lat: float
    lon: float
    mile: float
    price_per_gallon: Decimal  # USD per gallon, exact as stored
    gallons: Decimal  # quantized to 0.001
    cost: Decimal  # USD, quantized to cents


def build_receipt(purchases: list[Purchase]) -> tuple[list[ReceiptRow], Decimal]:
    """Price each purchase and sum the displayed costs; no purchases gives ([], 0.00)."""
    rows: list[ReceiptRow] = []
    for purchase in purchases:
        # str() of a float is its shortest round-trip form, so 3.459 becomes Decimal("3.459"),
        # not the long binary expansion Decimal(3.459) would give.
        price = Decimal(str(purchase.station.price))
        gallons = purchase.gallons.quantize(_MILLI_GALLON, rounding=ROUND_HALF_UP)
        rows.append(
            ReceiptRow(
                name=purchase.station.name,
                city=purchase.station.city,
                state=purchase.station.state,
                lat=purchase.station.lat,
                lon=purchase.station.lon,
                mile=purchase.mile,
                price_per_gallon=price,
                gallons=gallons,
                cost=(price * gallons).quantize(_CENT, rounding=ROUND_HALF_UP),
            )
        )
    return rows, sum((row.cost for row in rows), Decimal("0.00"))

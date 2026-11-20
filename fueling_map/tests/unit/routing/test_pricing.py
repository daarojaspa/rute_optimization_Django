"""Behavior spec for the itemized receipt (spec 003 User Story 4; research D8; FR-013, FR-014).

Money is Decimal: each row's cost is rounded to cents once, and the total is the exact sum of
the rows as shown, so the receipt always adds up (SC-005). No Django, no database.
"""

from decimal import Decimal

from routing.pricing import Purchase, ReceiptRow, build_receipt
from routing.station import Station


def _purchase(
    opis_id: int = 1, price: float = 3.5, gallons: str = "10", mile: float = 100.0
) -> Purchase:
    station = Station(opis_id, f"STOP {opis_id}", "Amarillo", "TX", 35.22, -101.83, price)
    return Purchase(station=station, mile=mile, gallons=Decimal(gallons))


def test_row_has_name_city_state_coordinates_mile_price_gallons_and_cost() -> None:
    rows, _ = build_receipt([_purchase(opis_id=9, price=3.15, gallons="38.5", mile=412.37)])

    assert rows == [
        ReceiptRow(
            name="STOP 9",
            city="Amarillo",
            state="TX",
            lat=35.22,
            lon=-101.83,
            mile=412.37,
            price_per_gallon=Decimal("3.15"),
            gallons=Decimal("38.500"),
            cost=Decimal("121.28"),  # 3.15 * 38.5 = 121.275, half up
        )
    ]


def test_cost_is_quantized_to_cents_half_up() -> None:
    rows, _ = build_receipt([_purchase(price=3.5, gallons="0.015")])  # 0.0525 -> 0.05
    assert rows[0].cost == Decimal("0.05")

    rows, _ = build_receipt([_purchase(price=3.5, gallons="0.03")])  # 0.105 -> 0.11 (half up)
    assert rows[0].cost == Decimal("0.11")


def test_gallons_are_quantized_to_three_places() -> None:
    rows, _ = build_receipt([_purchase(gallons="12.34567")])

    assert rows[0].gallons == Decimal("12.346")


def test_total_equals_exact_sum_of_displayed_row_costs() -> None:
    purchases = [
        _purchase(1, 3.333, "7.77"),
        _purchase(2, 2.999, "13.13"),
        _purchase(3, 4.1, "1.1"),
    ]

    rows, total = build_receipt(purchases)

    assert total == sum((row.cost for row in rows), Decimal("0"))


def test_many_fractional_cent_rows_do_not_drift() -> None:
    # 1000 rows of 0.1 gal at 3.456 USD: each is 0.3456 -> 0.35; float summing would drift.
    purchases = [_purchase(i, 3.456, "0.1") for i in range(1000)]

    rows, total = build_receipt(purchases)

    assert all(row.cost == Decimal("0.35") for row in rows)
    assert total == Decimal("350.00")


def test_empty_purchase_list_gives_no_rows_and_zero_total() -> None:
    rows, total = build_receipt([])

    assert rows == []
    assert total == Decimal("0.00")


def test_money_is_decimal_not_float_until_serialization() -> None:
    rows, total = build_receipt([_purchase(price=3.459, gallons="10")])

    assert isinstance(rows[0].price_per_gallon, Decimal)
    assert isinstance(rows[0].gallons, Decimal)
    assert isinstance(rows[0].cost, Decimal)
    assert isinstance(total, Decimal)
    assert rows[0].price_per_gallon == Decimal("3.459")  # no binary float noise

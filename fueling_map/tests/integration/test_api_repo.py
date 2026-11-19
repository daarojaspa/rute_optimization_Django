"""api/repo.py::load_cities is the one ORM read the request path performs (Principle I)."""

import pytest

from api.repo import load_cities, load_stations
from routing.station import Station as RoutingStation
from stations.models import City, Station

pytestmark = pytest.mark.django_db(databases=["default", "cities"])


def test_load_cities_returns_rows_from_cities_database() -> None:
    City.objects.using("cities").create(
        city="Dallas", city_key="DALLAS", state="TX", latitude=32.78, longitude=-96.80
    )

    rows = list(load_cities())

    assert rows == [("DALLAS", "TX", 32.78, -96.80)]


def test_load_cities_returns_empty_list_when_table_is_empty() -> None:
    assert list(load_cities()) == []


def test_load_stations_returns_all_rows_as_station_values() -> None:
    Station.objects.create(
        opis_id=2, name="B STOP", address="2 Rd", city="Reno", state="NV",
        latitude=39.5, longitude=-119.8, retail_price=3.4,
    )  # fmt: skip
    Station.objects.create(
        opis_id=1, name="A STOP", address="1 Rd", city="Dallas", state="TX",
        latitude=32.78, longitude=-96.8, retail_price=3.1,
    )  # fmt: skip

    rows = list(load_stations())

    assert rows == [
        RoutingStation(1, "A STOP", "Dallas", "TX", 32.78, -96.8, 3.1),
        RoutingStation(2, "B STOP", "Reno", "NV", 39.5, -119.8, 3.4),
    ]


def test_load_stations_with_empty_table_yields_nothing() -> None:
    assert list(load_stations()) == []

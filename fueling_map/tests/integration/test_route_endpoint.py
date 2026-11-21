"""Integration test for `GET /api/route/` (quickstart scenarios 1-2; contracts/route-api.md).

Real Django test client, real `City` rows, OSRM stubbed with respx. `routing.city_index`'s
module-level cache is reset around every test so one test's seeded cities never leak into the
next.
"""

import socket
from collections.abc import Iterator
from decimal import Decimal

import httpx
import pytest
import respx
from django.core.cache import cache as django_cache
from django.db.utils import OperationalError
from django.test import Client
from pytest_mock import MockerFixture

from routing import params
from routing.city_index import reset_city_index
from routing.planner import reset_stations
from stations.models import City, Station

pytestmark = pytest.mark.django_db(databases=["default", "cities"])

OSRM_URL = "https://router.project-osrm.org"


@pytest.fixture(autouse=True)
def _reset_index() -> Iterator[None]:
    reset_city_index()
    reset_stations()
    django_cache.clear()
    yield
    reset_city_index()
    reset_stations()
    django_cache.clear()


@pytest.fixture(autouse=True)
def _pin_osrm_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OSRM_BASE_URL", OSRM_URL)


@pytest.fixture(autouse=True)
def _block_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    # FR-019: respx already intercepts httpx for every OSRM-touching test below; this exists
    # to fail loudly, not pass silently, if a test is ever missing its @respx.mock decorator.
    def blocked(*args: object, **kwargs: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)


def _seed_cities() -> None:
    City.objects.using("cities").create(
        city="Dallas", city_key="DALLAS", state="TX", latitude=32.78, longitude=-96.80
    )
    City.objects.using("cities").create(
        city="Denver", city_key="DENVER", state="CO", latitude=39.74, longitude=-104.99
    )


def _mock_osrm(distance_m: float = 160_934.4) -> respx.Route:
    return respx.get(url__startswith=f"{OSRM_URL}/route/v1/driving/").mock(
        return_value=httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {
                        "distance": distance_m,
                        "geometry": {"type": "LineString", "coordinates": [[-120.2, 38.5]]},
                    }
                ],
            },
        )
    )


@respx.mock
def test_valid_request_returns_200_with_miles_geometry_and_one_osrm_call(client: Client) -> None:
    _seed_cities()
    route = _mock_osrm(distance_m=160_934.4)  # 100 miles

    response = client.get("/api/route/", {"start": "Dallas, TX", "finish": "Denver, CO"})

    assert response.status_code == 200
    body = response.json()
    assert body["total_miles"] == pytest.approx(100.0)
    assert body["geometry"][0] == [38.5, -120.2]
    assert route.calls.call_count == 1


@respx.mock
def test_response_echoes_start_and_finish_city_state_lat_lon(client: Client) -> None:
    _seed_cities()
    _mock_osrm()

    response = client.get("/api/route/", {"start": "dallas, tx", "finish": "DENVER, co"})

    body = response.json()
    assert body["start"] == {"city": "DALLAS", "state": "TX", "lat": 32.78, "lon": -96.80}
    assert body["finish"] == {"city": "DENVER", "state": "CO", "lat": 39.74, "lon": -104.99}


# --- US2: error responses ----------------------------------------------------------------------


def test_missing_start_returns_400_naming_parameter(client: Client) -> None:
    _seed_cities()

    response = client.get("/api/route/", {"finish": "Denver, CO"})

    assert response.status_code == 400
    body = response.json()
    assert body["error"] == "invalid_parameter"
    assert body["detail"] == "start"


def test_value_with_no_comma_returns_400(client: Client) -> None:
    _seed_cities()

    response = client.get("/api/route/", {"start": "Dallas TX", "finish": "Denver, CO"})

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_parameter"


def test_unknown_city_returns_404_echoing_parsed_city_and_state(client: Client) -> None:
    _seed_cities()

    response = client.get("/api/route/", {"start": "Nowhere, ZZ", "finish": "Denver, CO"})

    assert response.status_code == 404
    body = response.json()
    assert body["error"] == "city_not_found"
    assert body["city_key"] == "NOWHERE"
    assert body["state"] == "ZZ"


def test_identical_endpoints_returns_400_start_and_finish_must_differ(client: Client) -> None:
    _seed_cities()

    response = client.get("/api/route/", {"start": "Dallas, TX", "finish": "dallas, tx"})

    assert response.status_code == 400
    body = response.json()
    assert body["error"] == "same_endpoints"
    assert body["detail"] == "start and finish must differ"


@respx.mock
def test_osrm_no_route_returns_502_with_osrm_code(client: Client) -> None:
    _seed_cities()
    respx.get(url__startswith=f"{OSRM_URL}/route/v1/driving/").mock(
        return_value=httpx.Response(200, json={"code": "NoRoute", "routes": []})
    )

    response = client.get("/api/route/", {"start": "Dallas, TX", "finish": "Denver, CO"})

    assert response.status_code == 502
    body = response.json()
    assert body["error"] == "osrm_rejected"
    assert body["osrm_code"] == "NoRoute"


@respx.mock
def test_osrm_timeout_returns_504(client: Client) -> None:
    _seed_cities()
    respx.get(url__startswith=f"{OSRM_URL}/route/v1/driving/").mock(
        side_effect=httpx.ReadTimeout("too slow")
    )

    response = client.get("/api/route/", {"start": "Dallas, TX", "finish": "Denver, CO"})

    assert response.status_code == 504
    assert response.json()["error"] == "osrm_unavailable"


# --- US3: cache ----------------------------------------------------------------------------


@respx.mock
def test_repeated_request_hits_cache_and_makes_no_osrm_call(client: Client) -> None:
    _seed_cities()
    route = _mock_osrm()
    params = {"start": "Dallas, TX", "finish": "Denver, CO"}

    first = client.get("/api/route/", params)
    second = client.get("/api/route/", params)

    assert first.status_code == second.status_code == 200
    assert route.calls.call_count == 1


@respx.mock
def test_reverse_pair_makes_a_new_osrm_call(client: Client) -> None:
    _seed_cities()
    route = _mock_osrm()

    client.get("/api/route/", {"start": "Dallas, TX", "finish": "Denver, CO"})
    client.get("/api/route/", {"start": "Denver, CO", "finish": "Dallas, TX"})

    assert route.calls.call_count == 2


# --- US4: short trips / planner seam ---------------------------------------------------------


@respx.mock
def test_route_at_usable_range_returns_empty_stops_and_zero_cost_with_no_planner_call(
    client: Client,
) -> None:
    _seed_cities()
    _mock_osrm(distance_m=params.USABLE_RANGE_MI * 1609.344)

    response = client.get("/api/route/", {"start": "Dallas, TX", "finish": "Denver, CO"})

    assert response.status_code == 200
    body = response.json()
    assert body["stops"] == []
    assert body["total_cost"] == 0.0


# --- US5: fail loudly when data has not been built -----------------------------------------


def test_missing_cities_database_returns_503_naming_build_data(
    client: Client, mocker: MockerFixture
) -> None:
    # Simulates what sqlite actually raises for an absent database file, at the one place
    # (api/repo.py) that translates it: no cities are seeded, and the ORM call itself fails.
    mocker.patch(
        "stations.models.City.objects.using",
        side_effect=OperationalError("unable to open database file"),
    )

    response = client.get("/api/route/", {"start": "Dallas, TX", "finish": "Denver, CO"})

    assert response.status_code == 503
    body = response.json()
    assert body["error"] == "cities_data_missing"
    assert "build_data" in body["detail"]


def test_empty_cities_table_returns_503(client: Client) -> None:
    # No _seed_cities() call: the real cities database exists and migrates, but has no rows.
    response = client.get("/api/route/", {"start": "Dallas, TX", "finish": "Denver, CO"})

    assert response.status_code == 503
    assert response.json()["error"] == "cities_data_missing"


# --- spec 003: the fuel-stop plan -----------------------------------------------------------

DALLAS = (32.78, -96.80)
DENVER = (39.74, -104.99)


def _along(fraction: float, north: float = 0.0) -> tuple[float, float]:
    """(lat, lon) a fraction of the way from Dallas to Denver, `north` degrees off the line."""
    lat = DALLAS[0] + fraction * (DENVER[0] - DALLAS[0]) + north
    return lat, DALLAS[1] + fraction * (DENVER[1] - DALLAS[1])


def _add_station(opis_id: int, price: float, at: tuple[float, float]) -> None:
    Station.objects.create(
        opis_id=opis_id, name=f"STOP {opis_id}", address="1 Rd", city="Town", state="TX",
        latitude=at[0], longitude=at[1], retail_price=price,
    )  # fmt: skip


def _mock_line_route(miles: float) -> respx.Route:
    """OSRM answers with the straight Dallas-Denver line, stretched to `miles` of road."""
    lines = [[lon, lat] for lat, lon in (DALLAS, _along(0.5), DENVER)]
    return respx.get(url__startswith=f"{OSRM_URL}/route/v1/driving/").mock(
        return_value=httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {
                        "distance": miles * 1609.344,
                        "geometry": {"type": "LineString", "coordinates": lines},
                    }
                ],
            },
        )
    )


def _seed_long_trip_stations() -> None:
    _add_station(1, 3.10, _along(0.35))  # about mile 280
    _add_station(2, 2.80, _along(0.65))  # about mile 520, cheapest near the end: final stop
    _add_station(3, 3.30, _along(0.90))  # about mile 720


def _get(client: Client) -> httpx.Response:
    return client.get("/api/route/", {"start": "Dallas, TX", "finish": "Denver, CO"})  # type: ignore[return-value]


@respx.mock
def test_long_trip_returns_stops_stop_count_and_total_cost(client: Client) -> None:
    _seed_cities()
    _seed_long_trip_stations()
    _mock_line_route(800.0)

    response = _get(client)

    assert response.status_code == 200
    body = response.json()
    assert [stop["name"] for stop in body["stops"]] == ["STOP 1", "STOP 2"]
    assert body["stop_count"] == len(body["stops"]) == 2
    assert [stop["mile"] for stop in body["stops"]] == sorted(s["mile"] for s in body["stops"])
    assert set(body["stops"][0]) == {
        "name", "city", "state", "lat", "lon", "mile", "price_per_gallon", "gallons", "cost",
    }  # fmt: skip
    assert body["total_cost"] > 0


@respx.mock
def test_total_cost_equals_sum_of_stop_costs(client: Client) -> None:
    _seed_cities()
    _seed_long_trip_stations()
    _mock_line_route(800.0)

    body = _get(client).json()

    assert Decimal(str(body["total_cost"])) == sum(Decimal(str(s["cost"])) for s in body["stops"])


@respx.mock
def test_short_trip_returns_zero_stops_and_zero_total(client: Client) -> None:
    _seed_cities()
    _mock_line_route(300.0)  # no stations needed, and none exist

    body = _get(client).json()

    assert (body["stops"], body["stop_count"], body["total_cost"]) == ([], 0, 0.0)


@respx.mock
def test_route_over_10000_miles_returns_422_route_too_long(client: Client) -> None:
    _seed_cities()
    _seed_long_trip_stations()
    _mock_line_route(10500.0)

    response = _get(client)

    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "route_too_long"
    assert (body["total_miles"], body["max_miles"]) == (10500.0, 10000)
    assert "split" in body["detail"]


@respx.mock
def test_no_station_near_route_returns_422_with_nearest_distance(client: Client) -> None:
    _seed_cities()
    _add_station(1, 3.0, (25.77, -80.19))  # Miami, nowhere near the Dallas-Denver line
    _mock_line_route(800.0)

    response = _get(client)

    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "no_stations_near_route"
    assert body["nearest_station_miles"] > 500


@respx.mock
def test_gap_beyond_range_returns_422_trip_infeasible(client: Client) -> None:
    _seed_cities()
    _add_station(1, 3.0, _along(0.10))  # about mile 80; the destination is 720 miles on
    _mock_line_route(800.0)

    response = _get(client)

    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "trip_infeasible"
    assert body["gap_after_mile"] == pytest.approx(80.0, abs=2.0)


@respx.mock
def test_planner_never_calls_osrm_more_than_once(client: Client) -> None:
    _seed_cities()
    _seed_long_trip_stations()
    route = _mock_line_route(800.0)

    _get(client)
    _get(client)

    assert route.calls.call_count == 1  # the second request is served from the route cache


@respx.mock
def test_long_trip_with_no_station_table_returns_503_naming_build_data(client: Client) -> None:
    _seed_cities()
    _mock_line_route(800.0)

    response = _get(client)

    assert response.status_code == 503
    assert response.json()["error"] == "stations_data_missing"
    assert "build_data" in response.json()["detail"]


@respx.mock
def test_480_mile_trip_is_planned_not_short_circuited(client: Client) -> None:
    _seed_cities()
    _add_station(1, 3.0, _along(0.90))  # about mile 432, within range of the destination
    _mock_line_route(480.0)

    body = _get(client).json()

    assert body["stop_count"] == 1  # feature 002 would have returned no stops up to 500 miles


@respx.mock
def test_480_mile_trip_with_no_station_near_route_returns_422_no_stations_near_route(
    client: Client,
) -> None:
    _seed_cities()
    _add_station(1, 3.0, (25.77, -80.19))
    _mock_line_route(480.0)

    response = _get(client)

    assert response.status_code == 422
    assert response.json()["error"] == "no_stations_near_route"

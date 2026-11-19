"""Behavior spec for the once-per-process station list (tasks T007; mirrors the city index).
No Django, no database: the loader is a plain callable.
"""

import threading
from collections.abc import Callable, Generator

import pytest

from routing.errors import StationsDataMissing
from routing.planner import get_stations, reset_stations
from routing.station import Station


@pytest.fixture(autouse=True)
def _reset() -> Generator[None]:
    """Every test starts from an unbuilt list; the module-level cache is otherwise global."""
    reset_stations()
    yield
    reset_stations()


def _station(opis_id: int) -> Station:
    return Station(opis_id, f"STOP {opis_id}", "Dallas", "TX", 32.78, -96.8, 3.1)


def _loader(*rows: Station) -> Callable[[], list[Station]]:
    def load() -> list[Station]:
        return list(rows)

    return load


def test_get_stations_returns_the_loaded_rows() -> None:
    assert get_stations(_loader(_station(1), _station(2))) == (_station(1), _station(2))


def test_get_stations_builds_once_per_process() -> None:
    calls = 0

    def load() -> list[Station]:
        nonlocal calls
        calls += 1
        return [_station(1)]

    first = get_stations(load)
    second = get_stations(load)

    assert calls == 1
    assert first is second


def test_concurrent_first_requests_build_the_list_exactly_once() -> None:
    calls = 0
    call_lock = threading.Lock()
    barrier = threading.Barrier(8)

    def load() -> list[Station]:
        nonlocal calls
        with call_lock:
            calls += 1
        return [_station(1)]

    def worker() -> None:
        barrier.wait()
        get_stations(load)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls == 1


def test_empty_station_table_raises_stations_data_missing() -> None:
    with pytest.raises(StationsDataMissing, match="build_data"):
        get_stations(_loader())


def test_empty_result_is_not_cached() -> None:
    with pytest.raises(StationsDataMissing):
        get_stations(_loader())

    assert get_stations(_loader(_station(1))) == (_station(1),)

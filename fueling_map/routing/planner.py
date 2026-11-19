"""The fuel-stop planner (spec 003; plan.md; data-model.md).

Interface: `get_stations(loader)` returns the process-wide station list, built on the first
call only. The planning entry point `plan_fuel_stops` is added in a later change. `loader` is a
plain callable supplied by `api/repo.py`, so this module never imports Django or the ORM
(Principle I). `reset_stations()` exists only for tests.
"""

import threading
from collections.abc import Callable, Iterable

from routing.errors import StationsDataMissing
from routing.station import Station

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

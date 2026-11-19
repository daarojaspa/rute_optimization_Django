"""The one ORM read the request path performs (constitution Principle I).

`routing/` never touches the database; it is handed rows by a loader callable built here, at
the boundary.
"""

from collections.abc import Iterator

from django.db.utils import OperationalError

from routing.station import Station as RoutingStation
from stations.models import City, Station


def load_cities() -> Iterator[tuple[str, str, float, float]]:
    """Yield every (city_key, state, latitude, longitude) row for routing.city_index.

    A missing cities database raises `OperationalError` from sqlite; that is caught here and
    turned into an empty result, which `get_city_index` already treats the same as an empty
    table — one `CitiesDataMissing` outcome for both causes (FR-005).
    """
    try:
        rows = list(
            City.objects.using("cities").values_list("city_key", "state", "latitude", "longitude")
        )
    except OperationalError:
        return iter(())
    return iter(rows)


def load_stations() -> Iterator[RoutingStation]:
    """Yield every station as a routing `Station` value, ordered by opis_id.

    The fixed order makes the once-per-process list (and so every plan) deterministic. A
    missing database becomes an empty result, which `get_stations` reports as
    `StationsDataMissing`, the same way `load_cities` does for cities.
    """
    try:
        rows = list(
            Station.objects.order_by("opis_id").values_list(
                "opis_id", "name", "city", "state", "latitude", "longitude", "retail_price"
            )
        )
    except OperationalError:
        return iter(())
    return iter(RoutingStation(*row) for row in rows)

"""The fuel station as the routing core sees it (data-model.md Candidate.station).

Interface: a frozen value with plain fields, built at the boundary (`api/repo.py`) from the
database row, so `routing/` never imports the ORM model. This is a leaf module: both
`corridor.py` and `planner.py` import it and it imports nothing from `routing/`, which keeps the
two from importing each other. Units: decimal degrees; `price` is USD per gallon.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Station:
    """One truck stop with its price and (city-level, approximate) location."""

    opis_id: int  # stable unique id; the last tie-break between equal stations
    name: str
    city: str
    state: str  # two-letter code
    lat: float
    lon: float
    price: float  # USD per gallon, kept exact; rounded only when serialized

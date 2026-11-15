# Quickstart: validating the fuel-stop planner

Prerequisites: `cd fueling_map && uv sync`; station and city databases built (`uv run manage.py build_data`, see feature 001).

## 1. Automated checks (no network)

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy .
uv run pytest tests/unit/routing tests/integration/test_route_endpoint.py
```

Expected: green. Includes the brute-force oracle test (SC-001), the final-distance test (SC-002) and the 422 cases (SC-007).

## 2. Manual end-to-end (needs OSRM reachable)

```bash
uv run manage.py runserver &
curl 'http://127.0.0.1:8000/api/route/?start=Los%20Angeles,%20CA&finish=New%20York,%20NY'
```

Expected: HTTP 200, `stops` in increasing `mile`, `stop_count` equal to `len(stops)`, `total_cost` equal to the sum of the stop `cost` values, the last station's purchase fills the tank (constitution terminal-leg rule).

```bash
curl 'http://127.0.0.1:8000/api/route/?start=Seattle,%20WA&finish=Miami,%20FL'   # long trip, same checks
curl 'http://127.0.0.1:8000/api/route/?start=Denver,%20CO&finish=Boulder,%20CO'  # short trip: stop_count 0, total_cost 0.0
```

Details of each field: [contracts/route-api-planner.md](contracts/route-api-planner.md); types: [data-model.md](data-model.md).

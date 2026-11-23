---

description: "Task list for the fuel-stop planner"
---

# Tasks: Fuel-Stop Planner

**Input**: Design documents from `specs/003-fuel-stop-planner/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/route-api-planner.md, quickstart.md

**Tests**: Included. The constitution (Principle V) requires behavior-named tests that act as the specification. Write each story's tests first and confirm they fail. No test makes a real network call (`respx`, `pytest-mock`).

**Organization**: Grouped by user story. Paths are relative to `fueling_map/`. Each `PR` marker is a review boundary; every commit is one logical change of at most 300 changed lines (constitution v3.0.0), with a `type(scope): summary` message. Phases run in dependency order, not priority order: US3 and US2 feed US1, and the receipt (US4) is needed before the planner can be wired in.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no unfinished dependencies)
- **[Story]**: US1 to US4, from spec.md

## Phase 1: Setup (PR 1: shared parameters and errors)

- [X] T001 Create `routing/params.py` with the trip constants from data-model.md (`TANK_GAL=50, MPG=10, MIN_GAL=1, SAFETY=1.5, DETOUR_LEGS=2, BOX_SPACING_MI=50, BOX_LENGTH_FACTOR=1.1, BOX_WIDTH_FACTOR=0.25, MAX_BOXES=200`) and the derived values `MAX_DETOUR_MI`, `RESERVE_GAL`, `USABLE_RANGE_MI` computed from them, never as literals; each with a unit/range comment
- [X] T002 [P] Add `RouteTooLong` (`route_too_long`; `total_miles`, `max_miles`), `NoStationsNearRoute` (`no_stations_near_route`; `nearest_station_miles`) and `TripInfeasible` (`trip_infeasible`; `gap_after_mile`), all `status = 422`, plus `StationsDataMissing` (`stations_data_missing`, `status = 503`, mirroring `CitiesDataMissing`), to `routing/errors.py`
- [X] T003 [P] Write `tests/unit/routing/test_params.py`: `test_max_detour_is_half_the_box_width`, `test_usable_range_is_469_375_with_default_parameters`, `test_changing_box_width_factor_changes_reserve_and_range`
- [X] T004 [P] Write `tests/unit/routing/test_errors.py`: `test_route_too_long_is_a_422_route_error`, `test_no_stations_near_route_carries_nearest_distance`, `test_trip_infeasible_carries_the_gap_mile`, `test_stations_data_missing_is_a_503_route_error`

---

## Phase 2: Foundational (PR 2: station value and repo read)

**Purpose**: The station type and the one database read that every story depends on.

- [X] T005 Define the frozen dataclass `Station` (`opis_id, name, city, state, lat, lon, price`) in the new leaf module `routing/station.py` with its interface comment; no Django import and no import from `corridor.py` or `planner.py` (both import it, so this avoids a circular import)
- [X] T006 Add `load_stations()` to `api/repo.py` returning `Station` rows from the `default` database, ordered by `opis_id`
- [X] T007 Add a once-per-process memoized `get_stations(loader)` (same check-lock-check pattern as `routing/city_index.py`, plus a `reset_stations()` for tests) in `routing/planner.py`; an empty table raises `StationsDataMissing` (added in T002)
- [X] T008 [P] Write `tests/integration/test_api_repo.py` additions: `test_load_stations_returns_all_rows_as_station_values`, `test_load_stations_with_empty_table_yields_nothing`
- [X] T009 [P] Write `tests/unit/routing/test_stations_cache.py`: `test_get_stations_builds_once_per_process`, `test_empty_station_table_raises_stations_data_missing`
- [X] T010 [P] Write `tests/unit/routing/test_purity.py`: `test_routing_package_imports_no_django` (parse every `routing/*.py` with `ast` and fail on any `django` import; FR-015, Principle I)

**Checkpoint**: stations load once, cached, without `routing/` importing Django.

---

## Phase 3: User Story 3 - Accurate distance along the route (Priority: P1) (PR 3: profile)

**Goal**: Cumulative road miles for every route point, scaled to OSRM's official distance.

**Independent Test**: A known polyline and official distance gives `cumulative[0] == 0`, a non-decreasing array, and `cumulative[-1] == official` (SC-002).

### Tests for User Story 3 (write first)

- [X] T011 [P] [US3] `tests/unit/routing/test_corridor.py`: `test_first_point_is_at_mile_zero`, `test_cumulative_miles_never_decrease`, `test_last_point_equals_official_total_miles`, `test_scaling_ratio_applied_to_every_point`, `test_east_west_leg_at_40_north_uses_great_circle_distance`, `test_two_point_route_gives_two_entries`, `test_zero_length_geometry_leaves_distances_zero_without_dividing_by_zero`

### Implementation for User Story 3

- [X] T012 [US3] In `routing/corridor.py`, add the private `_haversine_miles(a, b)` (R = 3958.8) and `_build_profile(route)` returning the `RouteProfile` of data-model.md (points, cumulative, total_miles), scaling by `official / summed`; interface comments first

**Checkpoint**: US3 tests pass.

---

## Phase 4: User Story 2 - Candidate stations near the route (Priority: P1) (PR 4: boxes, PR 5: offsets and dedupe)

**Goal**: From all stations to the ordered, deduplicated `(station, offset, detour, price)` candidates inside the boxes.

**Independent Test**: A synthetic route with near and far stations returns only near ones, in offset order, with correct offset and detour.

### Tests for User Story 2 (write first)

- [X] T013 [P] [US2] `tests/unit/routing/test_corridor.py`: box tests: `test_box_count_is_total_miles_over_50_rounded_up`, `test_box_count_is_clamped_to_at_least_one`, `test_route_needing_more_than_200_boxes_raises_RouteTooLong`, `test_boxes_overlap_so_no_route_mile_is_uncovered`, `test_box_length_is_1_point_1_times_spacing_and_width_a_quarter_of_length`
- [X] T014 [P] [US2] `tests/unit/routing/test_corridor.py`: filter tests: `test_station_within_half_box_width_of_route_is_kept`, `test_station_beyond_half_box_width_is_dropped`, `test_station_exactly_on_the_half_width_edge_is_kept`, `test_station_beyond_route_end_is_dropped`, `test_no_station_in_any_box_raises_NoStationsNearRoute_with_nearest_distance`
- [X] T015 [P] [US2] `tests/unit/routing/test_corridor.py`: offset and dedupe tests: `test_offset_is_miles_along_route_to_the_projected_point`, `test_detour_is_perpendicular_distance_to_the_route`, `test_candidates_are_sorted_by_offset_then_detour_then_opis_id`, `test_same_offset_detour_and_price_keeps_one_station`, `test_prices_within_0_001_count_as_equal`, `test_prices_offsets_and_detours_are_not_rounded_during_computation`, `test_station_in_two_overlapping_boxes_appears_once`

### Implementation for User Story 2

- [X] T016 [US2] In `routing/corridor.py`, add `_boxes(profile)`: count clamped 1..200 (raise `RouteTooLong` with the split-trip / spacing advice when `ceil(total/50) > 200`), each box a mile window of length `BOX_SPACING_MI * BOX_LENGTH_FACTOR` and half-width `MAX_DETOUR_MI`, with a lat/lon bound used as a coarse filter (research D4)
- [X] T017 [US2] In `routing/corridor.py`, add `_project(station, profile, window)` (local equirectangular projection onto route segments, returning offset and detour) and `candidates(profile, stations)` that keeps stations inside at least one box, keeps values exact, sorts, dedupes with `math.isclose(abs_tol=0.001)`, and raises `NoStationsNearRoute` carrying the nearest sideways distance when the result is empty

**Checkpoint**: US2 tests pass; candidates match hand-computed values.

---

## Phase 5: User Story 4 - Itemized cost receipt (Priority: P2) (PR 6: pricing)

**Goal**: Exact-decimal receipt rows and total from the purchase list.

**Independent Test**: A fixed purchase list gives the documented rows, count and total with no drift (SC-005).

### Tests for User Story 4 (write first)

- [X] T018 [P] [US4] `tests/unit/routing/test_pricing.py`: `test_row_has_name_city_state_coordinates_mile_price_gallons_and_cost`, `test_cost_is_quantized_to_cents_half_up`, `test_total_equals_exact_sum_of_displayed_row_costs`, `test_many_fractional_cent_rows_do_not_drift`, `test_empty_purchase_list_gives_no_rows_and_zero_total`, `test_money_is_decimal_not_float_until_serialization`

### Implementation for User Story 4

- [X] T019 [US4] Create `routing/pricing.py` with the frozen `ReceiptRow` and `build_receipt(purchases) -> tuple[list[ReceiptRow], Decimal]` per data-model.md (Decimal price and gallons, row cost quantized to cents, total summed from rows); interface comment first

**Checkpoint**: US4 tests pass.

---

## Phase 6: User Story 1 - Cost-optimal fuel plan (Priority: P1) MVP (PR 7: planner, PR 8: wiring)

**Goal**: The full trip plan through `plan_fuel_stops`, plugged into the API.

**Independent Test**: A fixed route and station set yields the hand-verified stops, gallons and total (quickstart sections 1 and 2); equals brute force on random small cases (SC-001).

### Tests for User Story 1 (write first)

- [X] T020 [P] [US1] `tests/unit/routing/test_planner.py`: policy tests: `test_buys_only_enough_to_reach_the_nearest_cheaper_station`, `test_nearest_cheaper_wins_over_a_cheaper_one_further_along`, `test_fills_to_capacity_and_goes_to_cheapest_when_none_is_cheaper`, `test_station_at_exactly_usable_range_is_reachable`, `test_equal_prices_break_by_lower_mile_then_lower_detour_then_lower_opis_id`, `test_stops_are_strictly_increasing_in_mile`, `test_origin_fuel_is_free`, `test_final_station_refuels_the_tank_and_is_charged`, `test_final_stop_is_the_cheapest_candidate_within_range_of_the_destination`, `test_plan_continues_past_a_cheaper_station_that_is_not_the_final_stop`, `test_detour_miles_are_not_consumed_or_purchased`, `test_identical_input_gives_identical_output`
- [X] T021 [P] [US1] `tests/unit/routing/test_planner.py`: failure tests: `test_gap_longer_than_usable_range_raises_TripInfeasible_with_gap_mile`, `test_no_candidate_within_range_of_origin_raises_TripInfeasible`, `test_empty_candidates_raise_NoStationsNearRoute`
- [X] T022 [P] [US1] `tests/unit/routing/test_planner_oracle.py`: `test_planner_total_equals_exhaustive_search_on_random_small_instances` (seeded random instances, brute-force oracle enumerating feasible stop subsets with optimal buy amounts; the oracle applies the final-stop rule of spec Assumptions: the final stop is the lowest-priced station within usable range of the destination, filled to capacity and charged there; a mismatch is reported to the human, not patched around)
- [X] T023 [P] [US1] `tests/integration/test_route_endpoint.py`: `test_long_trip_returns_stops_stop_count_and_total_cost`, `test_total_cost_equals_sum_of_stop_costs`, `test_short_trip_returns_zero_stops_and_zero_total`, `test_route_over_10000_miles_returns_422_route_too_long`, `test_no_station_near_route_returns_422_with_nearest_distance`, `test_gap_beyond_range_returns_422_trip_infeasible`, `test_planner_never_calls_osrm_more_than_once`
- [X] T024 [P] [US1] `tests/unit/routing/test_pipeline.py`: `test_trip_longer_than_usable_range_but_under_500_miles_is_planned`, `test_trip_exactly_at_usable_range_needs_no_stop_and_costs_zero` (FR-016)
- [X] T034 [P] [US1] `tests/unit/routing/test_planner.py`: strategy tests (FR-012): `test_default_strategy_is_nearest_cheaper_else_fill_and_go_to_cheapest`, `test_a_different_strategy_changes_the_stops_without_changing_the_planner_flow`, `test_strategy_chooses_next_stop_and_gallons_to_buy`
- [X] T036 [P] [US1] `tests/integration/test_route_endpoint.py` and `tests/unit/test_pipeline.py`: 480-mile regression (spec 002 used a 500-mile threshold): `test_480_mile_trip_is_planned_not_short_circuited`, `test_480_mile_trip_with_no_station_near_route_returns_422_no_stations_near_route`
- [X] T025 [P] [US1] `tests/unit/routing/test_planner_performance.py`: `test_cross_country_plan_with_5000_stations_finishes_in_under_2_5_seconds` (synthetic 3000-mile route of several hundred points, no network; the one test that reads a real clock, so mark it `@pytest.mark.slow`; documented exception to Principle V's clock isolation, see plan.md Constitution Check; SC-004; use the real post-dedupe station count if it exceeds 5000)

### Implementation for User Story 1

- [X] T035 [US1] In `routing/planner.py`, add the small strategy interface (a `Protocol` with `next_stop` and `miles_to_buy`, the two decisions `v2.py` hard-codes) and the default nearest-cheaper implementation; the planner takes a `strategy` argument defaulting to it, so the public `plan_fuel_stops` call does not change; T026 uses it
- [X] T026 [US1] In `routing/planner.py`, add the private greedy planner (from `v2.py`, corrected): reachability by `USABLE_RANGE_MI` with `bisect`, nearest-cheaper vs fill-and-go-to-cheapest, detour miles excluded from consumption and purchases, candidates not re-sorted, the walk runs from the origin to the final stop (the cheapest candidate within `USABLE_RANGE_MI` of the destination, A1 rule), which replaces the artificial destination price of research D7: the plan ends there, fills the tank and is charged at that station's real price; raising `TripInfeasible` from the consecutive gaps
- [X] T027 [US1] In `routing/planner.py`, add the public `plan_fuel_stops(route, start_coord, finish_coord, stations) -> tuple[list[ReceiptRow], Decimal]` calling profile, candidates, planner and `build_receipt`; interface comment first
- [X] T028 [US1] In `routing/pipeline.py`, adapt the `Planner` seam type to the receipt rows; `_plan_stops` otherwise unchanged and replace `_SHORT_TRIP_MAX_MILES = 500` with `USABLE_RANGE_MI` from `routing/params.py` (FR-016); update any existing test in `tests/unit/routing/test_pipeline.py` and `tests/integration/test_route_endpoint.py` that hard-codes 500
- [X] T029 [US1] In `api/views.py`, bind `get_stations(load_stations)` into the planner with `functools.partial`, add `stop_count` and the stop-row serialization (money rounded to two decimals only here), and add the new error extras to `_error_body`; keep `views.py` near 30 lines

**Checkpoint**: all tests pass; quickstart section 1 green.

---

## Phase 7: Polish (PR 9)

- [X] T030 [P] Update `README.md` and `ARCHITECTURE.md` with the planner flow and the module layout actually built, and replace the 500-mile short-trip wording with the usable range in `specs/002-route-orchestrator/spec.md` and its `contracts/` (T028 changes the threshold)
- [X] T031 [P] Ensure `ruff check`, `ruff format --check` and `mypy` are green over `routing/`, `api/`, `tests/`
- [ ] T032 Run quickstart section 1, then section 2 manually against live OSRM (human-run, per feature 002 practice)
- [X] T033 Terminal-leg reading is human-confirmed (2026-10-07); remove TODO(TERMINAL_LEG) from the constitution's Sync Impact Report by a PATCH amendment (v3.0.1) once the human approves

---

## Dependencies and Execution Order

- Phase 1 then Phase 2 first; T005 is needed by everything that uses `Station`.
- US3 (T012) before US2 (T016, T017), which consumes the profile.
- US4 (T019) and US2 are independent of each other; both must finish before US1's T027.
- T035 (strategy) before T026; T034 and T036 are written first with the other US1 tests.
- US1 T026 depends on the candidate shape (T017) and the receipt input; T027 to T029 are sequential.
- Polish last.

## Parallel Opportunities

- T002, T003, T004 together after T001.
- T008, T009 together after T007.
- Test tasks within a phase (T011; T013 to T015; T020 to T023) are in separate files or sections and can be written in parallel.
- US2 and US4 can proceed in parallel once Phase 2 is done.

## Implementation Strategy

- MVP is US1, which in practice requires US3, US2 and US4 first: Phases 1 to 6.
- Land one PR-sized increment at a time; confirm each phase's failing tests first, then implement.
- After Phase 4, run candidates on a real route as a sanity check before building the planner.

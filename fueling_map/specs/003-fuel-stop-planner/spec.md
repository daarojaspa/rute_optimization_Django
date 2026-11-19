# Feature Specification: Fuel-Stop Planner

**Feature Branch**: `003-fuel-stop-planner`

**Created**: 2026-10-06

**Status**: Draft

**Input**: User description: "the feature is on the folder drafts under the name planner.md" (`drafts/planner.md`: route distance profile, candidate-station filtering along the route, cost-optimal fuel-stop planning, and a cost receipt returned to the client)

## Clarifications

### Session 2026-10-06

- Q: At the destination, is the driver billed for refilling to full, or only for fuel needed for the last leg? → A: Initially answered "only fuel needed"; the human then reversed this on 2026-10-07: the constitution's terminal-leg rule stands unchanged (at the final stop the vehicle refuels the tank and that fuel is charged).
- Reserve (human decision, 2026-10-07): the reserve is fixed and equals the constitution's formula using half the search-box width as the detour distance (6.875 mi today, derived, never hard-coded). The constitution is amended accordingly (v3.0.0).
- Q: Is a search box's width the full band centered on the route, or the distance on each side? → A: The full band, centered on the route (half the width on each side).
- Q: What happens when a route needs more than 200 search boxes, or no station falls inside any search box? → A: Both are reported as infeasible (HTTP 422) with distinct reasons: the cap case says the route exceeds about 10,000 miles and recommends splitting it into shorter trips or changing the search-box spacing; the no-station case reports how far from the route the nearest station is.
- Q: What does the receipt show as the location of each stop and of the trip's start and end? → A: Each stop shows station name, city, state and coordinates; start and end show city, state and coordinates.
- Q: How is a trip that needs no fuel stop handled? → A: The normal receipt is returned with zero stops and a total of 0.00.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Cost-optimal fuel plan for a long trip (Priority: P1)

A driver asks for a route between two US cities that is longer than one tank can cover. They receive the places to stop for fuel, how much to buy at each, and the money spent at each stop and in total, chosen so the total fuel cost is as low as the available stations allow.

**Why this priority**: This is the product's core promise (constitution Purpose & Scope). Without it the route endpoint returns a map with no fuel advice.

**Independent Test**: Request a known coast-to-coast style route against a fixed set of stations and check that the stops, gallons and total match a hand-verified (or exhaustive-search) optimum.

**Acceptance Scenarios**:

1. **Given** a route longer than the vehicle's usable range and stations along it, **When** the plan is requested, **Then** the response lists stops in travel order, each with the gallons bought and its cost, and a total equal to the sum of the stops.
2. **Given** a cheaper station reachable from the current one, **When** the driver stops at the current station, **Then** only enough fuel is bought to reach the nearest cheaper station.
3. **Given** no cheaper station within range, **When** the driver stops, **Then** the tank is filled to capacity and the next stop is the cheapest reachable station.
4. **Given** identical input, **When** the plan is requested twice, **Then** both responses are identical.

---

### User Story 2 - Candidate stations are limited to those near the route (Priority: P1)

Only stations that are actually along the route, and a reasonable sideways distance from it, are considered, each described by how far along the route it sits and how far off the route it is.

**Why this priority**: The planner can only be correct and fast if it works from a small, accurate list of stations in route order.

**Independent Test**: Give a route and a station set containing both near-route and far-away stations; verify only near-route stations are returned, in route order, with correct along-route and off-route distances.

**Acceptance Scenarios**:

1. **Given** stations near and far from the route, **When** candidates are selected, **Then** far-away stations are excluded and near ones are included.
2. **Given** selected stations, **When** the list is produced, **Then** it is ordered by distance along the route, and each carries its along-route distance, off-route distance and price.
3. **Given** two stations with the same along-route distance, off-route distance and price, **When** the list is produced, **Then** only one of them remains.
4. **Given** a very short or very long route, **When** candidates are selected, **Then** coverage still spans the whole route with no gaps.

---

### User Story 3 - Accurate distance along the route (Priority: P1)

Distances along the route are measured in real road miles, so station positions and fuel needs line up with what the driver will actually drive.

**Why this priority**: Every later decision (range, reachability, fuel bought) depends on these distances.

**Independent Test**: For a route with known geometry and a known official road distance, verify the position of the last point equals the official distance and intermediate positions increase steadily from zero.

**Acceptance Scenarios**:

1. **Given** an ordered list of route points, **When** distances are computed, **Then** the first point is at 0 miles and each later point is at least as far as the previous one.
2. **Given** the routing service's official total distance, **When** distances are computed, **Then** the final position equals that official distance in miles.
3. **Given** a long east-west leg at high latitude, **When** distances are computed, **Then** the result reflects true ground distance rather than a flat-map approximation.

---

### User Story 4 - Itemized cost receipt (Priority: P2)

The client receives a detailed receipt: trip start and end, each stop with location, gallons and cost, the number of stops, and the total cost.

**Why this priority**: It turns the plan into something the driver can read and verify; value depends on Stories 1 to 3.

**Independent Test**: Feed a fixed list of purchases and verify the receipt's per-stop figures, stop count and total, with no rounding drift.

**Acceptance Scenarios**:

1. **Given** a list of purchases, **When** the receipt is built, **Then** it shows trip start, trip end, every stop with gallons and money, the stop count and the total.
2. **Given** several purchases with fractional cents, **When** the total is computed, **Then** it equals the exact sum of the per-stop amounts as shown, with no floating-point drift.
3. **Given** a trip needing no stops, **When** the receipt is built, **Then** it shows zero stops and a total of zero.

---

### Edge Cases

- No station lies within usable range of the current position: the request fails with an infeasibility outcome carrying a machine-readable reason (HTTP 422), not a generic error.
- A station is exactly at the maximum usable range: it counts as reachable.
- Several stations tie on price: ties break by lower route mile, then lower detour, then lower station ID.
- Route has only two points, or origin and destination are very close.
- Route with hundreds of points.
- Route needing more than 200 search boxes (over about 10,000 miles): rejected with a reason recommending shorter trips or a different spacing (FR-003a).
- No station inside any search box: rejected with the distance to the nearest station (FR-007a).
- The summed geometry distance and the routing service's official distance differ slightly (simplified geometry cuts corners): distances are scaled to the official figure.
- Station price or distance values with many decimals: kept exact during computation, compared with a 0.001 tolerance, and shown to two decimals only in the response.
- A trip no longer than the usable range (469.375 miles with today's parameters) needs no stop and costs nothing; a trip even slightly longer is planned normally (FR-016).
- Final leg: at the final fuel stop the vehicle refuels the tank and that fuel is charged, as the constitution states.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST compute, for an ordered list of route points, the distance in miles from the origin to each point, with the first at 0, using true great-circle ground distance.
- **FR-002**: The system MUST scale the computed distances so the total equals the routing service's official route distance (converted from meters to miles).
- **FR-003**: The system MUST select candidate stations by covering the route with overlapping search boxes spaced about every 50 miles, with at least 1 box and no more than 200 (see FR-003a); each box's length is 1.1 times the spacing and its width is one quarter of its length, measured as the full band centered on the route (half the width on each side).
- **FR-003a**: If covering the route would need more than 200 search boxes, the system MUST fail with a distinct infeasibility reason stating the route is longer than the supported maximum (about 10,000 miles) and recommending shorter trips or a different search-box spacing.
- **FR-004**: The system MUST keep a station if it lies inside at least one search box.
- **FR-005**: For every kept station the system MUST compute its distance along the route (offset) and its sideways distance from the route (detour), and attach both to the station.
- **FR-006**: The system MUST order candidates by offset and remove duplicates, where duplicates are stations sharing the same offset, detour and price.
- **FR-007**: The system MUST NOT round prices, offsets or detours during computation; they are shown to two decimal places only when serialized. Whenever two such values are compared (duplicate detection, tie-breaks), values within an absolute tolerance of 0.001 are equal.
- **FR-007a**: If no station lies inside any search box, the system MUST fail with a distinct infeasibility reason, separate from the cap reason, that reports the sideways distance from the route to the nearest station.
- **FR-008**: The system MUST produce each candidate as (station, offset, detour, price).
- **FR-009**: The planner MUST take that ordered candidate list as input and MUST NOT re-sort it.
- **FR-010**: The planner MUST apply the correctness guarantees in the constitution: reserve and usable range, detour fuel excluded from purchases, nearest-cheaper look-ahead, fill-to-capacity fallback, full free tank at origin, terminal-leg refuel charged as the constitution states, inclusive range boundary, deterministic tie-breaking, strictly increasing stops.
- **FR-011**: The planner MUST fail with a distinct "trip cannot be made" outcome when no reachable station exists from the current position.
- **FR-012**: The planner MUST be selectable by strategy for how the next stop is chosen and how much to buy, so other strategies can be added without changing the planner's flow.
- **FR-013**: The system MUST build a receipt from the purchase list containing trip start, trip end, each stop (station name, city, state, coordinates, gallons, cost), with start and end shown as city, state and coordinates, number of stops and total cost, and hand it to the API response; a trip needing no stop still gets the receipt, with zero stops and a total of 0.00.
- **FR-014**: Money calculations MUST use exact decimal arithmetic; rounding happens only when the receipt is produced.
- **FR-015**: The planner and its supporting steps MUST be plain computation with no database or web framework dependence, taking station data as arguments (constitution Principle I).
- **FR-016**: Trips no longer than the usable range MUST be returned with no stops and a total of 0.00, and any longer trip MUST go through the planner. The threshold MUST be derived from the usable range, not a separate constant.

### Key Entities

- **Route profile**: the ordered route points with the cumulative miles at each, and total miles.
- **Candidate station**: a station with its offset along the route, detour distance and price.
- **Purchase**: one fuel stop, with the station, gallons bought and money spent.
- **Receipt**: trip start and end, ordered purchases, stop count and total cost.
- **Trip conditions**: the vehicle's tank size, fuel economy, minimum fuel kept, and safety factor (constitution defaults: 50 gal, 10 mpg, 1 gal minimum).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On randomly generated small instances, the planner's total cost equals an exhaustive-search optimum in 100% of cases.
- **SC-002**: For every tested route, the final cumulative distance matches the official route distance within 0.01 miles.
- **SC-003**: No station farther from the route than the search-box width allows appears in any plan, and no station inside the search boxes is missed.
- **SC-004**: A driver gets the full plan and receipt for a cross-country route in less than 2.5 seconds, excluding the external route lookup and the one-time station load (measured from the moment the route response is in memory until the response body is ready).
- **SC-005**: Receipt totals equal the exact sum of the displayed per-stop amounts in 100% of tested cases.
- **SC-006**: Repeating a request with the same input yields byte-identical results.
- **SC-007**: Every infeasible trip produces a 422 response with a reason, never an unexplained failure; the too-long, no-nearby-station and out-of-range cases each give a different reason.

## Assumptions

- The draft names phases 0, 1, 3 and 4 and has no phase 2; the "output of phase 2" it refers to is taken to be the candidate list from phase 1.
- The routing service's geometry is already delivered as route points (the route fetch exists in `routing/osrm.py`); this feature consumes it and does not change how it is fetched.
- The existing orchestrator's planner seam (`plan_route(..., planner=None)`) is where this feature plugs in.
- The second-draft algorithm referenced from the main branch (`v2.py`) is the starting point for the planner; the constitution prevails where they differ.
- Vehicle conditions and the terminal-leg rule follow the constitution. The destination has no price, so "the final stop" is defined as follows (human-confirmed 2026-10-07, refined 2026-11-19): The final stop is the station with the lowest price among those within usable range of the destination (ties broken by lower route mile, then lower detour, then lower OPIS ID); the tank is filled to capacity there and charged at that station's price. The destination is only a stopping point for the look-ahead search: it is given an artificial price equal to the cheapest candidate within usable range of the destination, which is never billed. At the final stop the look-ahead search is overridden, because the destination would otherwise always look cheapest.
- The reserve is one fixed amount for the whole trip, derived from half the search-box width, so station detour no longer changes the range.
- Stations carry a price and a location from the offline data pipeline (spec 001).
- The search-box spacing of 50 miles is a starting resolution and may be tuned later.

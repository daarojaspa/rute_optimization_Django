# Decision log: why the fuel-stop planner is built the way it is

Written to explain the code (for a walkthrough video or a new reader). Each entry says what
problem it solves, how things worked before, how they work now, and why that choice was made.
The spec says *what* the planner must do; this file says *why the code looks the way it does*.

Suggested order for a walkthrough: 1 (the rule), 2 (the walk), 3 (how we know it is right),
then the fixes and trade-offs, 4 to 14.

All distances are miles, fuel is US gallons, money is USD. "Route mile" is the distance along
the road from the origin.

---

## 1. The final-stop rule (and why there is no "artificial destination price")

**Problem.** The constitution says that at the final stop the vehicle refuels the tank and is
charged for it. The destination itself has no price, so "final stop" had to be defined.

**Before.** The plan (research D7) gave the destination an artificial price, the cheapest
station within range of it, and overrode the look-ahead at the last station.

**After.** The final stop is the cheapest station within usable range of the destination (ties:
lower mile, then lower detour, then lower OPIS id). The planner walks from the origin to that
station, fills the tank there and pays that station's real price. No artificial price exists.

**Why.** With the artificial price a pricier station that merely *reaches* the destination
could end the plan, which contradicts the rule you chose. Walking to one named final stop is
the same rule with less machinery, and it is the same rule the test oracle (entry 3) applies.

**Where.** `routing/planner.py` (`_plan`); `spec.md` Assumptions; `research.md` D7.

---

## 2. Feasibility is checked first, from the gaps

**Problem.** A greedy walk can get stuck in the middle of a trip if two stations are too far
apart.

**Before (v2 draft).** The loop discovered the problem while walking and raised from inside it.

**After.** Before walking, `_first_gap` checks every consecutive gap: origin to first station,
station to station, last station to destination. A trip is feasible exactly when every gap fits
in the usable range. If one does not, the error carries the route mile after which nothing can
be reached (`TripInfeasible.gap_after_mile`). Once the check passes, the walk cannot get stuck.

**Why.** The answer is a clear "cannot be made, and here is where" and the walk stays simple
because it never has to handle a dead end.

**Where.** `routing/planner.py` (`_first_gap`).

---

## 3. The oracle: how we know the planner is cheapest

**Problem.** The planner decides how much money a driver spends. A greedy rule ("buy only
enough to reach the nearest cheaper station") can look right and still be wrong in odd cases.
Hand-written examples only prove the cases someone thought of.

**Before.** Nothing independent checked the cost.

**After.** `test_planner_oracle.py` builds many small random trips ("random instances": a tank
size, a trip length, a few stations with random positions and prices) from a fixed seed. For
each trip a second, independent program, the *oracle*, tries *every* way to buy fuel
("exhaustive") and keeps the cheapest. The planner's cost must equal it exactly.

How the oracle works: it uses whole miles and whole mills (1/1000 of a dollar), where the best
plan is also made of whole miles. A dynamic program then covers every pair (station, fuel level
in the tank), every purchase amount and every next station. It shares no code with the planner,
so a bug cannot hide in both. It applies the same final-stop rule (entry 1).

**Evidence.** 1,500 seeded trips (786 feasible): planner equals oracle on all of them. As a
sensitivity check, the oracle was run against a deliberately wrong strategy ("always fill up"):
677 of the 786 feasible trips mismatched, so the check does catch errors.

**Why.** Required by the constitution (Principle II, Verification) and spec SC-001. If the two
ever disagree it is reported to the human, not patched around.

**Where.** `tests/unit/routing/test_planner_oracle.py` (commit `2580f5a`).

---

## 4. The nearest-distance error path (a performance fix)

**Problem.** When no station is within 6.875 miles of the route, the API returns a 422 that
says how far the closest station is. Computing that number was slow.

**Before.** For every station, measure the sideways distance to every route segment (project
the station onto the segment, with trigonometry) and keep the smallest. With 8,200 stations on a
3,000-mile route of 400 points that is about 3.3 million projections: **11.8 seconds**, long
enough to hold a request open and tie up a worker.

**After.** A cheap first pass and an exact second pass:
1. Each search box already has a lat/lon rectangle that contains its stretch of route. The
   distance from a station to a rectangle needs only a few comparisons, and it is never larger
   than the true distance to the route inside it. Give every station its smallest such number,
   its *lower bound* ("at least this far"). This pass is complete: every station, every
   rectangle.
2. Sort the stations by lower bound, nearest first.
3. Walk the sorted list. For each station do the exact projection, but only against boxes whose
   rectangle is closer than the best exact distance found so far. Update the best.
4. As soon as the next station's lower bound is at least the best, stop the whole loop: every
   later station has an even larger lower bound and cannot win.

Same answer (415.5 miles in the test case), **0.8 seconds**. The exact projection still gives
the real answer; the rectangles only decide which stations are worth it.

**Why.** The lower bound never overestimates, so the true nearest station is never skipped. A
test compares the fast result with projecting every station on every segment (300 random
stations, equal to within 1e-9 miles). That test also passed on the old code, because the old
code was correct: it guards that the speed-up keeps giving the same answers.

**Left as is, by decision.** The rectangle check still computes one `cos` per rectangle.
Hoisting it (one `cos` per station, ranking in latitude-scaled degrees, converting to miles
once) is possible but not done: this path needs zero stations within 7 miles of the road for a
whole trip, which is rare with real data, and 0.8 s is acceptable.

**Where.** `routing/corridor.py` (`_nearest_miles`, `_rect_miles`); commit `c6b729c`.

---

## 5. Short trips: usable range, not 500 miles

**Problem.** Feature 002 treated any trip of 500 miles or less as needing no fuel stop. 500 is
the raw full-tank range (50 gal x 10 mpg) and ignores the fixed reserve and the 1 gallon
minimum.

**Before.** A 480-mile trip returned no stops and cost 0.00, although it cannot be driven.

**After.** The threshold is the usable range, 469.375 miles, derived from the box width, the
detour legs, the safety factor and the tank (`routing/params.py`), never a typed-in number.
Longer trips go through the planner, and a trip in the 469.375 to 500 band may now get a stop
or a 422 where it used to get none. Tests cover that band (480 miles).

**Why.** Constitution v3.0.0 defines the reserve as a single fixed value, which makes the range
one constant. That also lets the planner test reachability with a binary search.

**Where.** `routing/params.py`, `routing/pipeline.py`; commits `0df991c`, `0eb00fd`.

---

## 6. `Station` lives in its own tiny module

**Problem.** `corridor.py` needs the `Station` type and `planner.py` calls `corridor.py`. If
`Station` lived in `planner.py`, each file would import the other (a circular import).

**After.** `routing/station.py` is a leaf module that imports nothing from `routing/`. The same
reasoning put `Purchase` in `pricing.py`. A test also checks that nothing under `routing/` ever
imports Django or the ORM models.

**Why.** It costs one small file now and avoids an import error that would only show up when
the later modules were wired together. Found by the cross-artifact analysis before any code was
written.

**Where.** `routing/station.py`, `routing/pricing.py`, `tests/unit/routing/test_purity.py`.

---

## 7. Derived constants are rounded at 9 places

**Problem.** In binary floating point `50 * 1.1 * 0.25 / 2` is 6.875000000000002, so a station
exactly at the usable range would compare as just out of reach, breaking the rule "exactly at
range is reachable".

**After.** The derived values (max detour, reserve, usable range, box sizes) are computed from
the constants and rounded at 9 decimal places. The planner also compares distances with an
absolute tolerance of 0.001 miles (FR-007).

**Why.** Nine places is far below any distance that matters and removes the float noise that
would decide the edge case. A test pins `USABLE_RANGE_MI == 469.375` exactly.

**Where.** `routing/params.py`.

---

## 8. Candidate stations: boxes, then exact projection

**Problem.** Projecting every station onto every route segment is too slow for the normal
(successful) path too.

**After.** The route is covered by overlapping search boxes (one every 50 miles, each 1.1 times
as long, so no mile is uncovered), each with a lat/lon rectangle. A station is only projected
if it falls in a rectangle, and then only against the segments of the boxes it falls in. Each
segment is projected in its own small flat frame (miles east and north), which stays accurate
over a few miles of detour where one flat frame over a whole cross-country route would not.
Duplicates (same offset, detour and price within 0.001) are dropped, keeping the lowest OPIS id.

**Evidence.** A 3,000-mile plan with 5,000 stations runs in about 0.45 s (limit 2.5 s, SC-004).

**Where.** `routing/corridor.py` (`_boxes`, `_project`, `candidates`).

---

## 9. Distances along the route are scaled to OSRM's total

**Problem.** OSRM returns simplified geometry. Adding up straight lines between its points cuts
corners, so the total comes out a little short of the real road distance.

**After.** Cumulative haversine miles are multiplied by `official / summed`, so the last point
equals OSRM's official distance and every station offset lines up with real road miles. Haversine
is used because a flat lat/lon formula is about 25% off on east-west legs at 40 N.

**Where.** `routing/corridor.py` (`_build_profile`).

---

## 10. Money is exact

**Problem.** Floating-point money drifts, and a receipt must add up.

**After.** Gallons are rounded to 3 places and each stop's cost to cents (half up) once, in
`Decimal`; the total is the sum of the displayed costs. A float price becomes `Decimal(str(p))`
so 3.459 stays 3.459. Rounding to two decimals for display happens only in the view.

**Known trade-off.** The displayed price (two decimals, per spec FR-007) can differ from the
exact price used for the cost: 3.459 displays as 3.46, so price x gallons may not match the
cost to the cent. The total always equals the sum of the displayed costs.

**Where.** `routing/pricing.py`, `api/views.py`.

---

## 11. Stations at the same mile count as one stop

**Problem.** Two stations at the same mile with different prices: "the first cheaper one" could
pick the dearer of the two.

**After.** When the nearest cheaper station is found, the cheaper of the stations at that same
mile is taken. A test covers it.

**Where.** `routing/planner.py` (`NearestCheaper.next_stop`).

---

## 12. The strategy interface (FR-012)

**Problem.** The spec asks for the planner to be selectable by strategy, while the constitution
warns against patterns that do not help readability.

**After.** A small `Protocol` with two methods, where to drive next and how much to buy, is
the only seam. `NearestCheaper` is the constitution's rule. The walk never changes when a
policy is swapped; a test uses a deliberately different policy and checks the stops change.

**Where.** `routing/planner.py` (`FuelStrategy`, `NearestCheaper`).

---

## 13. The station list is built once per process, and never from nothing

**After.** `get_stations` loads on the first call, and every later call reuses the same
immutable tuple (same pattern as the city index). An empty result raises `StationsDataMissing`
(HTTP 503) and is not cached, so running `build_data` afterwards is picked up without
restarting the server. Only trips beyond the usable range read the station table.

**Where.** `routing/planner.py`, `api/repo.py`, `api/views.py`.

---

## 14. One test reads a real clock

**Decision.** Constitution Principle V keeps real clocks out of tests, but a hard time limit
(SC-004, under 2.5 seconds) cannot be checked another way. `test_planner_performance.py` is the
only such test, marked `slow`, with a limit about five times the measured time to avoid flaky
failures. The exception is recorded in `plan.md`.

---

## Process notes (for honesty in a walkthrough)

- Tests were written first for each change and run to see them fail, except guard tests that
  already pass (the purity check, the nearest-distance equivalence test), which protect against
  later regressions rather than prove a new behavior.
- One commit (`0eb00fd`) was first made with a failing integration test (a `Decimal` total was
  serialized as a string). It was amended before anything was pushed.
- The task list moved a few items: the filter tests (T014) went with the projection (T017), and
  `Purchase` moved to `pricing.py`. `tasks.md` and `data-model.md` were updated to match.

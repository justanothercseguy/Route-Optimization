# Algorithms — what, why, complexity, failure cases

Every algorithm here is implemented by hand in `solver/` (C++17). OR-Tools is used
only in `bench/baselines/` as a comparison. Measured numbers live in
[RESULTS.md](RESULTS.md) (generated — never typed by hand).

Notation: `n` customers, `m` vehicles, `L` = length of one route, `k` = neighbour-list size,
`V`/`E` = road-graph nodes/edges.

---

## 0. The problem (CVRPTW) and why heuristics

One depot, `n` customers with demand, time window `[ready, due]`, service time; `m`
vehicles with capacity `Q`. Every customer is served once; load ≤ Q; service starts
inside the window (early = wait, late = infeasible). Minimise total distance.

**Why NP-hard?** With one vehicle, no capacity and no windows it is already the
Travelling Salesman Problem. CVRPTW contains TSP as a special case, so a polynomial
algorithm for it would solve TSP in polynomial time.

**Why heuristics?** Exact methods (Held–Karp below) grow as `2ⁿ`: 15 stops take ~20 ms,
30 stops would take ~10⁶× longer. A business with 60–200 stops needs an answer in
seconds, so we use fast constructions + local search + a metaheuristic, and check
quality against best-known solutions and exact optima on small cases.

---

## 1. Validator — `src/validator.cpp`

- **What:** re-simulates each route from scratch: visits, load, arrival/wait/start times,
  return to depot, fleet size.
- **Complexity:** O(n).
- **Why:** it is the single source of truth. It shares *no* code with the fast O(1)
  checks, so a bug in the optimised path cannot hide itself. A second, independent
  validator exists in Python (`bench/vrp_io.py`) and both must agree.

## 2. Exact methods (test oracles) — `src/exact/exact.cpp`

### Brute force
All `(n−1)!` orders with `std::next_permutation`. O(n!·n). Only to test Held–Karp (n ≤ 8–9).

### Held–Karp dynamic programming
- `dp[mask][j]` = shortest path that starts at the depot, visits exactly the customers in
  bitmask `mask`, and ends at `j`.
- Transition: `dp[mask | 1<<k][k] = min_j dp[mask][j] + d(j,k)`.
- Answer: `min_j dp[full][j] + d(j, depot)`; tour rebuilt from parent pointers.
- **Time O(n²·2ⁿ), memory O(n·2ⁿ).** Why it beats brute force: it merges all orders that
  visited the same *set* and end at the same node — only the best one can matter.
- **Failure case:** memory/time explode past ~20 stops.

### MST lower bound (Kruskal + union-find)
- Delete one edge from any tour → spanning tree, so **MST ≤ optimal tour**.
- Kruskal: sort all edges (O(E log E)), add an edge if it joins two components; union-find
  with path compression + union by size makes each check ~O(α(n)) ≈ O(1).
- Used to say "no route can be shorter than X" when the optimum is unknown. Measured: it
  is a loose bound (see RESULTS.md); a 1-tree / Held–Karp bound would be tighter.

## 3. Construction heuristics — `src/construction/construction.cpp`

| Algorithm | Idea | Complexity |
|---|---|---|
| Nearest neighbour | From where you are, go to the nearest stop you can still reach on time with room in the vehicle; else go home and start a new route. Our "driver from memory" baseline. | O(n²) |
| Clarke–Wright savings | Start with one route per customer. Joining route ending in `i` with route starting in `j` saves `d(0,i)+d(0,j)−d(i,j)`. Sort savings descending, merge when feasible. | O(n² log n) (sorting) |
| Sweep | Sort customers by polar angle around the depot; fill a vehicle in angle order, placing each stop at its cheapest feasible position; when nothing fits, open the next vehicle. | O(n log n) + insertion |
| Cheapest / regret-k insertion | Every unrouted customer knows its best insertion in every route. Regret = how much worse its 2nd..k-th best routes are. Insert the customer with the biggest regret first ("the one with most to lose by waiting"). k=1 = cheapest insertion. | naive O(n³); with a per-(customer, route) cache only the changed route is recomputed |

Feasibility of merges/insertions is O(1) thanks to segment concatenation (§4).

**Failure cases:** NN is myopic (last stops are far apart). Savings ignores time windows
when ranking and tends to use many vehicles under tight windows. Sweep assumes the
depot is central and clusters by angle, poor with clustered windows. Regret is slower.

### Fleet limit and several trips per vehicle — `src/fleet_limit.cpp`

**Problem.** The construction heuristics open a new route whenever nothing fits, so they can
use 5 scooters when the owner has 4. The number of vehicles must be a hard limit.

**Reload model.** The depot is copied into the instance as a *reload* stop (service time =
loading time) that a route may visit several times, so one route is one scooter's whole day.
A segment summary now stores the load of its heaviest trip plus the load before its first and
after its last reload. Gluing two summaries adds `A.tail + B.head` for the trip that crosses
the join, so the capacity check stays **O(1)** and every local search move works unchanged.

**Steps.**
1. *Chain:* take the whole trips from the construction, longest first, and give each to the
   least busy scooter that can fit it (LPT, "longest processing time first", from machine
   scheduling). Each try re-simulates the route, so it is O(L) per position.
2. *Insert* the remaining stops at their cheapest feasible position, with a reload when needed.
3. *Ruin and recreate:* while stops are left out, remove a few neighbouring stops, re-insert
   everything in random order, and keep the result if fewer important stops are left out. A
   stop that keeps being left out gets a higher weight (an "absence counter").
4. Swap left-out stops with planned ones that have a later deadline, then run the normal local
   search and annealing on what is planned, and try the left-out stops again.

**Trade-off.** At most half of the time budget goes to fitting orders in, the rest to shorter
routes. If everything already fits, this step returns at once and costs nothing.
Measured in RESULTS.md ("Several trips per scooter").

**Failure cases.** It is a heuristic: a left-out stop is not a proof that no plan exists. With
1000 orders on 4 scooters the shift itself is too short, so the product lists what is left out
and solves what-if variants (more scooters, longer shift) to suggest a fix that was checked.

## 4. O(1) time-window and capacity checks — `include/vrp/segment.hpp`

The key data structure. Any sequence of stops is summarised by 6 numbers:
`duration, time_warp, earliest, latest, load, distance`. Two summaries can be glued in
O(1) (`concat`):

```
delta  = A.duration − A.time_warp + t(A.last, B.first)
wait   = max(B.earliest − delta − A.latest, 0)
warp   = max(A.earliest + delta − B.latest, 0)
duration = A.duration + B.duration + t + wait
time_warp = A.time_warp + B.time_warp + warp
earliest = max(B.earliest − delta, A.earliest) − wait
latest   = min(B.latest − delta, A.latest) + warp
```
The sequence is feasible iff `time_warp == 0` and `load ≤ Q`.

For every route we precompute **prefix** summaries (depot … position p) and **suffix**
summaries (position p … depot) in O(L) — `route_cache.hpp`. Then a move that rebuilds a
route as `prefix + (1–3 stops) + suffix` is checked in **O(1)** instead of re-simulating
O(L). Interview answer to "how do you check a time window in O(1) after a move?" is
exactly this (Kindervater & Savelsbergh 1997; Vidal et al. 2013).

Honest limit: intra-route moves (both ends in the same route) need one *middle* range,
which costs O(L) to summarise. Inter-route moves are fully O(1).

## 5. Local search — `src/local_search/`

| Move | What it does |
|---|---|
| Relocate | move one stop to another position/route |
| Or-opt | move a block of 2–3 consecutive stops |
| Swap | exchange two stops (same or different routes) |
| 2-opt | reverse a segment inside a route (removes self-crossings) |
| 2-opt* | exchange the tails of two routes |

- **Granular search / neighbour lists:** for customer `u` we only try moves that make `u`
  adjacent to one of its `k` (=20) nearest neighbours. One pass is O(n·k) evaluations
  instead of O(n²). Neighbours come from a **k-d tree** (O(n log n) build, ~O(log n + k)
  query) or, for road matrices, a partial sort of each row.
- **Delta evaluation:** the change in distance is computed from the summaries, never by
  recomputing the whole solution.
- **First improvement:** apply a move as soon as it improves; repeat until a full pass
  finds nothing (a local optimum).
- Correctness is tested by a property test: for thousands of random moves, the
  *predicted* delta and feasibility must equal what actually happens after applying it
  (`tests/test_local_search.cpp`).

## 6. Simulated annealing — `src/metaheuristics/simulated_annealing.cpp`

- Random move from the neighbourhoods above; accept if better, or if worse with probability
  `exp(−Δ/T)`.
- `T(t) = T0 · (T_end/T0)^(t/limit)`: hot at the start (explore), cold at the end (exploit).
- `T0` is calibrated automatically so an average worsening move is accepted 50% of the time.
- **Anytime:** keeps the best-ever solution and returns it when time is up; ends with a
  local-search polish.
- **Seeded:** `std::mt19937_64(seed)`; with `--iters N` instead of a time limit, runs are
  bit-for-bit reproducible (tested).
- **Failure cases:** needs time (it is the slow part); poorly tuned T0 wastes time; for
  vehicle-count minimisation a dedicated route-elimination step would be better.

## 6b. Ruin and recreate (default) — `src/metaheuristics/ruin_recreate.cpp`

A simplified version of SISR (Christiaens & Vanden Berghe, *Transportation Science* 2020).
Annealing changes one or two stops per step; with tight time windows most such steps are
infeasible, so it gets stuck. Ruin and recreate takes bigger steps:

- **Ruin:** pick a random stop; walk through it and its nearest neighbours (close on the map)
  and remove a short string of consecutive stops (1–10) around each, until about
  `n/5` stops (between 10 and 30, random 1 to 2× that) are out. Nearby stops come out together,
  so they can be rebuilt in a different order.
- **Recreate:** put the removed stops back one by one at their cheapest feasible place (O(1)
  check per position with the prefix/suffix segments), in a random order, farthest-from-depot
  first, or tightest-window first. Each position is skipped with 1% probability ("blinks"), so
  the same ruin can rebuild differently. A new vehicle is opened only if the fleet has one left;
  a route the ruin emptied counts as a parked vehicle, so refilling it needs a free one too.
- **Accept** like annealing (always if shorter, else with probability `exp(−Δ/T)`, with `T`
  cooling from 1× to 0.005× the average edge length). If a stop fits nowhere, or a route ends
  up over the box limit or late (ruin can take out a reload and join two trips), the attempt is
  dropped. Keeps the best ever; ends with a local-search polish (2-opt is not in the ruin step).
- **Measured:** before/after on the Amazon tuning and held-out routes, one thread and 2 s,
  in RESULTS.md. Only the removal size and the temperature were tuned, on the tuning routes.
- **Failure cases:** one ruin–recreate step costs O(removed × route length), so it does
  fewer steps per second than annealing on very long routes; it does not try to use fewer
  vehicles.

## 7. Road network — `src/graph/road_graph.cpp`

- **Graph:** CSR adjacency list (offsets + targets + weights), O(V+E) memory, contiguous
  neighbour scans. Directed, so one-way streets are respected.
- **Dijkstra:** binary min-heap with lazy deletion (push duplicates, skip stale pops instead
  of decrease-key). O((V+E) log V).
- **A\*:** same, ordered by `g + h` with `h` = haversine distance to the target. Road length ≥
  straight-line length, so `h` never overestimates → still optimal, explores far fewer nodes.
- **Bidirectional Dijkstra:** forward from `s`, backward from `t` on the reversed graph,
  stop when `top_f + top_b ≥ μ` (best meeting distance). Two balls of radius d/2.
- **Distance matrix + memoisation:** one early-stopping Dijkstra per stop (stops when all
  other stops are settled), computed once and reused by every solver call.
  O(k·(V+E) log V) for k stops. Only touched entries are reset between runs.
- **Snapping:** each address is snapped to its nearest road node with a k-d tree.
- **Haversine:** great-circle distance, stable for short distances.

## 8. Traffic by time of day (time-dependent VRP)

**Model (Ichoua–Gendreau–Potvin).** The day is cut into slots (e.g. 08:30–11:00 morning
rush). In each slot every road has a constant *speed*; the solver gets one travel-time
matrix per slot (`"time_slots"` in the instance JSON). `Instance::arrive(i, j, t)` drives
the leg: it spends time in the current slot, and if the slot ends mid-leg it continues the
*remaining fraction of the distance* at the next slot's speed.

- **FIFO guaranteed:** leaving later never means arriving earlier, because speed (not
  travel time) is piecewise constant. Test `ArrivalIsFifoAndInverseIsConsistent`.
- **Inverse:** `latest_departure(i, j, a)` = the latest time you can leave `i` and still be
  at `j` by `a` (same walk, backwards in time). Because of FIFO it is well defined.
- **Fast feasibility:** the static O(1) segment trick (§4) assumes fixed travel times, so in
  traffic mode `RouteCache` also stores, per position, the forward start time and the
  backward *latest start* (`latest[p] = min(due_p, latest_departure(p, p+1, latest[p+1]) - service_p)`).
  A move is feasible if the new piece fits between them; only the newly created legs are
  re-simulated, so a check costs O(length of the moved piece), usually 1–3 stops.
- **Cost stays distance.** Traffic changes *when* you arrive (and so which plans are
  feasible), not the objective.
- **Where the slot speeds come from** (`roads/traffic_profile.py`, `roads/conditions.py`):
  1. a default profile per OSM road class (major / secondary / local). The Jaipur peak
     multipliers in it are ASSUMED, sensible defaults, not measured;
  2. learned driver times per road and per hour override the default for that road;
  3. if `TRAFFIC_PROVIDER` is set (TomTom / HERE, free tier, off by default), live flow
     replaces the current slot for the roads on the planned legs.
- **Failure cases:** profiles are averages, so an accident is only seen through a
  dispatcher/driver report or a live provider; slot boundaries are hard steps.

## 9. Live road changes

- **Closures / slow roads:** an event is stored per road edge; the C++ graph applies a
  factor (≤ 0 = closed, weight ∞) before the shortest-path search, so paths re-route.
- **Live re-plan:** each scooter's remaining stops are re-sequenced from its *current*
  position with an asymmetric matrix trick (row 0 = where it is now, column 0 = depot).
- **Learning speeds:** a driver's actual leg time vs the predicted one gives a ratio,
  clamped to [0.5, 5], spread over the leg's roads with an exponential moving average
  (rate 0.3) per road and hour.

### Orders added, cancelled or edited during the day (`change_live` in `api/plan.py`)
Delivered stops never change. Each scooter starts from where it is now, not from the kitchen.
- **Cancelled:** only the scooter carrying the order is re-planned.
- **Added:** the box is still in the kitchen, so it can only join a trip that has not left yet.
  Every scooter tries it on its next trip (spare scooters too) and the earliest delivery that
  makes nobody newly late wins. That is one small solve per scooter, run in parallel.
- **Edited:** if the box is already on a scooter, that scooter gets the new address. Otherwise it
  is a cancel plus an add.
- **Trade-off:** orders are not moved between the other scooters, so the plan can be a little
  longer than planning the whole day again, but drivers' routes change as little as possible.

### More than one kitchen (`per_kitchen` and `solve_plan` in `api/plan.py`)
"Cluster first, route second": each order goes to its nearest kitchen in a straight line
(O(orders x kitchens)), then every kitchen is an ordinary one-depot problem, solved in parallel.
Orders a kitchen cannot fit are offered to the next nearest one, and that is kept only if fewer
orders are left out in total.
- **Failure case:** an order halfway between two kitchens may be cheaper from the farther one,
  because the split looks at distance and not at the routes. A true multi-depot solver would
  move such orders during local search.

### Several starts, best one wins (`bench/vrp_io.py: solve_best`)
The app runs the search (ruin and recreate) from up to 8 random seeds at once (half the CPU cores) and keeps the plan
with the fewest orders left out, then the shortest. Waiting time stays the same because the runs are
independent. Measured on the simulated 60-order Jaipur day, 4 s per run, 8 repeats:

| | shortest | average | longest |
|---|---|---|---|
| 1 start | 85.3 km | 91.2 km | 98.2 km |
| 8 starts | 84.0 km | 85.8 km | 89.0 km |

On a one-core server there is only one start, so plans vary more there. The benchmark tables use
one start, so they stay comparable with OR-Tools at equal time.

### Street maps for any place (`roads/areas.py`, `roads/streetmap.py`)
Nothing is tied to one city. The kitchens and orders decide which map is needed.
- **Which area:** each order joins its nearest kitchen's group, each group gets a box around its
  points plus 1.5 km, and overlapping boxes are joined. Two kitchens in one city share a map, and
  kitchens in two countries get one each. Orders over 80 km from every kitchen are reported as
  probable mistakes instead of stretching the map.
- **How much:** every street if the box is under 300 km². Above that, main roads everywhere and all
  streets only in squares around the stops.
- **From OSM to a graph:** (1) a node shared by two ways is a junction; (2) between junctions,
  Douglas-Peucker drops bends under 15 m but keeps the true length; (3) one-way streets give one
  directed edge; (4) Kosaraju's algorithm, O(V + E), keeps the largest strongly connected part, so
  every stop can reach every other one.
- **Reuse:** maps stay on disk, and any plan whose points they cover uses them without a download.
- **Blocked roads and learned speeds** are stored by position, because every map numbers its nodes
  differently.
- **Failure cases:** the free map servers are sometimes busy (three rounds of tries, then
  straight-line estimates with a clear message). A stop over 300 m from any road adds that gap to
  its distance. The rush-hour profile is one assumed pattern for every city until speeds are learned.

### Spelling help in any city
Area and street names come from the same map. A bigram index (which names share the most letter
pairs) picks at most 40 candidates, and edit distance runs only on those. That keeps a city with
thousands of names fast, where comparing every name with every part of the address would be slow.
Accents are ignored and all scripts work. Streets allow smaller mistakes (17%) than areas (27%),
because many street names look alike.

## 10. Product layer (Python, `api/address.py`)

- **Vocabulary from OpenStreetMap,** not a hand-typed list: suburbs, housing colonies, stations
  and street names around the kitchen, with their positions.
- **Matching order:** learned alias → exact → phonetic key (merges letters that
  sound alike, so "Maalviya" = "Malvia"; areas only) → Levenshtein
  edit distance (two-row DP, O(m·n)) normalised by length.
- **Address scan:** tries every 1–3-word phrase of the typed address, so "12-B, near park,
  Malvya Ngr" finds the locality inside it.
- **Learning:** when a user confirms a pin, the spelling becomes an alias and short words
  that abbreviate a full word ("ngr" → "nagar") are learned as abbreviations for all names.
- **Trie** for autocomplete: O(prefix length + results).
- **Geocoding:** location cache → Nominatim (1 request/s) within 40 km of the kitchen, nearest of
  the equally good answers → the whole world if the address names another town → the middle of
  the street or area, flagged *approximate* so the user drags the pin.

---

## Interview prep

- *How do you know the solutions are good?* Validator on every run; gap to best-known on
  Solomon/CVRPLIB; same-time-limit comparison with OR-Tools; exact optimum (Held–Karp) on
  ≤15 stops; MST lower bound.
- *How do you check a time window in O(1)?* §4: prefix/suffix segment summaries + O(1) concat.
- *Scale to 10,000 stops / 1,000 businesses?* Each business is an independent small
  instance → horizontal scaling (a job queue + stateless solver workers). For one huge
  instance: neighbour lists keep local search O(n·k); replace the dense n² matrix with
  on-demand road queries (Contraction Hierarchies) + caching; decompose geographically
  (cluster, then solve clusters in parallel).
- *What if there are more orders than the vehicles can carry?* §3, fleet limit: reloads are depot
  copies inside a route, the segment summary tracks the heaviest trip, so capacity is still O(1).
- *Why C++ for the solver, Python for the rest?* The solver does millions of move
  evaluations per second (tight loops, cache-friendly arrays); everything else is I/O and
  glue where Python's libraries (pandas, OR-Tools, FastAPI) win. A JSON-over-CLI boundary
  keeps them independent and testable.
- *How do you handle traffic?* Time-dependent travel times (§8): per-slot speeds, FIFO,
  forward/backward schedules so checks stay fast. Benchmark in RESULTS.md: plans that ignore
  rush hour are late; traffic-aware plans are not (simulated city, assumed peaks).
- *Why is shortest not always best (Amazon)?* See RESULTS.md: drivers trade distance for
  parking, one-way streets, building access, and local knowledge the travel-time matrix
  does not capture.

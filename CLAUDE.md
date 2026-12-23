# Delivery Route Optimizer — Project Brief

> This file gives Claude Code the full context of the project. Read it fully before doing
> any work, and keep the **Status** section at the bottom up to date.

---

## 1. Who I am and why this project exists

- **Me:** Adhya Jain, B.Tech CSE (AI & ML), Manipal University Jaipur, graduating 2028.
  Strong in DSA and C++; also know Python, JavaScript, React, Node.js, PostgreSQL, Neo4j,
  Docker, Kafka, PyTorch.
- **Target roles:** **SDE internships** at product companies (big tech and strong startups).
  This is my **primary resume project** for SDE roles.
- **Why this project:** the hard part is **algorithms I implement myself**, so I can explain
  every decision confidently in interviews, and every claim is backed by a measured number.
- **Secondary projects (separate repos, not part of this one):** a distributed job scheduler
  (Python + Postgres) and an uplift-modeling ML project.

### Rules for working with me (important)
1. **I must be able to explain every line in an interview.** When you write non-trivial code,
   explain the idea, its time complexity and the trade-off in a few sentences. Prefer clear
   code over clever code.
2. **I implement the core algorithms myself.** Don't replace them with library calls
   (OR-Tools is used **only** as a baseline to compare against, never inside the solver).
3. **Measure everything.** Every algorithm change must be run through the benchmark harness,
   and the results table updated. No claims without numbers.
4. **Correctness first.** Every solution must pass the validator. Tests come with each feature.
5. Small, focused commits with clear messages. Update this file's Status section as we go.

---

## 2. The problem

Small delivery businesses (tiffin services, milk and water-can suppliers, laundries,
pharmacies) deliver to 30–200 addresses a day with a few drivers, usually planning routes from
memory. Large companies (Swiggy, Zepto, Amazon) have in-house routing; paid tools exist but are
built for larger fleets.

**Goal:** given a depot, a set of delivery stops, vehicles and constraints, produce routes for
each vehicle that minimise total distance/time while respecting all constraints, fast enough
to use interactively.

### Formal problem: Capacitated Vehicle Routing Problem with Time Windows (CVRPTW)
- One depot; `n` customers, each with a location, a demand, a time window `[earliest, latest]`
  and a service time.
- `m` vehicles, each with a capacity.
- Every customer visited **exactly once** by exactly one vehicle.
- Each route starts and ends at the depot.
- A vehicle's total load never exceeds its capacity.
- Service at a customer starts within its time window (arriving early means waiting;
  arriving late is infeasible).
- **Objective:** minimise total travel distance (secondary: number of vehicles used).

The problem is **NP-hard**, so the solver uses heuristics and metaheuristics, plus exact
methods for small instances to check quality.

### Non-goals (for now)
- Live traffic data, multiple depots, pickup-and-delivery, driver breaks.
  (Can be added later as stretch goals.)

---

## 3. How the project is evaluated (the numbers for my resume)

No real business pilot. Evidence comes from five layers, all reproducible:

| # | Evaluation | Data | Metric |
|---|---|---|---|
| 1 | **Correctness** | Random instances (property-based tests) | Validator passes 100% |
| 2 | **Benchmarks** | **Solomon** VRPTW instances; **CVRPLIB** instances | % gap to best-known solution |
| 3 | **Industry baseline** | Same instances | Distance and runtime vs **Google OR-Tools** with the same time limit |
| 4 | **Real driver routes** | **Amazon Last Mile Routing Research Challenge** dataset (2021, AWS Open Data) | % distance vs the sequences drivers actually drove |
| 5 | **Exact optimum on small cases** | Instances with ≤ 15 stops | Gap to Held–Karp optimum |

Plus:
- **Performance:** runtime for 50 / 100 / 500 / 1000 stops; solution quality vs time limit.
- **Jaipur simulation (demo):** realistic instances built from real Jaipur OpenStreetMap
  road and building data with generated orders (e.g. 60 tiffin deliveries with lunch time
  windows). Always labelled as **simulated**.

Notes:
- Check each dataset's documentation for exact file formats and licence before use.
- Amazon nuance (good interview point): drivers sometimes take longer routes on purpose
  (parking, one-way streets, building access). Shortest is not always best in practice.
  Report this honestly.

**Target resume bullet (fill in real numbers only):**
> Built a vehicle-routing engine (C++, Python, React, OpenStreetMap) for deliveries with time
> windows and capacity limits: within X% of best-known solutions on the Solomon benchmarks,
> Y% of Google OR-Tools' route length at Z× the speed, and N% shorter than real Amazon
> drivers' routes across K routes.

---

## 4. Algorithms and data structures

**Core** = must build. **Optional** = only after the core is done and measured.

### 4.1 Road network and distances
| Algorithm / structure | Use | Complexity | Tier |
|---|---|---|---|
| Graph as adjacency list | OSM road network (nodes = intersections, weighted edges = roads) | O(V + E) memory | Core |
| Dijkstra with binary min-heap | Shortest road distance | O((V + E) log V) | Core |
| A* (haversine heuristic) | Faster point-to-point queries | Same worst case, much faster in practice | Core |
| Bidirectional Dijkstra | Faster queries | ~half the search space | Optional |
| Distance matrix + memoisation | All stop-to-stop distances computed once, reused | k Dijkstra runs | Core |
| Contraction Hierarchies | Very fast queries after preprocessing | Advanced | Optional |

### 4.2 Spatial
| Haversine formula | Straight-line distance between coordinates | O(1) | Core |
|---|---|---|---|
| k-d tree or grid hashing | Nearest stops / neighbour lists for local search | O(log n) query | Core |

### 4.3 Construction heuristics (first solution)
| Nearest neighbour (greedy) | Baseline ("driver from memory") | O(n²) | Core |
|---|---|---|---|
| Clarke–Wright savings | Merge routes by largest savings (sort savings list) | O(n² log n) | Core |
| Sweep algorithm | Sort by polar angle around depot, cut into routes | O(n log n) | Core |
| Cheapest insertion / regret-k insertion | Insert stops where they add least cost | O(n³) naive | Core |
| First-fit decreasing (bin packing) | Fit demand into vehicle capacity | O(n log n) | Optional |

### 4.4 Local search (improvement)
| 2-opt | Reverse a segment within a route (removes crossings) | Core |
|---|---|---|
| Or-opt | Move a segment of 1–3 stops elsewhere | Core |
| Relocate / swap | Move or exchange stops within and between routes | Core |
| 2-opt* | Exchange tails of two routes | Core |
| **O(1) delta evaluation** | Cost change of a move without recomputing the route | Core |
| **Prefix/suffix arrays for time windows** | O(1) feasibility check of a move (forward time slack, cumulative load) | Core |
| Neighbour lists (granular search) | Only try moves between nearby stops | Core |

### 4.5 Metaheuristics
| Simulated annealing | Accept worse moves with decreasing probability | Core |
|---|---|---|
| Tabu search (hash set of recent moves) | Avoid cycling | Optional |
| (Adaptive) Large Neighbourhood Search | Destroy part of the solution and repair it | Optional (strong stretch goal) |

### 4.6 Exact methods and bounds (also used as test oracles)
| Held–Karp DP over bitmasks | Optimal TSP for ≤ ~15 stops | O(n²·2ⁿ) | Core |
|---|---|---|---|
| Brute force over permutations | Oracle for ≤ 8 stops, to test Held–Karp itself | O(n!) | Core |
| MST (Kruskal + union-find) | Lower bound on single-route TSP length | O(E log E) | Core |

### 4.7 Driver assignment
| Capacity-constrained clustering (k-means variant) | Split stops among drivers | Optional |
|---|---|---|
| Hungarian algorithm | Optimal driver ↔ cluster matching | O(n³) | Optional |

### 4.8 Indian address handling (product layer)
| Levenshtein edit distance (DP) | Fuzzy-match locality names ("Malviya Ngr" → "Malviya Nagar") | O(mn) | Optional |
|---|---|---|---|
| Trie | Autocomplete localities and landmarks | O(length) | Optional |
| Hash map cache | Remember each customer's confirmed location | O(1) | Optional |

### 4.9 Engineering practices
- **Seeded random number generator** everywhere: every run is reproducible from a seed.
- **Anytime solver:** respects a time limit and always returns the best solution found so far.

---

## 5. Architecture

```
            ┌────────────────────── Web UI (React + Leaflet) ───────────────────────┐
            │ upload/paste orders · map of stops & routes · driver view · compare   │
            └───────────────────────────────┬───────────────────────────────────────┘
                                            │ REST
                              ┌─────────────▼──────────────┐
                              │ API (Python, FastAPI)      │
                              │ instances, runs, results   │──── PostgreSQL
                              └─────────────┬──────────────┘
                                            │ JSON in / JSON out
                              ┌─────────────▼──────────────┐
                              │ Solver core (C++17, CLI)   │
                              │ construction · local search│
                              │ metaheuristics · validator │
                              └─────────────▲──────────────┘
                                            │
            ┌───────────────────────────────┴───────────────────────────────────────┐
            │ Benchmark harness (Python): parsers · OR-Tools baseline · results CSV │
            │ Road network tools: OSM → graph → distance matrices                   │
            └───────────────────────────────────────────────────────────────────────┘
```

**Key decision:** the solver is a standalone C++ command-line program that reads an instance
as JSON and writes a solution as JSON. Python calls it as a subprocess. This keeps the C++
simple (no Python bindings to build on Windows), makes the solver testable on its own, and
lets the harness, API and tests all use the same interface. (pybind11 bindings are a possible
later optimisation, not needed now.)

---

## 6. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Solver core | **C++17**, CMake, nlohmann/json | Speed; my strongest language; algorithms are the resume core |
| C++ tests | GoogleTest (or Catch2) | Unit tests per algorithm |
| Harness and tooling | **Python 3.11+**, pytest, **Hypothesis** (property-based tests), pandas, matplotlib | Parsers, experiments, charts |
| Baseline | **Google OR-Tools** (Python) | Industry comparison only |
| Road data | **OpenStreetMap** via OSMnx (download/export Jaipur road graph) | Free, real road network |
| Geocoding | Nominatim (respect its usage policy: low request rate, cache results) | Address → coordinates |
| API | **FastAPI** | Simple, typed |
| Database | **PostgreSQL** | Instances, runs, results, customer location cache |
| Frontend | **React + Leaflet** (OSM tiles), Tailwind | Map-based UI |
| CI | **GitHub Actions** (Linux): build C++, run all tests, run a small benchmark subset to catch quality regressions | |
| Deployment | **Free tiers:** Vercel (web), Render (API + solver Docker image), Neon (Postgres) | Changed from AWS to avoid cost; see docs/DEPLOY.md. The same Docker image can move to AWS later. |

**My setup:** Windows laptop (12th-gen Intel i7, no GPU), no Docker locally.
- Build C++ with **WSL2 (Ubuntu) + g++ + CMake**, or MSVC + CMake. Prefer WSL2 so local
  builds match CI.
- Nothing in this project needs a GPU.
- Postgres: native install or a free Neon database.

---

## 7. Repository layout (target)

```
route-optimizer/
├── CLAUDE.md                 this file
├── README.md                 public-facing: problem, results table, demo GIF, how to run
├── docs/
│   ├── DESIGN.md             architecture and key decisions
│   ├── ALGORITHMS.md         each algorithm: idea, complexity, why it's used, results
│   └── RESULTS.md            benchmark tables and charts (generated)
├── solver/                   C++ core
│   ├── CMakeLists.txt
│   ├── include/ src/         instance, solution, validator, construction/, local_search/,
│   │                         metaheuristics/, exact/ (held_karp, brute_force), graph/
│   ├── app/main.cpp          CLI: solve --instance x.json --algo savings+ls+sa --time 5 --seed 1
│   └── tests/
├── bench/                    Python harness
│   ├── parsers/              solomon.py, cvrplib.py, amazon_lastmile.py
│   ├── baselines/ortools_solver.py
│   ├── run_benchmarks.py     runs every algorithm on every instance → results/*.csv
│   └── report.py             tables + charts for docs/RESULTS.md
├── roads/                    OSM download, graph export, distance matrices, Jaipur instances
├── api/                      FastAPI app
├── web/                      React + Leaflet app
├── data/                     (git-ignored) downloaded datasets
└── .github/workflows/ci.yml
```

---

## 8. Milestones (about 8 weeks; each must end with tests passing and results updated)

1. **Foundations.** Instance/solution model (C++ + JSON), Solomon and CVRPLIB parsers,
   **validator**, nearest-neighbour baseline, brute force + **Held–Karp** exact solvers,
   benchmark harness writing a results CSV. *Done when:* the validator rejects broken
   solutions in tests, Held–Karp matches brute force on random small instances, and the
   baseline has a results table on all Solomon instances.
2. **Construction heuristics.** Savings, sweep, cheapest/regret insertion. Compare all on
   benchmarks.
3. **Local search.** 2-opt, Or-opt, relocate, swap, 2-opt*, with O(1) delta evaluation,
   O(1) time-window feasibility and neighbour lists. Measure improvement and speed.
4. **Metaheuristic + baseline.** Simulated annealing (seeded, time-limited, anytime).
   OR-Tools comparison at equal time limits. Runtime-scaling and quality-vs-time charts.
5. **Real roads.** Jaipur OSM graph, Dijkstra / A* (+ bidirectional), distance matrices,
   k-d tree. Generated Jaipur demo instances (labelled simulated).
6. **Real driver routes.** Amazon Last Mile parser and evaluation against actual driven
   sequences; write up the "shortest isn't always best" analysis.
7. **Product.** FastAPI + Postgres + React/Leaflet: upload or paste orders, solve, see routes
   on a map, driver view, re-optimise when an order is added or cancelled mid-day.
8. **Polish and ship.** Address handling (edit distance, trie, location cache), free deploy (Vercel + Render + Neon),
   CI, README with results table and a 60–90 s demo video, docs/ALGORITHMS.md.

**Stretch goals (only after all of the above):** Large Neighbourhood Search, tabu search,
Hungarian driver assignment, Contraction Hierarchies, multiple depots, driver breaks.

---

## 9. Interview preparation (keep notes in docs/ALGORITHMS.md as we build)
For each algorithm I should be able to answer:
- What does it do, in one sentence? What's its time complexity?
- Why did I choose it over the alternatives? What did it improve, in measured numbers?
- What are its failure cases?

Likely questions to prepare:
- Why is VRP NP-hard, and why heuristics instead of an exact solver?
- How do you check a time-window constraint in O(1) after a move?
- How do you know your solution is good? (benchmarks, best-known gaps, Held–Karp, MST bound)
- How would this scale to 10,000 stops or 1,000 businesses?
- Why C++ for the solver but Python for everything else?

---

## 10. Status
(Updated 2026-12-18 — works in any city; street maps and area names download on demand.)

- [x] M1 Foundations — instance/solution JSON, Solomon + CVRPLIB parsers, validator (C++ and
      independent Python), nearest neighbour, brute force + Held–Karp (tested equal), MST bound,
      benchmark harness → CSV. *Pending:* run on all Solomon instances (download data first).
- [x] M2 Construction — savings, sweep, cheapest / regret-2 / regret-3 insertion.
- [x] M3 Local search — relocate, Or-opt, swap, 2-opt, 2-opt*; O(1) segment-concatenation
      feasibility; k-d tree neighbour lists; property test that predicted delta == real delta.
- [x] M4 Simulated annealing (seeded, anytime) + OR-Tools baseline harness. *Pending:* Solomon run.
- [~] M5 Real roads — C++ Dijkstra / A* / bidirectional / matrix / snapping done and tested on
      synthetic grids; OSM download + Jaipur instance scripts written. *Pending:* run them on the laptop.
- [x] M6 Amazon Last Mile — parser + evaluation, run on 100 High-score routes (see RESULTS.md).
- [x] M7 Product — FastAPI + Postgres/SQLite + React/Leaflet, driver view, compare, re-optimise.
- [x] Amazon re-run realistically (time windows, service times, capacity).
- [x] Amazon evaluation rebuilt as a from-scratch test (2026-12-20): no planner sees the driver's
      order; ours vs OR-Tools vs the driver, equal CPU (1 thread, 2 s); fixed tuning / held-out
      split by route-id hash. Old driver-seeded runs moved to `results/superseded/`.
- [x] Ruin and recreate (SISR-style) added and made the default search; tuned on the tuning
      split only; before/after on the held-out split in RESULTS.md.
- [x] Product for a business owner — order form with address autocomplete and auto-correct
      (OSM locality names, phonetic + edit distance, learns from confirmed pins), animated
      scooter playback, road-following route lines.
- [x] Live roads — dispatcher block/slow road, driver "blocked road" report, live re-plan of
      unvisited stops, learned road speeds from driver times, optional TomTom/HERE plug-in.
- [x] Traffic by time of day — time-dependent travel times (IGP model, FIFO) inside the C++
      solver and both validators; road-class profiles (ASSUMED Jaipur peaks) refined by learned
      speeds; static-vs-traffic-aware benchmark in RESULTS.md (simulated city).
- [x] Fleet limit and multi-trip — never more vehicles than chosen; scooters reload at the depot and
      go out again; orders that don't fit are listed with checked suggestions; benchmark in RESULTS.md.
- [x] Web app redesign — dark dashboard (light theme too): guided steps, order tracking, live
      scooter status, efficiency and rupee cost panels, phone-first driver view.
- [x] Compare page = real Amazon routes (15 routes, 5 US cities): our plan next to the driver's, on
      two maps, plus the 100-route table. The old algorithm comparison page was removed on request.
- [x] Own kitchens by address (more than one), paste many addresses at once, click a customer to
      edit and re-plan, mid-day changes that leave delivered stops untouched.
- [x] Any city in the world — `roads/areas.py` + `roads/streetmap.py` fetch streets and names for
      wherever the kitchens and orders are; address search, spelling help and currency follow. Jaipur is
      only the sample day. Checked in Bengaluru, Berlin (addresses only), Lisbon and Jaipur.
- [x] Steadier plans — the app runs up to 8 starts side by side and keeps the best (ALGORITHMS.md).
- [x] Late rather than left out — orders that can't make their promised time go out on extra trips
      after each scooter's on-time trips (api/plan.py `_deliver_late`), marked late; on-time orders are
      never moved. Comparisons with nearest-stop and OR-Tools use the on-time plan. Fixed two
      ruin-and-recreate bugs found here: it could open one vehicle too many, and could accept a trip
      over the box limit after removing a reload.
- [~] M8 Polish — CI, docs, Docker/Render/Vercel config done; deployed (Vercel + Render + Supabase),
      Amazon demo routes in deploy/amazon. *Pending:* demo video, Solomon results.

### Results so far
See docs/RESULTS.md (generated by `python -m bench.report`; never typed by hand).

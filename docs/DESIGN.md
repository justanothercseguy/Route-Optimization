# Design

## Architecture

```
React + Leaflet (web/)  ──REST──▶  FastAPI (api/)  ──▶  PostgreSQL (Neon) / SQLite locally
                                        │ JSON in / JSON out (subprocess)
                                        ▼
                               C++17 solver CLI (solver/)
                                        ▲
     Benchmark harness (bench/) ────────┘   Road tools (roads/): OSM → graph → matrices
```

## Key decisions

1. **Solver is a standalone CLI, JSON in / JSON out.** No Python bindings to build on
   Windows; the solver is testable alone; the harness, API and tests share one interface.
   Cost: process start-up (~ms) and JSON parsing — negligible next to a 1–5 s solve.
2. **Dense distance/time matrices** (n×n doubles). O(1) lookups in the hot loop; 1000 stops
   = 8 MB per matrix. Beyond ~5,000 stops we would switch to sparse/on-demand distances.
3. **Asymmetric matrices are supported everywhere** (one-way streets, Amazon travel times):
   the segment summaries and 2-opt use directed distances.
4. **Hard constraints only** in search (infeasible moves are rejected). Simpler to reason
   about and explain; a penalty-based search (allow infeasible, penalise time warp) would
   explore more and is a stretch goal.
5. **Two validators** (C++ and Python) with no shared code.
6. **Seeded RNG everywhere**; iteration budgets give exact reproducibility.
8. **Traffic as time slots, not a black box.** Travel time depends on the departure time
   (one matrix per slot, IGP model, FIFO). This keeps the solver exact about arrival times
   and lets the same validator check every plan. Rejected alternative: one "rush-hour"
   matrix for the whole day, which makes off-peak plans needlessly pessimistic.
9. **No paid map APIs.** Roads and locality names from OpenStreetMap, geocoding from
   Nominatim (cached), traffic from a road-class profile + learned driver times; live
   traffic (TomTom/HERE free tier) is an optional plug-in, off by default.
10. **Learning is bounded.** Learned speed ratios are clamped to [0.5, 5] and averaged
    (EMA 0.3) so one strange trip cannot wreck the map.
7. **Re-optimisation** (`initial+ls`): keep existing routes, drop cancelled stops, insert new
   ones with regret insertion, then local search — routes change as little as possible,
   which matters for drivers already on the road.
8. **Deployment on free tiers** (Vercel + Render + Neon) instead of AWS — see DEPLOY.md.

## Data formats

Instance JSON (`solver` input):
```json
{
  "name": "C101", "num_vehicles": 25, "capacity": 200,
  "distance": "euclidean | haversine", "rounding": "none | round | trunc1",
  "nodes": [ {"id": "0", "x": 40, "y": 50, "demand": 0, "ready": 0, "due": 1236, "service": 0}, ... ],
  "distance_matrix": [[...]], "time_matrix": [[...]]   // optional
}
```
Node 0 is the depot. Geo nodes may use `lat`/`lon` instead of `x`/`y`.

Solution JSON (`solver` output): `routes` (node indices), `route_ids`, `route_details`
(arrival/start time and load per stop), `distance`, `vehicles`, `feasible`, `errors`,
`runtime_ms`, `seed`, `history` (time, best distance) for quality-vs-time charts.

"""Compare our optimised routes with the sequences Amazon drivers actually drove.

    python -m bench.evaluate_amazon --routes 100 --score High --time 2
    python -m bench.evaluate_amazon --data data/amazon      # use local copies of the JSON files
    python -m bench.evaluate_amazon --simple                # old mode: shortest tour only

Realistic mode (default) uses Amazon's package data: per-stop service times, delivery
time windows and package volumes vs the van's capacity (see parsers/amazon_lastmile.py).
Both the driver's order and ours are scored the same way, on the same travel-time matrix:
travel time, total route time (travel + service + waiting), and lateness (stops served
after their window closes, and by how much).

What is compared, per route. Both planners get ONLY what the app gets for any business:
the stops, the station, time windows, service times, volumes vs van capacity and Amazon's
travel-time matrix. Neither ever sees the driver's order (no seeding, no "copy the driver").
  - our system: the same solver the app uses (savings + local search + ruin and recreate),
    from scratch, one search thread (OR-Tools is single-threaded, so both get the same CPU);
  - Google OR-Tools: from scratch, same rules, same time limit (api/ortools_baseline.py);
  - the driver: the sequence Amazon's driver actually drove.
If the packages' total volume is over the van capacity (box sizes can over-count), capacity
is not enforced for that route, for both planners. If no route can be on time for every
window, each planner retries with every window's end moved later by the same step (15, 30,
60, 120 min ...) until all stops fit: a rule that uses no information about the driver.
All three orders are then driven the same way (soft windows: early = wait, late = served
and counted). Lateness is always measured against the ORIGINAL windows.

Honest caveats: the travel-time matrix is Amazon's estimate, not what drivers really
experienced; drivers also optimise for parking, building access, safety and local
knowledge that no matrix captures. "Shorter on paper" is not automatically better.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import hashlib
import json
from pathlib import Path

from bench import vrp_io
from bench.parsers.amazon_lastmile import (_open, actual_route, build_instance, iter_travel_times,
                                           load_json)

RESULTS = vrp_io.REPO_ROOT / "results"
EPS = 1e-6


def simulate(inst: dict, route: list[int]) -> dict:
    """Drive the route with soft windows: arriving early = wait, arriving late = serve
    anyway and record the lateness. Returns travel time, finish time and lateness stats."""
    nodes, tm = inst["nodes"], inst["time_matrix"]
    t, prev, travel, load = 0.0, 0, 0.0, 0.0
    late_stops, lateness, max_late = 0, 0.0, 0.0
    starts = {}
    for c in route:
        travel += tm[prev][c]
        arrive = t + (nodes[prev]["service"] if prev else 0.0) + tm[prev][c]
        start = max(arrive, nodes[c]["ready"])
        late = start - nodes[c]["due"]
        if late > EPS:
            late_stops += 1
            lateness += late
            max_late = max(max_late, late)
        starts[c] = start
        load += nodes[c]["demand"]
        t, prev = start, c
    travel += tm[prev][0]
    finish = t + nodes[prev]["service"] + tm[prev][0]
    return {"travel": travel, "finish": finish, "late_stops": late_stops, "lateness": lateness,
            "max_late": max_late, "load": load, "starts": starts}


RELAX_MIN = [0, 15, 30, 60, 120, 240, 480, None]  # None: no deadlines at all


def _relaxed(inst: dict, minutes) -> dict:
    out = copy.deepcopy(inst)
    for c, n in enumerate(out["nodes"]):
        if c:
            n["due"] = 1e18 if minutes is None else n["due"] + 60 * minutes  # Amazon times are seconds
    return out


STARTS = 1  # one search thread: the same CPU budget OR-Tools gets (it is single-threaded)


def split_of(route_id: str) -> str:
    """Fixed split decided by a hash of the route id, not by results: about 1 in 4 routes is
    used to tune the solver, the rest are held out and only used for the final number."""
    return "tune" if int(hashlib.sha1(route_id.encode()).hexdigest(), 16) % 4 == 0 else "holdout"


def plan_from_scratch(inst: dict, planner: str, tl: float, algo: str = "savings+ls+rr") -> dict:
    """One planner's route for the whole stop list, knowing nothing about the driver.
    Returns {"route", "relaxed_min", "runtime_ms"}."""
    from api import ortools_baseline
    runtime = 0.0
    for minutes in RELAX_MIN:
        x = _relaxed(inst, minutes) if minutes else inst
        if planner == "ortools":
            res = ortools_baseline.solve(dict(x, num_vehicles=1, multi_trip=False), tl)
        else:
            res = vrp_io.solve_best(x, algo, tl, seed=1, starts=STARTS)
        runtime += res["runtime_ms"]
        if res["routes"] and len(res["routes"]) == 1 and not res["unassigned"] and vrp_io.validate(x, res["routes"])[0]:
            return {"route": res["routes"][0], "relaxed_min": minutes, "runtime_ms": runtime}
    raise RuntimeError(f"{inst['name']}: {planner} found no route even without deadlines")


def plan_against_driver(inst: dict, driver: list[int], algo: str, tl: float, with_ortools: bool = False) -> dict:
    """Our system's route (and optionally OR-Tools') next to the driver's, all simulated the
    same way. The driver's order is only scored, never given to a planner. Also used by the
    web app (api/amazon.py)."""
    assert vrp_io.validate(dict(inst, capacity=1e18, nodes=[dict(n, due=1e18) for n in inst["nodes"]]),
                           [driver])[0], "driver sequence must visit every stop once"
    d = simulate(inst, driver)
    total = sum(n["demand"] for n in inst["nodes"][1:])
    cap_relaxed = total > inst["capacity"]
    solve_inst = dict(inst, capacity=1e18) if cap_relaxed else inst
    ours = plan_from_scratch(solve_inst, "ours", tl, algo)
    out = {"route": ours["route"], "driver": d, "ours": simulate(inst, ours["route"]),
           "ours_relaxed_min": ours["relaxed_min"], "mode": "on-time" if ours["relaxed_min"] == 0 else "deadlines-relaxed",
           "capacity_relaxed": cap_relaxed, "runtime_ms": ours["runtime_ms"]}
    if with_ortools:
        ot = plan_from_scratch(solve_inst, "ortools", tl)
        out.update(ortools_route=ot["route"], ortools=simulate(inst, ot["route"]),
                   ortools_relaxed_min=ot["relaxed_min"], ortools_runtime_ms=ot["runtime_ms"])
    return out


def evaluate_case(route_id, r, inst, driver, algo, tl) -> dict:
    res = plan_against_driver(inst, driver, algo, tl, with_ortools=True)
    d, o, g = res["driver"], res["ours"], res["ortools"]
    pct = lambda base, x: round(100 * (base - x) / base, 3)  # noqa: E731 - positive = shorter than base
    return {
        "route_id": route_id, "station": r.get("station_code"), "route_score": r.get("route_score"),
        "split": split_of(route_id), "stops": len(inst["nodes"]) - 1, "stops_with_window": inst["stops_with_window"],
        "capacity_relaxed": res["capacity_relaxed"],
        "ours_relaxed_min": res["ours_relaxed_min"], "ortools_relaxed_min": res["ortools_relaxed_min"],
        "driver_travel_s": round(d["travel"], 1), "ours_travel_s": round(o["travel"], 1),
        "ortools_travel_s": round(g["travel"], 1),
        "ours_vs_driver_pct": pct(d["travel"], o["travel"]), "ortools_vs_driver_pct": pct(d["travel"], g["travel"]),
        "ours_vs_ortools_pct": pct(g["travel"], o["travel"]),
        "driver_total_s": round(d["finish"], 1), "ours_total_s": round(o["finish"], 1),
        "ortools_total_s": round(g["finish"], 1),
        "driver_late_stops": d["late_stops"], "ours_late_stops": o["late_stops"], "ortools_late_stops": g["late_stops"],
        "driver_lateness_s": round(d["lateness"], 1), "ours_lateness_s": round(o["lateness"], 1),
        "ortools_lateness_s": round(g["lateness"], 1),
        "ours_runtime_ms": round(res["runtime_ms"], 1), "ortools_runtime_ms": round(res["ortools_runtime_ms"], 1),
    }


def load_cases(a, data_dir):
    """Yield (route_id, route_info, instance, driver_sequence). With --cache, the instances
    are saved once (streaming the 3 GB travel-time file takes a while) and re-read later."""
    cache = Path(a.cache) if a.cache else None
    if cache and (cache / "index.json").exists():
        for route_id, r in json.loads((cache / "index.json").read_text()).items():
            case = json.loads((cache / f"{route_id}.json").read_text())
            yield route_id, r, case["instance"], case["driver"]
        return
    print("loading route_data.json and actual_sequences.json ...")
    routes = load_json("route_data.json", data_dir)
    actual = load_json("actual_sequences.json", data_dir)
    packages = {}
    if not a.simple:
        print("loading package_data.json (375 MB) ...")
        with _open("package_data.json", data_dir) as f:
            packages = json.load(f)  # json.load accepts the NaN values in this file
    print("streaming travel_times.json ...")
    index, n = {}, 0
    for route_id, matrix in iter_travel_times(data_dir):
        r = routes.get(route_id)
        if r is None or route_id not in actual:
            continue
        if a.score != "all" and r.get("route_score") != a.score:
            continue
        inst, order = build_instance(route_id, r, matrix, packages.get(route_id) if packages else None)
        driver = actual_route(actual[route_id]["actual"], order)
        info = {"station_code": r.get("station_code"), "route_score": r.get("route_score")}
        if cache:
            cache.mkdir(parents=True, exist_ok=True)
            (cache / f"{route_id}.json").write_text(json.dumps({"instance": inst, "driver": driver}))
            index[route_id] = info
            (cache / "index.json").write_text(json.dumps(index))
        yield route_id, info, inst, driver
        n += 1
        if n >= a.routes:
            return


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--routes", type=int, default=100, help="number of routes (K)")
    p.add_argument("--score", default="High", help="High, Medium, Low or all")
    p.add_argument("--time", type=float, default=2.0)
    p.add_argument("--algo", default="savings+ls+rr")
    p.add_argument("--data", default=None, help="folder with the JSON files (default: download from S3)")
    p.add_argument("--cache", default=None, help="folder to save the routes in once and re-read them from")
    p.add_argument("--split", default="all", choices=["all", "tune", "holdout"])
    p.add_argument("--simple", action="store_true", help="ignore windows/service/capacity (shortest tour)")
    p.add_argument("--no-save", action="store_true", help="print only (for tuning runs)")
    a = p.parse_args(argv)
    data_dir = Path(a.data) if a.data else None
    rows = []
    for route_id, r, inst, driver in load_cases(a, data_dir):
        if a.split != "all" and split_of(route_id) != a.split:
            continue
        row = evaluate_case(route_id, r, inst, driver, a.algo, a.time)
        rows.append(row)
        print(f"  {len(rows):>4} {route_id[:20]:<20} stops={row['stops']:>3} travel driver {row['driver_travel_s']:6.0f}s "
              f"ours {row['ours_travel_s']:6.0f}s ortools {row['ortools_travel_s']:6.0f}s | late "
              f"{row['driver_late_stops']}/{row['ours_late_stops']}/{row['ortools_late_stops']}", flush=True)
    mean = lambda k: sum(r[k] for r in rows) / len(rows)  # noqa: E731
    out = None
    if not a.no_save:
        RESULTS.mkdir(exist_ok=True)
        tag = "amazon_simple" if a.simple else "amazon_system"
        out = RESULTS / f"{tag}_{a.split}_{a.algo.replace('+', '-')}_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
        with out.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    print(f"\n{len(rows)} routes ({a.split}): travel time vs driver: ours {mean('ours_vs_driver_pct'):+.2f}%, "
          f"OR-Tools {mean('ortools_vs_driver_pct'):+.2f}%; ours vs OR-Tools {mean('ours_vs_ortools_pct'):+.2f}%; "
          f"late stops driver/ours/OR-Tools {sum(r['driver_late_stops'] for r in rows)}/"
          f"{sum(r['ours_late_stops'] for r in rows)}/{sum(r['ortools_late_stops'] for r in rows)}  -> {out}")


if __name__ == "__main__":
    main()

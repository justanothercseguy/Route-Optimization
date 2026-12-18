"""Compare our optimised routes with the sequences Amazon drivers actually drove.

    python -m bench.evaluate_amazon --routes 100 --score High --time 2
    python -m bench.evaluate_amazon --data data/amazon      # use local copies of the JSON files
    python -m bench.evaluate_amazon --simple                # old mode: shortest tour only

Realistic mode (default) uses Amazon's package data: per-stop service times, delivery
time windows and package volumes vs the van's capacity (see parsers/amazon_lastmile.py).
Both the driver's order and ours are scored the same way, on the same travel-time matrix:
travel time, total route time (travel + service + waiting), and lateness (stops served
after their window closes, and by how much).

How our route is produced, per route:
  1. If the packages' total volume exceeds the van capacity (the measured box sizes
     can over-count), capacity is not enforced for that route — recorded in the CSV.
  2. Solve with HARD time windows: from scratch (savings+ls+sa) and, if the driver's own
     order is on time, also starting from the driver's order. Keep the shortest on-time one.
  3. If no on-time route is found (typically because the driver was late too), solve with
     each window's end moved to max(window end, the time the driver got there), starting
     from the driver's order: "never later than the driver at any stop".
Lateness is always measured against the ORIGINAL windows.

Honest caveats: the travel-time matrix is Amazon's estimate, not what drivers really
experienced; drivers also optimise for parking, building access, safety and local
knowledge that no matrix captures. "Shorter on paper" is not automatically better.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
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


def best_on_time(inst: dict, driver: list[int], driver_on_time: bool, algo: str, tl: float) -> dict | None:
    cands = [vrp_io.solve(inst, algo, tl, seed=1)]
    if driver_on_time:
        cands.append(vrp_io.solve(inst, "initial+ls+sa", tl, seed=1, initial={"routes": [driver]}))
    ok = [c for c in cands if c["feasible"] and c["vehicles"] == 1]
    return min(ok, key=lambda c: c["distance"]) if ok else None


def plan_against_driver(inst: dict, driver: list[int], algo: str, tl: float) -> dict:
    """Our route for an Amazon instance (steps 1 to 3 above) next to the driver's, both
    simulated the same way. Also used by the web app (api/amazon.py)."""
    assert vrp_io.validate(dict(inst, capacity=1e18, nodes=[dict(n, due=1e18) for n in inst["nodes"]]),
                           [driver])[0], "driver sequence must visit every stop once"
    d = simulate(inst, driver)
    solve_inst = copy.deepcopy(inst)
    cap_relaxed = d["load"] > inst["capacity"]
    if cap_relaxed:
        solve_inst["capacity"] = 1e18
    mode = "on-time"
    res = best_on_time(solve_inst, driver, d["late_stops"] == 0, algo, tl)
    if res is None:
        mode = "never-later-than-driver"
        for c, n in enumerate(solve_inst["nodes"]):
            if c and c in d["starts"]:
                n["due"] = max(n["due"], d["starts"][c])
        res = vrp_io.solve(solve_inst, "initial+ls+sa", tl, seed=1, initial={"routes": [driver]})
    ours_route = res["routes"][0] if res["routes"] else []
    assert vrp_io.validate(solve_inst, res["routes"])[0], f"{inst['name']}: our route failed validation"
    return {"route": ours_route, "driver": d, "ours": simulate(inst, ours_route), "mode": mode,
            "capacity_relaxed": cap_relaxed, "runtime_ms": res["runtime_ms"]}


def evaluate_route(route_id, r, matrix, actual, packages, algo, tl) -> dict:
    inst, order = build_instance(route_id, r, matrix, packages)
    res = plan_against_driver(inst, actual_route(actual[route_id]["actual"], order), algo, tl)
    d, o = res["driver"], res["ours"]
    return {
        "route_id": route_id, "station": r.get("station_code"), "route_score": r.get("route_score"),
        "stops": len(order) - 1, "stops_with_window": inst["stops_with_window"],
        "mode": res["mode"], "capacity_relaxed": res["capacity_relaxed"],
        "driver_travel_s": round(d["travel"], 1), "ours_travel_s": round(o["travel"], 1),
        "improvement_pct": round(100 * (d["travel"] - o["travel"]) / d["travel"], 3),
        "driver_total_s": round(d["finish"], 1), "ours_total_s": round(o["finish"], 1),
        "total_time_improvement_pct": round(100 * (d["finish"] - o["finish"]) / d["finish"], 3),
        "driver_late_stops": d["late_stops"], "ours_late_stops": o["late_stops"],
        "driver_lateness_s": round(d["lateness"], 1), "ours_lateness_s": round(o["lateness"], 1),
        "runtime_ms": round(res["runtime_ms"], 1),
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--routes", type=int, default=100, help="number of routes (K)")
    p.add_argument("--score", default="High", help="High, Medium, Low or all")
    p.add_argument("--time", type=float, default=2.0)
    p.add_argument("--algo", default="savings+ls+sa")
    p.add_argument("--data", default=None, help="folder with the JSON files (default: download from S3)")
    p.add_argument("--simple", action="store_true", help="ignore windows/service/capacity (shortest tour)")
    a = p.parse_args(argv)
    data_dir = Path(a.data) if a.data else None

    print("loading route_data.json and actual_sequences.json ...")
    routes = load_json("route_data.json", data_dir)
    actual = load_json("actual_sequences.json", data_dir)
    packages = None
    if not a.simple:
        print("loading package_data.json (375 MB) ...")
        with _open("package_data.json", data_dir) as f:
            packages = json.load(f)  # json.load accepts the NaN values in this file
    rows = []
    print("streaming travel_times.json ...")
    for route_id, matrix in iter_travel_times(data_dir):
        r = routes.get(route_id)
        if r is None or route_id not in actual:
            continue
        if a.score != "all" and r.get("route_score") != a.score:
            continue
        row = evaluate_route(route_id, r, matrix, actual, packages.get(route_id) if packages else None,
                             a.algo, a.time) if packages is not None else None
        if row is None:  # simple mode
            row = evaluate_route(route_id, r, matrix, actual, None, a.algo, a.time)
        rows.append(row)
        print(f"  {len(rows):>4} {route_id[:20]:<20} stops={row['stops']:>3} tw={row['stops_with_window']:>3} "
              f"travel {row['driver_travel_s']:7.0f}s -> {row['ours_travel_s']:7.0f}s ({row['improvement_pct']:+.2f}%) "
              f"late {row['driver_late_stops']}->{row['ours_late_stops']} [{row['mode']}]", flush=True)
        if len(rows) >= a.routes:
            break
    RESULTS.mkdir(exist_ok=True)
    tag = "amazon_simple" if a.simple else "amazon"
    out = RESULTS / f"{tag}_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    imp = [r["improvement_pct"] for r in rows]
    print(f"\n{len(rows)} routes: mean travel-time improvement {sum(imp) / len(imp):.2f}%  -> {out}")


if __name__ == "__main__":
    main()

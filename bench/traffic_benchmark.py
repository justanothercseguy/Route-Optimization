"""Does planning with traffic matter? Static plan vs traffic-aware plan.

    python -m bench.traffic_benchmark --seeds 10 --orders 60

Set-up (SIMULATED): a synthetic city grid (~6 x 6 km, 150 m blocks) with main roads every
6th street, secondary roads every 3rd, local streets elsewhere. The "true" travel times
follow the time-of-day profile in roads/traffic_profile.py (morning / evening rush).
For each seed and each start time we plan the same orders twice:
  static         solver believes roads are always free-flowing (traffic ignored)
  traffic-aware  solver uses the time-dependent travel times
and then *drive both plans through the true traffic* (soft simulation: late deliveries
are made late and counted). Caveat: here the truth IS the profile, so this measures how
much the method helps when the traffic model is right — real gains depend on how good
the profile / learned speeds are for your city.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import random
import tempfile
from pathlib import Path

from bench import vrp_io

RESULTS = vrp_io.REPO_ROOT / "results"


def synthetic_city(path: Path, W: int = 40, step_deg: float = 0.00135) -> list[list[float]]:
    lat0, lon0 = 26.82, 75.77
    nodes = [[lat0 + r * step_deg, lon0 + c * step_deg] for r in range(W) for c in range(W)]

    def cls(line: int) -> str:
        return "major" if line % 6 == 0 else "secondary" if line % 3 == 0 else "local"

    edges = []
    for r in range(W):
        for c in range(W):
            u = r * W + c
            if c + 1 < W:
                d = vrp_io.haversine_m(*nodes[u], *nodes[u + 1])
                # local streets are a bit slower/winding: weight = length x 1.15
                k = cls(r)
                w = d * (1.0 if k != "local" else 1.15)
                edges += [[u, u + 1, w, k], [u + 1, u, w, k]]
            if r + 1 < W:
                d = vrp_io.haversine_m(*nodes[u], *nodes[u + W])
                k = cls(c)
                w = d * (1.0 if k != "local" else 1.15)
                edges += [[u, u + W, w, k], [u + W, u, w, k]]
    path.write_text(json.dumps({"nodes": nodes, "edges": edges}))
    return nodes


def drive(inst_true: dict, routes: list[list[int]]) -> dict:
    """Soft simulation through the true (time-dependent) traffic."""
    nodes = inst_true["nodes"]
    arrive = vrp_io.make_arrive(inst_true, inst_true["time_matrix"])
    dist = inst_true["distance_matrix"]
    late = 0
    lateness = finish_sum = km = drive_min = wait_min = 0.0
    for r in routes:
        if not r:
            continue
        t, prev = nodes[0]["ready"], 0
        for c in r:
            svc = 0.0 if prev == 0 else nodes[prev]["service"]
            arr = arrive(prev, c, t + svc)
            drive_min += arr - (t + svc)
            start = max(arr, nodes[c]["ready"])
            wait_min += start - arr
            if start > nodes[c]["due"] + 1e-6:
                late += 1
                lateness += start - nodes[c]["due"]
            km += dist[prev][c] / 1000
            t, prev = start, c
        back = arrive(prev, 0, t + nodes[prev]["service"])
        drive_min += back - (t + nodes[prev]["service"])
        km += dist[prev][0] / 1000
        finish_sum += back - nodes[0]["ready"]
    # driver_hours = depot-open to depot-return summed over scooters (includes waiting for windows);
    # drive_hours = time actually moving through traffic; wait_hours = idle time before windows open.
    return {"late_stops": late, "lateness_min": lateness, "driver_hours": finish_sum / 60,
            "drive_hours": drive_min / 60, "wait_hours": wait_min / 60,
            "scooters_used": sum(1 for r in routes if r), "km": km}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seeds", type=int, default=10)
    p.add_argument("--orders", type=int, default=60)
    p.add_argument("--vehicles", type=int, default=5)
    p.add_argument("--time", type=float, default=2.0)
    p.add_argument("--starts", default="08:00,16:30,11:30")
    a = p.parse_args(argv)

    tmp = Path(tempfile.mkdtemp())
    nodes = synthetic_city(tmp / "graph.json")
    os.environ["ROAD_GRAPH"] = str(tmp / "graph.json")
    from api.plan import PlanRequest, build_instance, to_min  # after ROAD_GRAPH is set

    rows = []
    for start in a.starts.split(","):
        for seed in range(1, a.seeds + 1):
            rng = random.Random(seed)
            depot = nodes[len(nodes) // 2 + 20]
            orders = []
            s0 = to_min(start)
            for i in range(a.orders):
                lat, lon = rng.choice(nodes)
                ws = s0 + rng.choice([30, 60, 90, 120, 150])
                orders.append({"id": f"o{i}", "lat": lat, "lon": lon, "demand": 1,
                               "window_start": f"{ws // 60:02d}:{ws % 60:02d}",
                               "window_end": f"{(ws + 60) // 60:02d}:{(ws + 60) % 60:02d}", "service_min": 3})
            end = s0 + 6 * 60
            base = {"name": f"traffic-{start}-{seed}", "depot": {"lat": depot[0], "lon": depot[1]},
                    "orders": orders, "vehicles": a.vehicles, "capacity": 25, "speed_kmh": 22,
                    "day_start": start, "day_end": f"{end // 60:02d}:{end % 60:02d}",
                    "time_limit": a.time, "seed": seed, "multi_trip": False}
            truth = build_instance(PlanRequest(**base, traffic_aware=True))
            for mode, aware in (("static", False), ("traffic-aware", True)):
                inst = build_instance(PlanRequest(**base, traffic_aware=aware))
                sol = vrp_io.solve(inst, "savings+ls+sa", a.time, seed)
                res = drive(truth, sol["routes"])
                rows.append({"start": start, "seed": seed, "mode": mode, "orders": a.orders,
                             "planned_feasible": sol["feasible"], "vehicles": sol["vehicles"],
                             "km": round(res["km"], 3), "late_stops": res["late_stops"],
                             "lateness_min": round(res["lateness_min"], 1),
                             "scooters_used": res["scooters_used"],
                             "drive_hours": round(res["drive_hours"], 3),
                             "wait_hours": round(res["wait_hours"], 3),
                             "driver_hours": round(res["driver_hours"], 3)})
                print(f"{start} seed {seed:>2} {mode:<14} km={res['km']:7.2f} late={res['late_stops']:>3} "
                      f"lateness={res['lateness_min']:7.1f} min  drive-h={res['drive_hours']:.2f} "
                      f"wait-h={res['wait_hours']:.2f} scooters={res['scooters_used']}", flush=True)
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"traffic_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"-> {out}")


if __name__ == "__main__":
    main()

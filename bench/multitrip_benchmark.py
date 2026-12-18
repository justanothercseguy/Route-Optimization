"""How much do second and third trips help a small fleet? Single-trip vs multi-trip.

    python -m bench.multitrip_benchmark --vehicles 4 --time 5

SIMULATED orders scattered over ~6 x 6 km around a depot; straight-line distance x 1.3,
20 km/h, 2 minutes per door, 25 parcels per scooter, shift 09:00-20:00, 10 minutes to reload.
Two kinds of day: "anytime" (no time windows) and "slots" (each order in a 2-hour slot).
Every answer is re-checked by the independent Python validator.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import random
from concurrent.futures import ThreadPoolExecutor

from bench import vrp_io


def instance(n: int, seed: int, slots: bool, vehicles: int, multi: bool) -> dict:
    rng = random.Random(seed)
    horizon = 11 * 60
    nodes = [{"id": "0", "lat": 26.853, "lon": 75.805, "demand": 0, "ready": 0, "due": horizon, "service": 0}]
    for i in range(1, n + 1):
        ready = 120 * rng.randrange(5) if slots else 0
        nodes.append({"id": str(i), "lat": 26.853 + rng.uniform(-.027, .027), "lon": 75.805 + rng.uniform(-.03, .03),
                      "demand": 1, "ready": ready, "due": ready + 120 if slots else horizon, "service": 2})
    inst = {"name": f"multi-{n}-{seed}", "nodes": nodes, "num_vehicles": vehicles, "capacity": 25,
            "distance": "haversine"}
    dist = [[d * 1.3 for d in row] for row in vrp_io.distance_matrix(inst)]
    per_min = 20_000 / 60
    inst |= {"distance_matrix": dist, "time_matrix": [[d / per_min for d in row] for row in dist]}
    if multi:
        inst |= {"multi_trip": True, "reload_time": 10}
    return inst


def run(job) -> dict:
    n, seed, slots, multi, a = job
    inst = instance(n, seed, slots, a.vehicles, multi)
    sol = vrp_io.solve(inst, "savings+ls+sa", a.time, seed)
    _, errors, dist = vrp_io.validate(inst, sol["routes"])
    bad = [e for e in errors if not e.endswith("visited 0 times")]
    assert not bad and len(sol["routes"]) <= a.vehicles, bad
    delivered = n - len(sol["unassigned"])
    return {"day": "slots" if slots else "anytime", "orders": n, "seed": seed,
            "mode": "multi-trip" if multi else "single-trip", "vehicles": a.vehicles,
            "delivered": delivered, "delivered_pct": round(100 * delivered / n, 2),
            "trips": sum(1 + r.count(0) for r in sol["routes"]), "km": round(dist / 1000, 2),
            "km_per_delivery": round(dist / 1000 / max(1, delivered), 3), "runtime_ms": round(sol["runtime_ms"])}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sizes", default="60,200,500,1000")
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--vehicles", type=int, default=4)
    p.add_argument("--time", type=float, default=5)
    a = p.parse_args(argv)
    jobs = [(int(n), s, slots, multi, a) for n in a.sizes.split(",") for slots in (False, True)
            for multi in (False, True) for s in range(1, a.seeds + 1)]
    with ThreadPoolExecutor(max_workers=4) as pool:  # 4 solvers at once on an 8+ core laptop
        rows = list(pool.map(run, jobs))
    out = vrp_io.REPO_ROOT / "results" / f"multitrip_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"-> {out}")


if __name__ == "__main__":
    main()

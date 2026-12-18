"""Benchmark harness: run every algorithm on every instance and write a CSV.

Examples (from the repository root):
    python -m bench.run_benchmarks --suite standard --families solomon --time 5
    python -m bench.run_benchmarks --suite standard --families solomon --ortools --time 5
    python -m bench.run_benchmarks --suite scaling          # 50/100/500/1000 stops
    python -m bench.run_benchmarks --suite exact            # gap to Held–Karp, <= 15 stops
    python -m bench.run_benchmarks --suite quality-vs-time  # SA best distance over time

Every solution is re-validated in Python; an infeasible result is recorded as such
(never silently dropped). Results go to results/<suite>_<timestamp>.csv.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from pathlib import Path

from bench import vrp_io
from bench.generate import random_instance
from bench.instances import iter_instances

RESULTS = vrp_io.REPO_ROOT / "results"
DEFAULT_ALGOS = ["nn", "savings", "sweep", "cheapest", "regret3",
                 "savings+ls", "regret3+ls", "savings+ls+sa"]
FIELDS = ["suite", "instance", "family", "n", "algorithm", "seed", "time_limit", "distance",
          "vehicles", "feasible", "runtime_ms", "reference", "gap_pct"]


def gap(d: float, ref: float | None) -> float | None:
    return None if not ref else 100.0 * (d - ref) / ref


def record(rows, suite, inst, algo, seed, tl, res, ref):
    ok, errors, d = vrp_io.validate(inst, res["routes"])
    if res.get("feasible") is not None and res["feasible"] != ok:
        print(f"  !! C++ and Python validators disagree on {inst['name']} {algo}", file=sys.stderr)
    row = {
        "suite": suite, "instance": inst["name"], "family": inst.get("family", ""),
        "n": len(inst["nodes"]) - 1, "algorithm": algo, "seed": seed, "time_limit": tl,
        "distance": round(d, 4), "vehicles": len(res["routes"]), "feasible": ok,
        "runtime_ms": round(res["runtime_ms"], 2), "reference": ref,
        "gap_pct": None if not ok else (round(gap(d, ref), 4) if ref else None),
    }
    rows.append(row)
    print(f"  {inst['name']:<16} {algo:<16} seed={seed} dist={d:10.2f} veh={row['vehicles']:>3} "
          f"ok={ok} gap={row['gap_pct']} t={row['runtime_ms']:.0f}ms", flush=True)
    if not ok:
        print(f"     errors: {errors[:3]}", file=sys.stderr)


def suite_standard(args, rows):
    for inst, bks in iter_instances(args.families, limit=args.limit, name_filter=args.filter):
        for algo in args.algos:
            seeds = args.seeds if "sa" in algo else [1]  # constructions are deterministic
            for seed in seeds:
                res = vrp_io.solve(inst, algo, args.time, seed)
                record(rows, "standard", inst, algo, seed, args.time, res, bks)
        if args.ortools:
            from bench.baselines.ortools_solver import solve_ortools
            res = solve_ortools(inst, args.time)
            record(rows, "standard", inst, "ortools-gls", 0, args.time, res, bks)


def suite_scaling(args, rows):
    for n in args.sizes:
        inst = random_instance(n, seed=n, tw="medium", capacity=200)
        for algo in args.algos:
            res = vrp_io.solve(inst, algo, args.time, 1)
            record(rows, "scaling", inst, algo, 1, args.time, res, None)
        if args.ortools:
            from bench.baselines.ortools_solver import solve_ortools
            record(rows, "scaling", inst, "ortools-gls", 0, args.time, solve_ortools(inst, args.time), None)


def suite_exact(args, rows):
    """Single-vehicle TSP (no capacity / time windows) where Held–Karp is optimal."""
    for n in range(5, 16):
        for seed in range(1, args.exact_seeds + 1):
            inst = random_instance(n, seed=1000 * n + seed, tw="none", capacity=1e9, vehicles=1)
            inst["name"] = f"tsp-{n}-s{seed}"
            opt = vrp_io.exact_tsp(inst)
            mst = vrp_io.mst_bound(inst)
            rows.append({"suite": "exact", "instance": inst["name"], "family": "tsp", "n": n,
                         "algorithm": "held-karp", "seed": 0, "time_limit": None,
                         "distance": round(opt["length"], 4), "vehicles": 1, "feasible": True,
                         "runtime_ms": round(opt["runtime_ms"], 2), "reference": opt["length"],
                         "gap_pct": 0.0})
            rows.append({"suite": "exact", "instance": inst["name"], "family": "tsp", "n": n,
                         "algorithm": "mst-bound", "seed": 0, "time_limit": None,
                         "distance": round(mst, 4), "vehicles": 1, "feasible": True,
                         "runtime_ms": 0, "reference": opt["length"],
                         "gap_pct": round(gap(mst, opt["length"]), 4)})
            for algo in args.algos:
                res = vrp_io.solve(inst, algo, min(args.time, 1.0), seed)
                record(rows, "exact", inst, algo, seed, min(args.time, 1.0), res, opt["length"])


def suite_quality_vs_time(args, rows):
    """Run SA once per instance with a long limit and log the best-so-far curve."""
    out = []
    for inst, bks in iter_instances(args.families, limit=args.limit or 6, name_filter=args.filter):
        res = vrp_io.solve(inst, args.algos[0] if args.algos != DEFAULT_ALGOS else "savings+ls+sa",
                           args.time, 1)
        out.append({"instance": inst["name"], "bks": bks, "history": res["history"]})
        record(rows, "quality-vs-time", inst, res["algorithm"], 1, args.time, res, bks)
    path = RESULTS / f"quality_vs_time_{stamp()}.json"
    path.write_text(json.dumps(out))
    print(f"history written to {path}")


def stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--suite", default="standard",
                   choices=["standard", "scaling", "exact", "quality-vs-time"])
    p.add_argument("--families", default="solomon,cvrplib")
    p.add_argument("--algos", default=",".join(DEFAULT_ALGOS))
    p.add_argument("--time", type=float, default=5.0, help="time limit per run (s)")
    p.add_argument("--seeds", default="1", help="comma-separated seeds for randomised algorithms")
    p.add_argument("--sizes", default="50,100,500,1000")
    p.add_argument("--exact-seeds", type=int, default=3)
    p.add_argument("--limit", type=int, default=None, help="max instances")
    p.add_argument("--filter", default=None, help="only instances whose name contains this")
    p.add_argument("--ortools", action="store_true", help="also run the OR-Tools baseline")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    args.families = args.families.split(",")
    args.algos = args.algos.split(",")
    args.seeds = [int(s) for s in args.seeds.split(",")]
    args.sizes = [int(s) for s in args.sizes.split(",")]

    RESULTS.mkdir(exist_ok=True)
    rows: list[dict] = []
    {"standard": suite_standard, "scaling": suite_scaling, "exact": suite_exact,
     "quality-vs-time": suite_quality_vs_time}[args.suite](args, rows)
    if not rows:
        print("No instances found. Run `python -m bench.download_data` first (see README).")
        return 1
    out = Path(args.out) if args.out else RESULTS / f"{args.suite.replace('-', '_')}_{stamp()}.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"\nwrote {len(rows)} rows to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

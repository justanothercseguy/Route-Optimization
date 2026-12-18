"""Measure Dijkstra vs A* vs bidirectional Dijkstra on the Jaipur graph.

    python -m roads.bench_shortest_paths --queries 200
-> results/shortest_paths_<time>.csv  (distance must agree; compare runtime and
   nodes settled = how much of the graph each search had to explore)
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import random

from bench.vrp_io import REPO_ROOT
from roads.download_osm import OUT as DIR
from roads.road_matrix import shortest_path


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--queries", type=int, default=100)
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args(argv)
    g = json.loads((DIR / "graph.json").read_text())
    rng = random.Random(a.seed)
    rows = []
    for q in range(a.queries):
        s, t = rng.sample(g["nodes"], 2)
        res = {m: shortest_path(DIR / "graph.json", s, t, m) for m in ("dijkstra", "astar", "bidir")}
        base = res["dijkstra"]["distance"]
        for m, r in res.items():
            rows.append({"query": q, "method": m, "distance_m": r["distance"], "settled": r["settled"],
                         "runtime_ms": r["runtime_ms"], "agrees": abs(r["distance"] - base) < 1e-6})
    out = REPO_ROOT / "results" / f"shortest_paths_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for m in ("dijkstra", "astar", "bidir"):
        sub = [r for r in rows if r["method"] == m]
        print(f"{m:>9}: mean settled {sum(r['settled'] for r in sub) / len(sub):9.0f}  "
              f"mean ms {sum(r['runtime_ms'] for r in sub) / len(sub):7.2f}  "
              f"all agree: {all(r['agrees'] for r in sub)}")
    print(f"-> {out}")


if __name__ == "__main__":
    main()

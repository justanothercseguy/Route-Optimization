"""Glue between Python and the C++ solver.

The solver is a standalone executable that reads an instance as JSON and writes a
solution as JSON. Python calls it as a subprocess. This module also contains a
small *independent* Python validator, used as a cross-check of the C++ one in tests.
"""
from __future__ import annotations

import json
import math
import os
import platform
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


def find_solver() -> Path:
    """Locate the vrp_solver executable (env var VRP_SOLVER wins)."""
    if os.environ.get("VRP_SOLVER"):
        return Path(os.environ["VRP_SOLVER"])
    exe = "vrp_solver.exe" if platform.system() == "Windows" else "vrp_solver"
    for cand in [
        REPO_ROOT / "solver" / "build" / exe,
        REPO_ROOT / "solver" / "build" / "Release" / exe,
        REPO_ROOT / "solver" / "build" / "Debug" / exe,
    ]:
        if cand.exists():
            return cand
    raise FileNotFoundError(
        "vrp_solver not found. Build it first:  cmake -S solver -B solver/build && "
        "cmake --build solver/build --config Release   (or set VRP_SOLVER)"
    )


def _run(args: list[str], stdin: str | None = None, timeout: float | None = None) -> dict[str, Any]:
    proc = subprocess.run(
        [str(find_solver()), *args], input=stdin, capture_output=True, text=True, timeout=timeout
    )
    if proc.returncode not in (0, 1):  # 1 = validate found an infeasible solution
        raise RuntimeError(f"solver failed ({proc.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def solve(instance: dict, algo: str = "savings+ls+sa", time_limit: float = 5.0, seed: int = 1,
          initial: dict | None = None, iterations: int | None = None) -> dict:
    """Run the C++ solver on an instance dict and return its solution dict."""
    return solve_variants(instance, [{}], algo, time_limit, seed, initial, iterations)[0]


def solve_variants(instance: dict, variants: list[dict], algo: str = "savings+ls+sa", time_limit: float = 5.0,
                   seed: int = 1, initial: dict | None = None, iterations: int | None = None,
                   workers: int = 4) -> list[dict]:
    """Solve the same instance several times, each with what-if flags such as
    {"vehicles": 5}, {"capacity": 30} or {"extend-shift": 60}. The instance is written to
    disk once (a 1000-stop instance is tens of MB of matrices) and the runs go in parallel."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "instance.json"
        path.write_text(json.dumps(instance), encoding="utf-8")
        args = ["solve", "--instance", str(path), "--algo", algo, "--time", str(time_limit)]
        if iterations:
            args += ["--iters", str(iterations)]
        if initial is not None:
            start = Path(tmp) / "initial.json"
            start.write_text(json.dumps(initial), encoding="utf-8")
            args += ["--initial", str(start)]

        def run(flags: dict) -> dict:
            extra = [x for k, v in ({"seed": seed} | flags).items() for x in (f"--{k}", str(v))]
            return _run(args + extra, timeout=time_limit * 3 + 60)

        if len(variants) == 1:
            return [run(variants[0])]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(run, variants))


def solve_best(instance: dict, algo: str, time_limit: float, seed: int = 1, initial: dict | None = None,
               starts: int | None = None) -> dict:
    """Multi-start: the same search from several random seeds side by side, and the best one wins.

    Simulated annealing can end in a poor valley on an unlucky seed. Independent runs use the
    other CPU cores, so the waiting time stays the same. Best = fewest orders left out, then
    shortest. Without annealing every seed gives the same answer, so one run is enough."""
    if not {"sa", "rr"} & set(algo.split("+")):
        return solve(instance, algo, time_limit, seed, initial)
    n = starts or max(1, min(8, (os.cpu_count() or 1) // 2))
    sols = solve_variants(instance, [{"seed": seed + i} for i in range(n)], algo, time_limit, initial=initial, workers=n)
    return min(sols, key=lambda s: (not s["feasible"], len(s["unassigned"]), s["distance"]))


def exact_tsp(instance: dict, method: str = "heldkarp") -> dict:
    return _run(["exact", "--instance", "-", "--method", method], stdin=json.dumps(instance))


def mst_bound(instance: dict) -> float:
    return _run(["bound", "--instance", "-"], stdin=json.dumps(instance))["mst_lower_bound"]


# ---------------------------------------------------------------------------
# Independent Python validator (same rules as solver/src/validator.cpp).
# ---------------------------------------------------------------------------

def distance_matrix(instance: dict) -> list[list[float]]:
    if "distance_matrix" in instance:
        return instance["distance_matrix"]
    nodes = instance["nodes"]
    rounding = instance.get("rounding", "none")
    geo = instance.get("distance") == "haversine"
    out = []
    for a in nodes:
        row = []
        for b in nodes:
            if geo:
                d = haversine_m(a["lat"], a["lon"], b["lat"], b["lon"])
            else:
                d = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
            if rounding == "round":
                d = float(round(d))
            elif rounding == "trunc1":
                d = math.floor(d * 10) / 10
            row.append(d)
        out.append(row)
    return out


def time_matrix(instance: dict, dist: list[list[float]]) -> list[list[float]]:
    if "time_matrix" in instance:
        return instance["time_matrix"]
    speed = instance.get("speed", 1.0)
    return [[d / speed for d in row] for row in dist]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def make_arrive(instance: dict, tm: list[list[float]]):
    """arrive(i, j, depart) with optional traffic time slots (same IGP model as the C++
    solver: constant speed inside a slot, FIFO across slot boundaries)."""
    slots = instance.get("time_slots")
    if not slots:
        return lambda i, j, t: t + tm[i][j]
    starts = [s["start"] for s in slots]
    mats = [s["time_matrix"] for s in slots]

    def arrive(i, j, t):
        if i == j:
            return t
        s = max(0, sum(1 for st in starts if st <= t) - 1)
        done = 0.0
        while True:
            T = mats[s][i][j]
            if T <= 0:
                return t
            need = (1.0 - done) * T
            if s + 1 >= len(starts) or t + need <= starts[s + 1]:
                return t + need
            done += (starts[s + 1] - t) / T
            t = starts[s + 1]
            s += 1
    return arrive


def validate(instance: dict, routes: list[list[int]], eps: float = 1e-6) -> tuple[bool, list[str], float]:
    """Return (ok, errors, total_distance)."""
    nodes = instance["nodes"]
    n = len(nodes)
    dist = distance_matrix(instance)
    tm = time_matrix(instance, dist)
    arrive = make_arrive(instance, tm)
    cap = instance.get("capacity", float("inf"))
    errors: list[str] = []
    seen = [0] * n
    total = 0.0
    used = 0
    for ri, r in enumerate(routes):
        if not r:
            continue
        used += 1
        t = nodes[0].get("ready", 0.0)
        load = 0.0
        prev = 0
        leave_after = 0.0  # time spent at prev before driving on
        heaviest = 0.0
        for k, c in enumerate(r):
            if c == 0 and instance.get("multi_trip") and 0 < k < len(r) - 1:  # reload at the depot
                t = arrive(prev, 0, t + leave_after)
                total += dist[prev][0]
                heaviest, load = max(heaviest, load), 0.0
                leave_after, prev = instance.get("reload_time", 0.0), 0
                continue
            if not 0 < c < n:
                errors.append(f"route {ri}: invalid node {c}")
                continue
            seen[c] += 1
            load += nodes[c].get("demand", 0.0)
            start = max(arrive(prev, c, t + leave_after), nodes[c].get("ready", 0.0))
            if start > nodes[c].get("due", float("inf")) + eps:
                errors.append(f"route {ri}: late at {c}")
            total += dist[prev][c]
            t, prev = start, c
            leave_after = nodes[c].get("service", 0.0)
        total += dist[prev][0]
        if arrive(prev, 0, t + leave_after) > nodes[0].get("due", float("inf")) + eps:
            errors.append(f"route {ri}: returns to depot too late")
        if max(load, heaviest) > cap + eps:
            errors.append(f"route {ri}: over capacity")
    for c in range(1, n):
        if seen[c] != 1:
            errors.append(f"customer {c} visited {seen[c]} times")
    if used > instance.get("num_vehicles", used):
        errors.append("too many vehicles")
    return (not errors, errors, total)

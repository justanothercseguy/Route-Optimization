"""Road distance matrices via the C++ solver's own Dijkstra (one early-stopping
search per stop, computed once and reused — memoisation of all stop pairs)."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from bench.vrp_io import find_solver, haversine_m
from roads.conditions import load_graph

OFF_ROAD_M = 300  # a stop further than this from any road: the gap counts as driving too


def _modifier_args(modifiers, tmp_files):
    """Write [[u, v, factor], ...] to a temp file and return the CLI flag for it."""
    if not modifiers:
        return []
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump([[u, v, (None if fac is None or fac <= 0 else fac)] for u, v, fac in modifiers], f)
    f.close()
    tmp_files.append(f.name)
    return ["--modifiers", f.name]


def road_matrix(graph_path: Path, points: list[tuple[float, float]],
                modifiers: list | None = None) -> tuple[list[list[float]], list[int]]:
    """Return (matrix in metres, snapped graph node per point).

    `modifiers` = [[u, v, factor], ...]: factor multiplies an edge's weight (slow road,
    learned speed, traffic); factor <= 0 / None closes it."""
    tmp: list[str] = []
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump([list(p) for p in points], f)
        tmp.append(f.name)
    try:
        out = subprocess.run([str(find_solver()), "matrix", "--graph", str(graph_path), "--points", tmp[0],
                              *_modifier_args(modifiers, tmp)], capture_output=True, text=True, check=True)
    finally:
        for t in tmp:
            Path(t).unlink(missing_ok=True)
    res = json.loads(out.stdout)
    m = [[(1e9 if d is None else d) for d in row] for row in res["distance_matrix"]]
    nodes = load_graph(graph_path)[0]
    gap = [_gap(haversine_m(*p, *nodes[n])) for p, n in zip(points, res["snapped"])]
    if any(gap):
        m = [[d if i == j else d + gap[i] + gap[j] for j, d in enumerate(row)] for i, row in enumerate(m)]
    return m, res["snapped"]


def _gap(metres: float) -> float:
    """The last bit from the road to the door is ignored, as satnavs do, but a stop outside
    the map must not look as if it were at the map's edge."""
    return metres if metres > OFF_ROAD_M else 0.0


def shortest_path(graph_path: Path, a: tuple[float, float], b: tuple[float, float], method: str = "astar") -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump([list(a), list(b)], f)
        pts_file = f.name
    try:
        out = subprocess.run([str(find_solver()), "route", "--graph", str(graph_path), "--points", pts_file,
                              "--method", method], capture_output=True, text=True, check=True)
    finally:
        Path(pts_file).unlink(missing_ok=True)
    return json.loads(out.stdout)


def road_paths(graph_path: Path, routes: list[list[tuple[float, float]]],
               modifiers: list | None = None) -> list[dict]:
    """Road geometry for each route: {"legs": [polyline per leg], "snap_m", "leg_nodes",
    "leg_cost"}. One solver call for all routes (A* per leg)."""
    tmp: list[str] = []
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"routes": [[list(p) for p in r] for r in routes]}, f)
        tmp.append(f.name)
    try:
        out = subprocess.run([str(find_solver()), "paths", "--graph", str(graph_path), "--routes", tmp[0],
                              *_modifier_args(modifiers, tmp)], capture_output=True, text=True, check=True)
    finally:
        for t in tmp:
            Path(t).unlink(missing_ok=True)
    res = json.loads(out.stdout)["routes"]
    for r in res:
        gap = [_gap(d) for d in r["snap_m"]]
        r["leg_cost"] = [None if c is None else c + gap[i] + gap[i + 1] for i, c in enumerate(r["leg_cost"])]
    return res

"""Live road conditions on top of the OpenStreetMap graph — no Google Maps needed.

Four sources change how long a road takes, all expressed as per-edge factors
(weight × factor; factor <= 0 = closed):
  0. Time of day     road-class traffic profile (roads/traffic_profile.py): rush hours.
  1. Road events     a dispatcher or driver marks a road closed or slow (stored in the DB).
  2. Learned speeds  after a delivery run, drivers' real stop-to-stop times are compared
                     with what the map predicted; each road on that leg gets its factor
                     nudged towards actual/predicted (exponential moving average), so the
                     app learns e.g. that a market road is slow.
  3. Live traffic    optional provider (TomTom / HERE free tier) — see roads/traffic.py.
Events and learned speeds are stored by the positions of the road's two ends, not by node
number, because every downloaded map numbers its nodes differently (see roads/areas.py).
The C++ solver applies the factors before running Dijkstra / A* (--modifiers).
Distance matrices only use closures; time matrices use everything.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

LEARN_RATE = 0.3            # weight of a new observation in the moving average
MIN_FACTOR, MAX_FACTOR = 0.5, 5.0


@lru_cache(maxsize=2)  # road graphs are big: keep few in memory (512 MB servers)
def _load(path: str, _mtime: float):
    g = json.loads(Path(path).read_text())
    nodes = g["nodes"]
    edges = [(e[0], e[1], e[2], e[3] if len(e) > 3 else "local") for e in g["edges"]]
    lengths = {(u, v): w for u, v, w, _ in edges}
    return nodes, edges, lengths


def load_graph(graph: Path | None):
    return _load(str(graph), Path(graph).stat().st_mtime) if graph else None


@lru_cache(maxsize=2)
def _node_at(path: str, mtime: float) -> dict[tuple[float, float], int]:
    return {(round(n[0], 6), round(n[1], 6)): i for i, n in enumerate(_load(path, mtime)[0])}


def node_at(graph: Path, p) -> int | None:
    return _node_at(str(graph), Path(graph).stat().st_mtime).get((round(p[0], 6), round(p[1], 6)))


def locate_events(events: list[dict], graph: Path | None) -> list[dict]:
    """The events that are on this map, with the road's node numbers (u, v) in it."""
    if not graph:
        return []
    return [{**ev, **at} for ev in events if (at := _locate(str(graph), Path(graph).stat().st_mtime,
                                                            json.dumps(ev["line"])))]


@lru_cache(maxsize=1000)
def _locate(path: str, _mtime: float, line: str) -> dict | None:
    a, b = json.loads(line)
    graph = Path(path)
    u, v = node_at(graph, a), node_at(graph, b)
    if (u, v) not in load_graph(graph)[2]:  # another version of the map: take the road at the middle
        e = nearest_edge((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, graph)
        if not e or e["distance_m"] > 20:
            return None
        u, v = e["u"], e["v"]
        (p, q), along = e["line"], (b[0] - a[0], b[1] - a[1])
        if (q[0] - p[0]) * along[0] + (q[1] - p[1]) * along[1] < 0 and (v, u) in load_graph(graph)[2]:
            u, v = v, u  # same direction as it was marked
    return {"u": u, "v": v}


def locate_speeds(rows: list[dict], graph: Path | None) -> list[dict]:
    """Learned speeds of roads that are on this map, as {"u", "v", "hour", "factor"}."""
    if not graph:
        return []
    out = []
    for r in rows:
        u, v = node_at(graph, (r["lat1"], r["lon1"])), node_at(graph, (r["lat2"], r["lon2"]))
        if u is not None and v is not None:
            out.append({"u": u, "v": v, "hour": r["hour"], "factor": r["factor"]})
    return out


def nearest_edge(lat: float, lon: float, graph: Path | None) -> dict | None:
    """Closest road segment to a clicked point. Brute force over all edges with a local
    flat projection: O(E) per click, fine for a city graph (tens of thousands of edges)."""
    g = load_graph(graph)
    if not g:
        return None
    nodes, edges, _ = g
    kx = 111320 * math.cos(math.radians(lat))
    ky = 110540
    best = None
    for u, v, w, _cls in edges:
        ax, ay = (nodes[u][1] - lon) * kx, (nodes[u][0] - lat) * ky
        bx, by = (nodes[v][1] - lon) * kx, (nodes[v][0] - lat) * ky
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
        px, py = ax + t * dx, ay + t * dy
        d = math.hypot(px, py)
        if best is None or d < best["distance_m"]:
            best = {"u": u, "v": v, "length_m": w, "distance_m": d,
                    "line": [nodes[u], nodes[v]]}
    has_reverse = best and (best["v"], best["u"]) in g[2]
    if best:
        best["two_way"] = bool(has_reverse)
    return best


def parallel_edges(edge: dict, graph: Path | None, within_m: float = 30.0) -> list[dict]:
    """The other half of a divided road: one-way pieces running the opposite way alongside the
    one-way `edge` (within `within_m` of its middle). A divided road is two one-way roads in OpenStreetMap, one
    per direction; blocking the road means blocking both. Brute force O(E), like nearest_edge."""
    g = load_graph(graph)
    if not g or edge.get("two_way"):  # a two-way street has no separate other half
        return []
    nodes, edges, _ = g
    (a, b) = edge["line"]
    lat, lon = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    kx, ky = 111320 * math.cos(math.radians(lat)), 110540
    ex, ey = (b[1] - a[1]) * kx, (b[0] - a[0]) * ky
    el = math.hypot(ex, ey) or 1.0
    out, seen = [], {(edge["u"], edge["v"]), (edge["v"], edge["u"])}
    for u, v, w, _cls in edges:
        if (u, v) in seen:
            continue
        ax, ay = (nodes[u][1] - lon) * kx, (nodes[u][0] - lat) * ky
        bx, by = (nodes[v][1] - lon) * kx, (nodes[v][0] - lat) * ky
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy)
        if L == 0 or (dx * ex + dy * ey) / (L * el) > -0.9 or (v, u) in g[2]:
            continue  # only a one-way piece running the opposite way: the other carriageway
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / (L * L)))
        if math.hypot(ax + t * dx, ay + t * dy) > within_m:
            continue
        seen |= {(u, v), (v, u)}
        out.append({"u": u, "v": v, "length_m": w, "line": [nodes[u], nodes[v]],
                    "two_way": (v, u) in g[2]})
    return out


def build_modifiers(events: list[dict], learned: list[dict], traffic: dict | None = None,
                    for_time: bool = True, minute_of_day: float | None = None,
                    graph: Path | None = None) -> list[list]:
    """Combine all sources into [[u, v, factor], ...] for the solver.

    minute_of_day: if given, the time-of-day profile for that clock time is applied to
    every road, and learned speeds recorded for that hour take priority over all-day ones.
    """
    factor: dict[tuple[int, int], float] = {}
    if for_time and minute_of_day is not None:
        from roads.traffic_profile import multiplier
        g = load_graph(graph)
        if g:
            for u, v, _w, cls in g[1]:
                f = multiplier(cls, minute_of_day)
                if f != 1.0:
                    factor[(u, v)] = f
    closed: set[tuple[int, int]] = set()
    for ev in events:
        pairs = [(ev["u"], ev["v"])] + ([(ev["v"], ev["u"])] if ev.get("both_directions") else [])
        for p in pairs:
            if ev["kind"] == "closed":
                closed.add(p)
            elif for_time:
                factor[p] = factor.get(p, 1.0) * float(ev.get("factor") or 2.0)
    if for_time:
        hour = None if minute_of_day is None else int(minute_of_day % 1440) // 60
        best: dict[tuple[int, int], float] = {}
        for row in learned:  # per-hour learning beats all-day learning for the same road
            h = row.get("hour", -1)
            if h == hour or (h in (-1, None) and (row["u"], row["v"]) not in best):
                best[(row["u"], row["v"])] = row["factor"]
        for p, f in best.items():
            factor[p] = factor.get(p, 1.0) * f
        for p, f in (traffic or {}).items():
            factor[p] = factor.get(p, 1.0) * f
    out = [[u, v, 0] for u, v in closed]
    out += [[u, v, f] for (u, v), f in factor.items() if (u, v) not in closed and abs(f - 1.0) > 1e-9]
    return out


def learn_leg(node_path: list[int], predicted_min: float, actual_min: float,
              current: dict[tuple[int, int], float]) -> dict[tuple[int, int], float]:
    """One driver leg: nudge every road on the path towards actual / predicted.

    new = (1 - a) * old + a * old * ratio. Ratios are clamped so one odd trip (a tea
    break, a wrong turn) cannot wreck the map; repeated evidence moves it steadily.
    """
    if predicted_min <= 0 or actual_min <= 0 or len(node_path) < 2:
        return {}
    ratio = max(MIN_FACTOR, min(MAX_FACTOR, actual_min / predicted_min))
    updates = {}
    for u, v in zip(node_path, node_path[1:]):
        old = current.get((u, v), 1.0)
        new = (1 - LEARN_RATE) * old + LEARN_RATE * old * ratio
        updates[(u, v)] = max(MIN_FACTOR, min(MAX_FACTOR, new))
    return updates

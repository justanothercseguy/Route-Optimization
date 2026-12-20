"""Street maps on demand, for wherever the kitchens and customers are.

An area is one downloaded piece of map, kept on disk in data/areas/<key>/:
    meta.json    {"box", "streets": [box, ...], "names_box", "city", "country"}
    graph.json   road graph for the solver
    names.json   {"places": [...], "streets": [...]}  for spelling help and autocomplete

Which area does a plan need? Every kitchen forms a group with the orders nearest to it. A
group's box is all its points plus a margin, and overlapping boxes are joined, so two kitchens
in one city share a map and kitchens in two cities get one each. A downloaded area is used
again for every plan whose points it covers.
Small boxes get every street. In big ones (over FULL_KM2) we take the main roads everywhere and
every street only around the stops, which keeps the download to about a minute.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from functools import lru_cache
from pathlib import Path

from bench.vrp_io import REPO_ROOT, haversine_m
from roads import streetmap
from roads.streetmap import Box

DATA = Path(os.environ.get("AREAS_DIR", REPO_ROOT / "data" / "areas"))
MARGIN_KM = 1.5       # extra map around the outermost stops, so that new orders usually fit
NAMES_KM = 12         # names are collected at least this far around the area
FULL_KM2 = 300
MIN_KM = 4             # a map reaches at least this far from its middle, even for one kitchen
FAR_KM = 80           # an order further than this from every kitchen is most likely a mistake
RETRY_S = 60          # wait this long before asking the map servers again after a failure
# Limits for small servers (Render free = 512 MB RAM). 0 = no limit.
MAX_AREA_KM2 = float(os.environ.get("MAX_AREA_KM2", "0"))       # biggest map we will download
MAX_GRAPH_NODES = int(os.environ.get("MAX_GRAPH_NODES", "0"))   # biggest road graph we will keep

# Filled in by the API to keep maps in the database as well: (relative name, bytes) -> None.
STORE = {"save": None}

Pt = tuple[float, float]


# ---------------------------------------------------------------- boxes

def box_around(points: list[Pt], km: float) -> Box:
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    dy = km / 110.54
    dx = km / (111.32 * max(0.05, math.cos(math.radians(max(map(abs, lats))))))
    return max(-89.9, min(lats) - dy), max(-180.0, min(lons) - dx), min(89.9, max(lats) + dy), min(180.0, max(lons) + dx)


def inside(p: Pt, b: Box) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def km2(b: Box) -> float:
    return (b[2] - b[0]) * 110.54 * (b[3] - b[1]) * 111.32 * math.cos(math.radians((b[0] + b[2]) / 2))


def join_overlapping(groups: list[list[Pt]], km: float) -> list[list[Pt]]:
    """Merge groups of points until no two boxes overlap."""
    groups = [list(g) for g in groups]
    i = 0
    while i < len(groups):
        a = box_around(groups[i], km)
        for j in range(i + 1, len(groups)):
            b = box_around(groups[j], km)
            if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                groups[i] += groups.pop(j)
                i = -1  # the joined box may touch an earlier one: start again
                break
        i += 1
    return groups


def far_orders(kitchens: list[Pt], points: list[Pt]) -> list[int]:
    return [i for i, p in enumerate(points) if min(haversine_m(*k, *p) for k in kitchens) > FAR_KM * 1000]


def groups_for(kitchens: list[Pt], points: list[Pt]) -> list[list[Pt]]:
    groups = [[k] for k in kitchens]
    for p in points:
        d, k = min((haversine_m(*q, *p), i) for i, q in enumerate(kitchens))
        if d <= FAR_KM * 1000:
            groups[k].append(p)
    return join_overlapping(groups, MARGIN_KM)


def street_boxes(points: list[Pt], box: Box) -> list[Box]:
    """Where every street is needed: the whole box, or squares around the stops if it is big."""
    if km2(box) <= FULL_KM2:
        return [box]
    size = 0.02  # about 2 km; larger squares when the stops are spread over very many of them
    while True:
        cells = sorted({(math.floor(la / size), math.floor(lo / size)) for la, lo in points})
        if len(cells) <= 60:
            return [box_around([(a * size, b * size), ((a + 1) * size, (b + 1) * size)], 0.8) for a, b in cells]
        size *= 1.5


# ---------------------------------------------------------------- what we already have

def _read(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _write(p: Path, data) -> None:
    tmp = p.with_suffix(".tmp")  # never leave a half-written file behind
    raw = json.dumps(data, ensure_ascii=False)
    tmp.write_text(raw, encoding="utf-8")
    os.replace(tmp, p)
    save = STORE["save"]
    if save and p.parent.parent == DATA and p.parent.name != "joined":
        try:
            save(f"{p.parent.name}/{p.name}", raw.encode("utf-8"))
        except Exception:  # noqa: BLE001 - the map still works from disk
            pass


def areas() -> list[dict]:
    out = []
    for f in sorted(DATA.glob("*/meta.json")):
        try:
            out.append({**_read(f), "dir": f.parent})
        except (OSError, ValueError):
            continue
    return out


@lru_cache(maxsize=4)
def _extent(path: str, _mtime: float) -> Box:
    return box_around([tuple(n) for n in _read(Path(path))["nodes"]], 0.5)


def _own_map() -> Path | None:
    """A road graph given by hand with ROAD_GRAPH (tests, benchmarks, special maps)."""
    g = os.environ.get("ROAD_GRAPH")
    return Path(g) if g and Path(g).exists() else None


def _covering(points: list[Pt]) -> Path | None:
    own = _own_map()
    if own and all(inside(p, _extent(str(own), own.stat().st_mtime)) for p in points):
        return own
    fits = [a for a in areas() if a.get("streets") and (a["dir"] / "graph.json").exists()
            and all(any(inside(p, b) for b in a["streets"]) for p in points)]
    return min(fits, key=lambda a: km2(a["box"]))["dir"] / "graph.json" if fits else None


def graph_for(kitchens: list[Pt], points: list[Pt]) -> Path | None:
    """Road graph covering this plan, or None if some part has not been downloaded."""
    paths = [_covering(g) for g in groups_for(kitchens, points)]
    if not paths or None in paths:
        return None
    paths = sorted(set(paths))
    return paths[0] if len(paths) == 1 else _joined(paths)


def _joined(paths: list[Path]) -> Path:
    """Several cities in one file: node numbers of each map are shifted past the previous one."""
    key = hashlib.sha1("|".join(f"{p}{p.stat().st_mtime}" for p in paths).encode()).hexdigest()[:12]
    out = DATA / "joined" / f"{key}.json"
    if not out.exists():
        nodes, edges = [], []
        for p in paths:
            g, shift = _read(p), len(nodes)
            nodes += g["nodes"]
            edges += [[e[0] + shift, e[1] + shift, *e[2:]] for e in g["edges"]]
        out.parent.mkdir(parents=True, exist_ok=True)
        _write(out, {"nodes": nodes, "edges": edges})
    return out


def graph_at(lat: float, lon: float) -> Path | None:
    return _covering([(lat, lon)])


def names_at(lat: float, lon: float) -> dict | None:
    """The area whose names to use here: of those that reach this point, the one closest to it."""
    near = [a for a in areas() if (a["dir"] / "names.json").exists() and inside((lat, lon), a["names_box"])]
    mid = lambda a: ((a["box"][0] + a["box"][2]) / 2, (a["box"][1] + a["box"][3]) / 2)  # noqa: E731
    return min(near, key=lambda a: haversine_m(lat, lon, *mid(a))) if near else None


# ---------------------------------------------------------------- downloading

_jobs: dict[str, dict] = {}
_tried: dict[str, float] = {}
_lock = threading.Lock()
_one_at_a_time = threading.Lock()  # be kind to the free map servers

# Filled in by the API: (lat, lon) -> {"city", "country"}.
REVERSE = {"lookup": lambda lat, lon: {}}


def _key(box: Box, streets: list[Box]) -> str:
    return hashlib.sha1(json.dumps([box, streets]).encode()).hexdigest()[:12]


def _download(key: str, points: list[Pt], box: Box, streets: list[Box]) -> None:
    job = _jobs[key]
    try:
        with _one_at_a_time:
            d = DATA / key
            d.mkdir(parents=True, exist_ok=True)
            middle = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            job["step"] = "area"
            try:
                where = REVERSE["lookup"](*points[0])
            except Exception:  # noqa: BLE001 - only used for the city's name and currency
                where = {}
            job.update(where)
            wide = box_around([middle], NAMES_KM)
            names_box = (min(box[0], wide[0]), min(box[1], wide[1]), max(box[2], wide[2]), max(box[3], wide[3]))
            meta = {"box": box, "names_box": names_box, "city": where.get("city"), "country": where.get("country")}
            names = {"places": [], "streets": []}
            job["step"] = "names"
            try:
                names["places"] = streetmap.fetch_places(names_box)
            except RuntimeError:
                pass  # tried again below: the streets matter more
            _write(d / "names.json", names)
            _write(d / "meta.json", meta)
            job["step"] = "streets"
            ways = streetmap.fetch_streets(box, streets)
            job["step"] = "building"
            names["streets"] = streetmap.street_names(ways)
            _write(d / "names.json", names)
            graph = streetmap.build_graph(ways)
            del ways  # free memory before writing
            if len(graph["nodes"]) < 2:
                raise RuntimeError("there are no streets on the map here")
            if MAX_GRAPH_NODES and len(graph["nodes"]) > MAX_GRAPH_NODES:
                raise RuntimeError("this area has too many streets for the free server; "
                                   "routes use distance estimates instead")
            _write(d / "graph.json", graph)
            _write(d / "meta.json", {**meta, "streets": streets})
        job["status"] = "ready"
    except Exception as e:  # noqa: BLE001 - reported to the page; plans fall back to estimates
        job.update(status="failed", error=str(e)[:300], at=time.time())


def _fill_names(area: dict) -> None:
    """The area names failed to download earlier: try again, quietly (routes work without)."""
    f = area["dir"] / "names.json"
    if _read(f)["places"]:
        return
    with _lock:
        if time.time() - _tried.get(str(f), 0) < RETRY_S:
            return
        _tried[str(f)] = time.time()

    def work():
        with _one_at_a_time:
            try:
                places = streetmap.fetch_places(area["names_box"])
                _write(f, {**_read(f), "places": places})
            except RuntimeError:
                pass
    threading.Thread(target=work, daemon=True).start()


def prepare(kitchens: list[Pt], points: list[Pt], wait: bool = False) -> dict:
    """Make sure the maps for this plan are there. Returns at once with the state:
    {"status": "ready" | "loading" | "failed", "step", "city", "country", "error"}.
    Calling it again is free: it reports on the running download."""
    state = {"status": "ready", "step": None, "error": None}
    threads = []
    for g in groups_for(kitchens, points):
        if _covering(g):
            continue
        b = box_around(g, MARGIN_KM)
        least = box_around([((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)], MIN_KM)
        box = tuple(round(x, 4) for x in (min(b[0], least[0]), min(b[1], least[1]), max(b[2], least[2]), max(b[3], least[3])))
        streets = [tuple(round(x, 4) for x in b) for b in street_boxes(g, box)]
        if MAX_AREA_KM2 and sum(km2(b) for b in streets) > MAX_AREA_KM2:
            state = {"status": "failed", "step": None, "city": None,
                     "error": "orders are spread over too big an area for the free server's map; "
                              "routes use distance estimates instead"}
            continue
        key = _key(box, streets)
        with _lock:
            job = _jobs.get(key)
            if not job or (job["status"] == "failed" and time.time() - job["at"] > RETRY_S):
                _jobs[key] = job = {"status": "loading", "step": "waiting"}
                threads.append(threading.Thread(target=_download, args=(key, g, box, streets), daemon=True))
                threads[-1].start()
        if job["status"] == "loading" or (job["status"] == "failed" and state["status"] != "loading"):
            state = {"status": job["status"], "step": job.get("step"), "error": job.get("error"),
                     "city": job.get("city")}
    if wait and threads:
        for t in threads:
            t.join()
        return prepare(kitchens, points)
    here = names_at(*kitchens[0]) or {}
    if here and state["status"] == "ready":
        _fill_names(here)
    return {**state, "city": state.get("city") or here.get("city"), "country": here.get("country")}

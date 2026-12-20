"""Real Amazon delivery routes: our plan next to the order the driver really drove.

The routes come from the 2021 Amazon Last Mile Routing Research Challenge (CC BY-NC 4.0),
saved by `python -m bench.fetch_amazon_demo`. Planning and scoring are the same code as the
benchmark (bench/evaluate_amazon.py). Driving times are Amazon's own estimates; kilometres are
measured on OpenStreetMap roads (roads/download_amazon_maps.py), because Amazon has none.
"""
from __future__ import annotations

import csv
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query

from bench.evaluate_amazon import plan_against_driver
from bench.fetch_amazon_demo import CITIES
from bench.parsers.amazon_lastmile import actual_route, build_instance
from bench.vrp_io import REPO_ROOT
from roads.road_matrix import road_paths

router = APIRouter(prefix="/amazon")
DATA = Path(os.environ.get("AMAZON_DIR", REPO_ROOT / "data" / "amazon"))
ZONES = {"Los Angeles": "America/Los_Angeles", "Seattle": "America/Los_Angeles", "Chicago": "America/Chicago",
         "Austin": "America/Chicago", "Boston": "America/New_York"}
_planning = threading.Lock()  # one at a time: a plan uses the CPU for several seconds


@lru_cache(maxsize=32)
def _load(route_id: str) -> dict:
    path = DATA / "routes" / f"{route_id}.json"
    if not re.fullmatch(r"RouteID_[0-9a-f-]+", route_id) or not path.exists():
        raise HTTPException(404, "route not found")
    return json.loads(path.read_text(encoding="utf-8"))


def _departure(d: dict) -> datetime:
    """When the van left, on the clock of its city."""
    r = d["route"]
    utc = datetime.fromisoformat(f"{r['date_YYYY_MM_DD']}T{r['departure_time_utc']}").replace(tzinfo=timezone.utc)
    return utc.astimezone(ZoneInfo(ZONES[d["city"]]))


@lru_cache(maxsize=1)
def _list() -> list[dict]:
    out = []
    for path in (DATA / "routes").glob("*.json"):
        d = _load(path.stem)
        out.append({"id": d["id"], "city": d["city"], "date": d["route"]["date_YYYY_MM_DD"],
                    "stops": len(d["route"]["stops"]) - 1, "packages": sum(map(len, d["packages"].values())),
                    "start": f"{_departure(d):%H:%M}"})
    return sorted(out, key=lambda r: (list(CITIES.values()).index(r["city"]), r["id"]))


@router.get("/routes")
def routes():
    return _list()


@router.get("/summary")
def summary():
    """The fair from-scratch test (bench/evaluate_amazon.py) on the held-out routes: our planner
    vs Google OR-Tools vs the real driver, per city and in total. Newest run of the default solver."""
    files = sorted((REPO_ROOT / "results").glob("amazon_system_holdout_savings-ls-rr_*.csv"))
    if not files:
        return []
    with files[-1].open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    def line(name: str, group: list[dict]) -> dict:
        n = len(group)
        mean = lambda k: round(sum(float(r[k]) for r in group) / n, 1)  # noqa: E731
        day = lambda who: sum(float(r[f"{who}_total_s"]) for r in group)  # noqa: E731
        return {"city": name, "routes": n, "stops": round(mean("stops")),
                "ours_vs_driver_pct": mean("ours_vs_driver_pct"), "ortools_vs_driver_pct": mean("ortools_vs_driver_pct"),
                "ours_vs_ortools_pct": mean("ours_vs_ortools_pct"),
                "better_than_ortools": sum(float(r["ours_vs_ortools_pct"]) > 0 for r in group),
                "shorter_day_pct": round(100 * (day("driver") - day("ours")) / day("driver"), 1),
                "driver_late": sum(int(r["driver_late_stops"]) for r in group),
                "ours_late": sum(int(r["ours_late_stops"]) for r in group),
                "ortools_late": sum(int(r["ortools_late_stops"]) for r in group), "source": files[-1].name}

    cities = [(name, [r for r in rows if r["station"].startswith(code)]) for code, name in CITIES.items()]
    return [line(name, g) for name, g in cities if g] + [line("All cities", rows)]


def _route(d: dict, inst: dict, seq: list[int], sim: dict, line: dict | None) -> dict:
    """One van's day in the shape the web app's map and playback use."""
    nodes, leave = inst["nodes"], _departure(d)
    clock = lambda s: f"{leave + timedelta(seconds=s):%H:%M}"  # noqa: E731
    stops, t, prev = [], 0.0, 0
    for c in seq:
        n, start = nodes[c], sim["starts"][c]
        arrive = t + inst["time_matrix"][prev][c]
        t, prev = start + n["service"], c
        stops.append({"id": n["id"], "lat": n["lat"], "lon": n["lon"], "trip": 1, "arrival": clock(arrive),
                      "arrival_min": arrive / 60, "start_min": start / 60, "service_min": n["service"] / 60,
                      "late": start > n["due"] + 1e-6})
    home = [nodes[0]["lat"], nodes[0]["lon"]]
    path = [home, *([s["lat"], s["lon"]] for s in stops), home]
    legs = line["legs"] if line else [[a, b] for a, b in zip(path, path[1:])]
    return {"stops": stops, "legs": legs, "reloads": [], "trips": 1, "geometry": "road" if line else "straight",
            "distance_km": round(sum(c or 0.0 for c in line["leg_cost"]) / 1000, 1) if line else None, "return_min": sim["finish"] / 60,
            "return": clock(sim["finish"]), "drive_min": round(sim["travel"] / 60, 1),
            "late_stops": sim["late_stops"], "late_min": round(sim["lateness"] / 60, 1)}


@lru_cache(maxsize=64)
def _compare(route_id: str, seconds: float) -> dict:
    d = _load(route_id)
    inst, order = build_instance(route_id, d["route"], d["travel_times"], d["packages"])
    driver = actual_route(d["actual"], order)
    res = plan_against_driver(inst, driver, "savings+ls+rr", seconds)
    nodes, seqs, lines = inst["nodes"], [driver, res["route"]], [None, None]
    graph = DATA / "maps" / f"{route_id}.json"
    if graph.exists():
        at = [(n["lat"], n["lon"]) for n in nodes]
        lines = road_paths(graph, [[at[c] for c in [0, *seq, 0]] for seq in seqs])
    leave = _departure(d)

    def window(n: dict) -> list[str] | None:
        if n["due"] >= 1e9:
            return None
        return [f"{leave + timedelta(seconds=n[k]):%H:%M}" for k in ("ready", "due")]

    return {"id": route_id, "city": d["city"], "date": d["route"]["date_YYYY_MM_DD"], "start": f"{leave:%H:%M}",
            "station": {"lat": nodes[0]["lat"], "lon": nodes[0]["lon"]},
            "stops": [{"id": n["id"], "lat": n["lat"], "lon": n["lon"], "packages": len(d["packages"].get(n["id"], {})),
                       "window": window(n)} for n in nodes[1:]],
            "driver": _route(d, inst, driver, res["driver"], lines[0]),
            "ours": _route(d, inst, res["route"], res["ours"], lines[1]),
            "deadlines_relaxed_min": res["ours_relaxed_min"], "runtime_ms": res["runtime_ms"]}


@router.get("/routes/{route_id}/compare")
def compare(route_id: str, seconds: float = Query(3, gt=0, le=30)):
    with _planning:
        return _compare(route_id, seconds)

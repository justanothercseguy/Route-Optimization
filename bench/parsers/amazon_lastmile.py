"""Parser for the Amazon Last Mile Routing Research Challenge dataset (2021).

Public on AWS Open Data: s3://amazon-last-mile-challenges/almrrc2021/
Files used (model_build_inputs/):
  route_data.json        {route_id: {station_code, route_score, stops: {stop_id: {lat, lng, type, zone_id}}}}
  actual_sequences.json  {route_id: {"actual": {stop_id: position}}}   position 0 = the station
  travel_times.json      {route_id: {from_stop: {to_stop: seconds}}}    (1.8 GB — streamed with ijson)
  package_data.json      {route_id: {stop_id: {package_id: {time_window, planned_service_time_seconds,
                          dimensions}}}}   (375 MB; contains NaN, so it is read with json.load)

Each route becomes a single-vehicle instance whose distance AND time matrix is the
provided travel-time matrix (seconds), so "distance" in our solver = driving time.
Note the matrix is asymmetric (one-way streets etc.) — our solver handles that.

With package data (realistic mode) each stop also gets:
  service time = sum of its packages' planned service times (seconds)
  time window  = intersection of its packages' windows, in seconds after the route's
                 departure time (if the windows don't overlap, the tightest one is used)
  demand       = total package volume (cm^3); capacity = the van's executor_capacity_cm3
"""
from __future__ import annotations

import json
from pathlib import Path
from datetime import datetime
from typing import Iterator

BASE_URL = ("https://amazon-last-mile-challenges.s3.amazonaws.com/almrrc2021/"
            "almrrc2021-data-training/model_build_inputs/")


def _open(name: str, data_dir: Path | None):
    """Open a dataset file locally if present, otherwise stream it over HTTPS."""
    if data_dir and (data_dir / name).exists():
        return open(data_dir / name, "rb")
    import urllib.request
    return urllib.request.urlopen(BASE_URL + name, timeout=120)


def load_json(name: str, data_dir: Path | None) -> dict:
    with _open(name, data_dir) as f:
        return json.load(f)


def iter_travel_times(data_dir: Path | None) -> Iterator[tuple[str, dict]]:
    """Stream (route_id, matrix) pairs without loading the 1.8 GB file into memory."""
    import ijson
    with _open("travel_times.json", data_dir) as f:
        for route_id, matrix in ijson.kvitems(f, "", use_float=True):
            yield route_id, matrix


def _ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def stop_attributes(packages: dict, departure: datetime) -> tuple[float, float, float, float, int]:
    """(service_s, ready_s, due_s, volume_cm3, packages_with_window) for one stop."""
    service = volume = 0.0
    windows = []
    for p in packages.values():
        service += float(p.get("planned_service_time_seconds") or 0.0)
        d = p.get("dimensions") or {}
        volume += float(d.get("depth_cm", 0)) * float(d.get("height_cm", 0)) * float(d.get("width_cm", 0))
        tw = p.get("time_window") or {}
        if isinstance(tw.get("start_time_utc"), str) and isinstance(tw.get("end_time_utc"), str):
            windows.append(((_ts(tw["start_time_utc"]) - departure).total_seconds(),
                            (_ts(tw["end_time_utc"]) - departure).total_seconds()))
    ready, due = 0.0, 1e9
    if windows:
        ready = max(w[0] for w in windows)
        due = min(w[1] for w in windows)
        if ready > due:  # windows don't overlap: keep the tightest (earliest-ending) one
            ready, due = min(windows, key=lambda w: w[1])
        ready = max(0.0, ready)
    return service, ready, due, volume, len(windows)


def build_instance(route_id: str, route: dict, matrix: dict,
                   packages: dict | None = None) -> tuple[dict, list[str]]:
    """Return (instance dict, stop ids in instance order). Station is node 0.

    Without `packages` the instance is a plain shortest-tour problem (no windows,
    no service times, no capacity). With them it is realistic (see module doc).
    """
    stops = route["stops"]
    station = next(s for s, v in stops.items() if v.get("type") == "Station")
    order = [station] + sorted(s for s in stops if s != station)
    departure = _ts(f"{route['date_YYYY_MM_DD']} {route['departure_time_utc']}")
    nodes = []
    windowed = 0
    for s in order:
        node = {"id": s, "lat": stops[s]["lat"], "lon": stops[s]["lng"], "demand": 0.0,
                "ready": 0.0, "due": 1e9, "service": 0.0}
        if packages is not None and s != station and s in packages:
            svc, ready, due, vol, nw = stop_attributes(packages[s], departure)
            node.update(service=svc, ready=ready, due=due, demand=vol)
            windowed += nw > 0
        nodes.append(node)
    tm = [[float(matrix[a][b]) if a != b else 0.0 for b in order] for a in order]
    inst = {
        "name": route_id, "family": "amazon", "nodes": nodes, "num_vehicles": 1,
        "capacity": float(route.get("executor_capacity_cm3") or 1e18) if packages is not None else 1e18,
        "distance": "haversine", "distance_matrix": tm, "time_matrix": tm,
        "stops_with_window": windowed,
    }
    return inst, order


def actual_route(actual: dict[str, int], order: list[str]) -> list[int]:
    """The driver's sequence as node indices (station excluded)."""
    index = {s: i for i, s in enumerate(order)}
    seq = sorted(actual, key=lambda s: actual[s])
    return [index[s] for s in seq if index[s] != 0]

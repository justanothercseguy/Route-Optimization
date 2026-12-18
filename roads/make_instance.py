"""Generate a SIMULATED Jaipur delivery instance on the real OSM road network.

Example: 60 tiffin deliveries from one kitchen, lunch windows between 12:00 and
14:00, scooters carrying 25 tiffins each.

    python -m roads.make_instance --orders 60 --vehicles 4 --capacity 25 --seed 1
    -> data/jaipur/tiffin_60_s1.json  (labelled "simulated": true)

Times are in minutes after 10:00. Travel time = road distance / speed.
Orders are random building centroids (or road nodes if buildings are missing),
so the instance is realistic in geography but the orders are made up.
"""
from __future__ import annotations

import argparse
import json
import random

from bench.vrp_io import REPO_ROOT
from roads.road_matrix import road_matrix

DIR = REPO_ROOT / "data" / "jaipur"


def make_instance(orders: int, vehicles: int, capacity: int, seed: int, speed_kmh: float = 20.0,
                  depot: tuple[float, float] | None = None) -> dict:
    rng = random.Random(seed)
    graph = json.loads((DIR / "graph.json").read_text())
    buildings_file = DIR / "buildings.json"
    pool = json.loads(buildings_file.read_text()) if buildings_file.exists() else graph["nodes"]
    pts = rng.sample(pool, orders)
    if depot is None:  # kitchen near the middle of the area
        lat = sum(p[0] for p in pts) / len(pts)
        lon = sum(p[1] for p in pts) / len(pts)
        depot = (lat, lon)
    points = [depot, *[tuple(p) for p in pts]]
    dist, _ = road_matrix(DIR / "graph.json", points)
    m_per_min = speed_kmh * 1000 / 60
    time = [[d / m_per_min for d in row] for row in dist]
    nodes = [{"id": "kitchen", "lat": depot[0], "lon": depot[1], "demand": 0,
              "ready": 0, "due": 300, "service": 0}]  # 10:00–15:00
    for i, (la, lo) in enumerate(pts, 1):
        start = rng.choice([120, 120, 135, 150, 165])  # 12:00 .. 12:45
        nodes.append({"id": f"order-{i}", "name": f"Customer {i}", "lat": la, "lon": lo,
                      "demand": rng.choice([1, 1, 1, 2, 3]), "ready": start, "due": start + 60,
                      "service": 3})
    return {
        "name": f"jaipur-tiffin-{orders}-s{seed}",
        "family": "jaipur-simulated",
        "simulated": True,
        "note": "SIMULATED orders on real OpenStreetMap roads (© OpenStreetMap contributors)",
        "time_unit": "minutes after 10:00",
        "distance_unit": "metres",
        "nodes": nodes,
        "num_vehicles": vehicles,
        "capacity": capacity,
        "distance": "haversine",
        "distance_matrix": dist,
        "time_matrix": time,
    }


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--orders", type=int, default=60)
    p.add_argument("--vehicles", type=int, default=4)
    p.add_argument("--capacity", type=int, default=25)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--speed", type=float, default=20.0, help="km/h")
    a = p.parse_args(argv)
    inst = make_instance(a.orders, a.vehicles, a.capacity, a.seed, a.speed)
    out = DIR / f"tiffin_{a.orders}_s{a.seed}.json"
    out.write_text(json.dumps(inst))
    print(f"wrote {out} (SIMULATED)")


if __name__ == "__main__":
    main()

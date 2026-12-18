"""Seeded random instance generator (used by scaling experiments and tests)."""
from __future__ import annotations

import math
import random


def random_instance(n: int, seed: int, tw: str = "medium", capacity: float = 200.0,
                    vehicles: int | None = None, size: float = 100.0) -> dict:
    """Random CVRPTW with n customers in a size x size square, depot in the centre.

    tw: "none" (no windows), "loose", "medium" or "tight". Windows are always
    reachable from the depot so a feasible solution exists (one route per customer).
    """
    rng = random.Random(seed)
    horizon = 4 * size * 2.5 + 10 * n ** 0.5 * 10
    width = {"loose": horizon / 2, "medium": horizon / 6, "tight": horizon / 15}.get(tw)
    nodes = [{"id": "0", "x": size / 2, "y": size / 2, "demand": 0, "ready": 0,
              "due": horizon if tw != "none" else 1e9, "service": 0}]
    for i in range(1, n + 1):
        x, y = rng.uniform(0, size), rng.uniform(0, size)
        reach = math.hypot(x - size / 2, y - size / 2)
        svc = 10.0
        if tw == "none":
            ready, due = 0.0, 1e9
        else:
            latest_ok = horizon - svc - reach
            ready = rng.uniform(reach, max(reach, latest_ok - width))
            due = min(ready + width, latest_ok)
            ready = min(ready, due)
        nodes.append({"id": str(i), "x": x, "y": y, "demand": float(rng.randint(1, 30)),
                      "ready": ready, "due": due, "service": svc})
    return {
        "name": f"rand-{n}-{tw}-s{seed}",
        "family": "random",
        "nodes": nodes,
        "num_vehicles": vehicles if vehicles is not None else n,
        "capacity": capacity,
        "distance": "euclidean",
        "rounding": "none",
    }

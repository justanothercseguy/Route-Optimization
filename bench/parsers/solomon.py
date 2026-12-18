"""Parser for Solomon VRPTW instances (original .txt format).

Format (Solomon 1987; files from the SINTEF TOP page):

    C101
    VEHICLE
    NUMBER     CAPACITY
      25         200
    CUSTOMER
    CUST NO.  XCOORD.  YCOORD.  DEMAND  READY TIME  DUE DATE  SERVICE TIME
        0       40        50       0        0        1236         0
        1       45        68      10      912         967        90
    ...

Customer 0 is the depot. Distances are Euclidean and, by the convention used for
the best-known solutions on the SINTEF page, *not* rounded (double precision);
travel time equals distance.
"""
from __future__ import annotations

from pathlib import Path


def parse_solomon(path: str | Path) -> dict:
    lines = [ln.strip() for ln in Path(path).read_text().splitlines() if ln.strip()]
    name = lines[0]
    num_vehicles = capacity = None
    nodes = []
    i = 1
    while i < len(lines):
        up = lines[i].upper()
        if up.startswith("VEHICLE"):
            # next line is the header, then "number capacity"
            vals = lines[i + 2].split()
            num_vehicles, capacity = int(vals[0]), float(vals[1])
            i += 3
            continue
        if up.startswith("CUSTOMER"):
            i += 2  # skip header row
            while i < len(lines):
                parts = lines[i].split()
                if len(parts) < 7:
                    break
                cid, x, y, dem, ready, due, svc = parts[:7]
                nodes.append({
                    "id": cid, "x": float(x), "y": float(y), "demand": float(dem),
                    "ready": float(ready), "due": float(due), "service": float(svc),
                })
                i += 1
            continue
        i += 1
    if num_vehicles is None or not nodes:
        raise ValueError(f"{path}: not a Solomon instance")
    return {
        "name": name,
        "family": "solomon",
        "nodes": nodes,
        "num_vehicles": num_vehicles,
        "capacity": capacity,
        "distance": "euclidean",
        "rounding": "none",
    }

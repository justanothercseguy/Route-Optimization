"""Parser for CVRPLIB / VRPLIB files (TSPLIB-style), e.g. the X set or E-n22-k4.

    NAME : E-n22-k4
    TYPE : CVRP
    DIMENSION : 22
    EDGE_WEIGHT_TYPE : EUC_2D
    CAPACITY : 6000
    NODE_COORD_SECTION
    1 145 215
    ...
    DEMAND_SECTION
    1 0
    ...
    DEPOT_SECTION
    1
    -1
    EOF

Also reads the VRPTW variant (TIME_WINDOW_SECTION, SERVICE_TIME / SERVICE_TIME_SECTION).
For EUC_2D the CVRPLIB convention is to round each distance to the nearest
integer — we pass "rounding": "round" so our objective matches the published
best-known solutions. Best-known values come from the matching .sol file
("Cost <value>"), never typed by hand.
"""
from __future__ import annotations

import re
from pathlib import Path


def parse_vrplib(path: str | Path) -> dict:
    text = Path(path).read_text()
    spec: dict[str, str] = {}
    sections: dict[str, list[list[str]]] = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line == "EOF":
            continue
        if line.endswith("_SECTION"):
            current = line
            sections[current] = []
            continue
        m = re.match(r"^([A-Z_]+)\s*:\s*(.*)$", line)
        if m and not line[0].isdigit():
            spec[m.group(1)] = m.group(2).strip()
            current = None
            continue
        if current:
            sections[current].append(line.split())

    coords = {int(r[0]): (float(r[1]), float(r[2])) for r in sections.get("NODE_COORD_SECTION", [])}
    demands = {int(r[0]): float(r[1]) for r in sections.get("DEMAND_SECTION", [])}
    tws = {int(r[0]): (float(r[1]), float(r[2])) for r in sections.get("TIME_WINDOW_SECTION", [])}
    svc_sec = {int(r[0]): float(r[1]) for r in sections.get("SERVICE_TIME_SECTION", [])}
    default_svc = float(spec.get("SERVICE_TIME", 0))
    depots = [int(r[0]) for r in sections.get("DEPOT_SECTION", []) if int(r[0]) > 0] or [1]
    depot = depots[0]
    ids = sorted(coords)
    ids.remove(depot)
    order = [depot] + ids  # depot first, as the solver expects

    nodes = []
    for k in order:
        x, y = coords[k]
        ready, due = tws.get(k, (0.0, 1e9))
        nodes.append({
            "id": str(k), "x": x, "y": y, "demand": demands.get(k, 0.0),
            "ready": ready, "due": due,
            "service": 0.0 if k == depot else svc_sec.get(k, default_svc),
        })
    name = spec.get("NAME", Path(path).stem)
    n_customers = len(nodes) - 1
    vehicles = int(spec["VEHICLES"]) if "VEHICLES" in spec else None
    if vehicles is None:
        m = re.search(r"-k(\d+)", name)
        # The CVRPLIB objective is distance only; the fleet is effectively unlimited.
        vehicles = n_customers if not m else max(int(m.group(1)), n_customers)
    rounding = "round" if spec.get("EDGE_WEIGHT_TYPE", "EUC_2D") == "EUC_2D" else "none"
    is_tw = "TIME_WINDOW_SECTION" in sections
    if is_tw:
        # VRPLIB versions of Solomon instances are often scaled; keep as given.
        rounding = "none"
    return {
        "name": name,
        "family": "vrplib-tw" if is_tw else "cvrplib",
        "nodes": nodes,
        "num_vehicles": vehicles,
        "capacity": float(spec.get("CAPACITY", 1e18)),
        "distance": "euclidean",
        "rounding": rounding,
    }


def read_solution_cost(path: str | Path) -> float | None:
    """Read 'Cost X' from a CVRPLIB .sol file (the best-known value)."""
    p = Path(path)
    if not p.exists():
        return None
    for line in p.read_text().splitlines():
        m = re.match(r"^\s*Cost\s+([0-9.]+)", line, re.IGNORECASE)
        if m:
            return float(m.group(1))
    return None

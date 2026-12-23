"""Turn a friendly delivery plan (depot + orders with clock-time windows) into a
solver instance, and turn the solver's answer back into per-driver schedules."""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

from bench.vrp_io import haversine_m, solve, solve_best, solve_variants, validate
from roads import areas

DEPOT_ID = "__depot__"  # solver id of the depot; inside a route it means "back to reload"

EXTRA_SHIFT_MIN = (60, 120)  # longer shifts tried when orders do not fit


class Point(BaseModel):
    name: str = "Depot"
    lat: float
    lon: float


class Order(BaseModel):
    id: str
    name: str = ""
    address: str = ""
    lat: float
    lon: float
    demand: float = 1
    window_start: str | None = None  # "HH:MM"
    window_end: str | None = None
    service_min: float = 3


class Kitchen(Point):
    vehicles: int = Field(1, ge=1, description="vehicles available here (an upper limit set by the user)")


class PlanRequest(BaseModel):
    name: str = "Today's deliveries"
    depot: Point
    extra_kitchens: list[Kitchen] = Field([], description="more kitchens, each with its own scooters; "
                                                          "`depot` and `vehicles` are the first one")
    orders: list[Order]
    vehicles: int = Field(3, ge=1, description="vehicles available: the plan uses at most this many")
    vehicle_name: str = Field("scooter", min_length=1, max_length=30, description="what they are, e.g. scooter, van")
    capacity: float = Field(25, gt=0)
    speed_kmh: float = Field(20, gt=0)
    day_start: str = "09:00"
    day_end: str = "20:00"
    multi_trip: bool = Field(True, description="scooters may return to the depot, reload and go out again")
    reload_min: float = Field(10, ge=0, description="minutes at the depot between two trips")
    detour_factor: float = Field(1.3, ge=1.0, description="road km ≈ straight-line km × factor")
    late_ok: bool = Field(True, description="an order that can't make its promised time still goes out, late, "
                                            "on a later trip, if it can be delivered before the shift ends")
    traffic_aware: bool = Field(True, description="use time-of-day traffic (rush hours) when planning")
    algo: str = "savings+ls+rr"
    time_limit: float = Field(2.0, gt=0, le=60)
    seed: int = 1


def to_min(hhmm: str) -> float:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def to_hhmm(minutes: float) -> str:
    m = int(round(minutes))
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


def travel_model(pts: list[tuple[float, float]], plan: PlanRequest, conditions: dict | None,
                 rel_from: float = 0.0, rel_to: float | None = None) -> tuple[list, list, list | None, str]:
    """Distances, a static time matrix, and (if traffic-aware) time slots for the solver.

    rel_from/rel_to: planning window in minutes after day_start.
    Returns (dist_m, time_min, slots, description); slots = [{"start", "time_matrix"}, ...]
    with starts in minutes after day_start, or None for static travel times.

    With a road graph: distances avoid closed roads; each slot's times come from a
    Dijkstra run on the roads with that slot's factors (rush-hour profile per road class,
    slow-road events, learned speeds for that hour, live traffic). So traffic can change
    not only how long a trip takes but which streets it uses.
    Without a road graph: straight-line × detour, scaled by a city-wide profile.
    """
    from roads.traffic_profile import CITY_CLASS, breakpoints, multiplier
    m_per_min = plan.speed_kmh * 1000 / 60
    t0 = to_min(plan.day_start)
    rel_to = (to_min(plan.day_end) - t0) if rel_to is None else rel_to
    cond = conditions or {}
    graph = road_graph(plan, conditions)
    slots = None
    if graph:
        from roads.conditions import build_modifiers
        from roads.road_matrix import road_matrix
        dist, _ = road_matrix(graph, pts, cond.get("dist_mods"))
        dist = [[round(d, 1) for d in row] for row in dist]  # 10 cm; keeps the JSON small
        if plan.traffic_aware:
            learned = cond.get("learned", [])
            hourly = any(r.get("hour", -1) >= 0 for r in learned)

            def slot(b: float) -> dict:
                mods = build_modifiers(cond.get("events", []), learned, cond.get("traffic"), True, minute_of_day=b, graph=graph)
                eff, _ = road_matrix(graph, pts, mods)
                return {"start": b - t0, "time_matrix": [[round(d / m_per_min, 3) for d in row] for row in eff]}

            with ThreadPoolExecutor(max_workers=4) as pool:  # one solver process per time slot
                slots = list(pool.map(slot, breakpoints(t0 + rel_from, t0 + rel_to, extra_hourly=hourly)))
            tm = slots[0]["time_matrix"]
            desc = f"road, traffic by time of day ({len(slots)} time slots)"
        else:
            eff, _ = road_matrix(graph, pts, cond.get("time_mods")) if cond.get("time_mods") else (dist, None)
            tm = [[d / m_per_min for d in row] for row in eff]
            desc = "road, no traffic"
        n_ev = len(cond.get("events", []))
        if n_ev:
            desc += f", {n_ev} road events"
        return dist, tm, slots, desc
    dist = [[haversine_m(*a, *b) * plan.detour_factor for b in pts] for a in pts]
    base = [[d / m_per_min for d in row] for row in dist]
    if plan.traffic_aware:
        slots = [{"start": b - t0, "time_matrix": [[x * multiplier(CITY_CLASS, b) for x in row] for row in base]}
                 for b in breakpoints(t0 + rel_from, t0 + rel_to)]
        return dist, slots[0]["time_matrix"], slots, f"straight-line x detour, city traffic profile ({len(slots)} slots)"
    return dist, base, None, "straight-line x detour, no traffic"


def build_instance(plan: PlanRequest, conditions: dict | None = None) -> dict:
    """Times become minutes after day_start. Distances in metres.

    Real road distances when the street map for this place is there (roads/areas.py);
    otherwise straight-line distance × detour_factor.
    """
    t0 = to_min(plan.day_start)
    pts = [(plan.depot.lat, plan.depot.lon)] + [(o.lat, o.lon) for o in plan.orders]
    horizon = to_min(plan.day_end) - t0
    # Traffic slots reach past the end of the day so that longer shifts can be tried too.
    dist, tm, slots, dist_type = travel_model(pts, plan, conditions, rel_to=horizon + max(EXTRA_SHIFT_MIN))
    nodes = [{"id": DEPOT_ID, "lat": plan.depot.lat, "lon": plan.depot.lon, "demand": 0,
              "ready": 0, "due": horizon, "service": 0}]
    for o in plan.orders:
        ready = to_min(o.window_start) - t0 if o.window_start else 0
        due = to_min(o.window_end) - t0 if o.window_end else horizon
        nodes.append({"id": o.id, "lat": o.lat, "lon": o.lon, "demand": o.demand,
                      "ready": max(0, ready), "due": due, "service": o.service_min})
    inst = {"name": plan.name, "nodes": nodes, "num_vehicles": plan.vehicles,
            "capacity": plan.capacity, "distance": "haversine", "distance_matrix": dist,
            "time_matrix": tm, "distance_type": dist_type,
            "multi_trip": plan.multi_trip, "reload_time": plan.reload_min}
    if slots and len(slots) > 1:
        inst["time_slots"] = slots
    return inst


FAR_FROM_ROAD_M = 300  # a stop further than this from the road map is flagged


def map_points(plan: PlanRequest) -> tuple[list, list]:
    """(kitchens, orders) as plain points: what roads/areas.py needs to find the right map."""
    return [(p.depot.lat, p.depot.lon) for p in per_kitchen(plan)], [(o.lat, o.lon) for o in plan.orders]


def road_graph(plan: PlanRequest, conditions: dict | None) -> Path | None:
    """Street map for this plan. The API looks it up once and passes it on in `conditions`, so
    that every step of one plan uses the same map."""
    if conditions and "graph" in conditions:
        return conditions["graph"]
    return areas.graph_for(*map_points(plan))


def ids_with_reloads(details: list[dict], reloads: list[dict]) -> list[str]:
    """Order ids of one scooter's day, with DEPOT_ID wherever it returns to reload."""
    at = {r["before_stop"] for r in reloads}
    out = []
    for i, d in enumerate(details):
        if i in at:
            out.append(DEPOT_ID)
        out.append(d["id"])
    return out


def per_kitchen(plan: PlanRequest) -> list[PlanRequest]:
    """The same plan seen from each kitchen: its location and its own scooters."""
    places = [(plan.depot, plan.vehicles)] + [(k, k.vehicles) for k in plan.extra_kitchens]
    return [plan.model_copy(update={"depot": p, "vehicles": v, "extra_kitchens": []}) for p, v in places]


def solve_plan(plan: PlanRequest, conditions: dict | None, algo: str | None = None,
               start: list[tuple[int, list[str]]] | None = None, explain: bool = False) -> tuple[dict, dict]:
    """Solve a plan with one or more kitchens. Returns (instance of the first kitchen, solution).

    "Cluster first, route second": every order goes to its nearest kitchen, then each kitchen
    is an ordinary one-depot problem and they are solved side by side. Orders that do not fit
    at their kitchen are offered to the next nearest one, as long as that gets more delivered.
    Simple and fast; the price is that an order near the border always goes to the closest
    kitchen even when another kitchen's scooter happens to pass by.

    start: current routes as (kitchen, stop ids), for small changes to an existing plan.
    """
    subs = per_kitchen(plan)
    near = {o.id: sorted(range(len(subs)), key=lambda k: haversine_m(subs[k].depot.lat, subs[k].depot.lon, o.lat, o.lon))
            for o in plan.orders}
    home = {oid: ks[0] for oid, ks in near.items()}
    for k, ids in start or []:
        home.update({i: k for i in ids if i in home and k < len(subs)})

    def solve_one(k: int, assigned: dict, first: list[list[str]] | None):
        p = subs[k].model_copy(update={"orders": [o for o in plan.orders if assigned[o.id] == k]})
        if not p.orders:
            return p, None, None
        inst = build_instance(p, conditions)
        index = {o.id: i + 1 for i, o in enumerate(p.orders)} | {DEPOT_ID: 0}
        initial = None if first is None else {"routes": [[index[s] for s in r if s in index] for r in first]}
        if (algo or plan.algo) == "ortools":  # second yardstick only, see api/ortools_baseline.py
            from api import ortools_baseline
            return p, inst, ortools_baseline.solve(inst, plan.time_limit)
        sol = solve_best(inst, algo or plan.algo, plan.time_limit, plan.seed, initial)
        # Second, independent check of the finished plan: the Python validator replays every
        # scooter's day (travel, waiting, windows, boxes, reloads, shift end) without sharing any
        # code with the C++ solver. Left-out orders are reported separately, not as errors.
        sol["on_time"] = {"distance": sol["distance"], "unassigned": len(sol["unassigned"])}
        if p.late_ok and sol["unassigned"]:
            strict, missed = inst, list(sol["unassigned"])
            inst, sol = _deliver_late(p, inst, sol, algo or plan.algo)
            if inst is not strict:  # kept for the "how to get them there on time" suggestions
                sol["_strict"] = (strict, missed, set(sol["unassigned"]))
        _, errs, _ = validate(inst, sol["routes"])
        sol["python_check"] = [e for e in errs if not (e.startswith("customer") and e.endswith("0 times"))]
        return p, inst, sol

    def left(parts) -> set[str]:
        return {i for _, _, s in parts if s for i in s["unassigned"]}

    first = [[ids for j, ids in start if j == k] for k in range(len(subs))] if start is not None else [None] * len(subs)
    with ThreadPoolExecutor(max_workers=4) as pool:
        parts = list(pool.map(lambda k: solve_one(k, home, first[k]), range(len(subs))))
        for turn in range(1, len(subs)):  # second chance at the next nearest kitchen
            out = left(parts)
            if not out:
                break
            moved = home | {i: near[i][turn] for i in out}
            retry = list(pool.map(lambda k: solve_one(k, moved, None), range(len(subs))))
            if len(left(retry)) < len(out):
                home, parts = moved, retry

    done = [(k, *part) for k, part in enumerate(parts) if part[2]]
    sols = [s for *_, s in done]
    merged = {"route_ids": [r for s in sols for r in s["route_ids"]],
              "route_details": [dict(d, kitchen=k) for k, _, _, s in done for d in s["route_details"]],
              "distance": sum(s["distance"] for s in sols), "vehicles": sum(s["vehicles"] for s in sols),
              "feasible": all(s["feasible"] for s in sols), "errors": [e for s in sols for e in s["errors"]],
              "unassigned": [i for s in sols for i in s["unassigned"]],
              "on_time": {"distance": sum(s.get("on_time", s)["distance"] for s in sols),
                          "unassigned": sum(s["on_time"]["unassigned"] if "on_time" in s else len(s["unassigned"]) for s in sols)},
              "algorithm": sols[0]["algorithm"], "runtime_ms": max(s["runtime_ms"] for s in sols),
              "checks": {"engine_errors": [e for s in sols for e in s["errors"] if not e.endswith("is not visited")],
                         "python_errors": [e for s in sols for e in s.get("python_check", [])],
                         "python_ran": all("python_check" in s for s in sols)}}
    if explain:  # which orders were left out and why, and what would fix it
        merged["left_out"], merged["suggestions"] = [], []
        for _, p, inst, s in done:
            out = unassigned_orders(p, inst, [{"stops": [{"id": i} for i in ids]} for ids in s["route_ids"]])
            where = f" at {p.depot.name}" if len(subs) > 1 else ""
            merged["left_out"] += out
            merged["suggestions"] += [t + where for t in suggest_fixes(p, inst, out)]
            if "_strict" in s:  # orders that go out late: what would get them there on time
                strict, missed, still_out = s["_strict"]
                merged.setdefault("late_suggestions", [])
                merged["late_suggestions"] += [t + where for t in suggest_fixes(
                    p, strict, [{"id": i, "reason": "still_out" if i in still_out else "no_time"} for i in missed])]
    return done[0][2], merged


def _sub_instance(inst: dict, keep: list[int]) -> dict:
    """The same instance cut down to the nodes in keep (keep[0] must be the depot, 0)."""
    cut = lambda M: [[M[a][b] for b in keep] for a in keep]  # noqa: E731
    out = dict(inst, nodes=[dict(inst["nodes"][i]) for i in keep], distance_matrix=cut(inst["distance_matrix"]),
               time_matrix=cut(inst["time_matrix"]))
    if "time_slots" in inst:
        out["time_slots"] = [dict(sl, time_matrix=cut(sl["time_matrix"])) for sl in inst["time_slots"]]
    return out


def _deliver_late(p: PlanRequest, inst: dict, sol: dict, algo: str) -> tuple[dict, dict]:
    """Second pass for the orders the on-time plan had to leave out: the scooters come back to
    the kitchen, reload and take them out on extra trips, late, as long as they are back by
    the end of the shift.

    The on-time plan is not touched: the extra trips are added after each scooter's last
    trip, so no order that was on time becomes late or is dropped to make room. Scooters are
    filled in the order they come back (an unused scooter is free from the start); for each
    one the solver plans the extra trips from the leftovers, with the promised times moved to
    the end of the shift. describe() marks those orders as late."""
    nodes, horizon = inst["nodes"], inst["nodes"][0]["due"]
    index = {n["id"]: i for i, n in enumerate(nodes)}
    # An order promised for before the shift starts is not a late order but a wrong time: it
    # stays out and is reported as outside the shift.
    left = [i for i in range(1, len(nodes)) if nodes[i]["id"] in set(sol["unassigned"]) and nodes[i]["due"] >= 0]
    routes = [list(r) for r in sol["routes"]]
    free = [(d["return_time"] + p.reload_min, k) for k, d in enumerate(sol["route_details"])]
    free += [(0.0, len(routes) + j) for j in range(inst["num_vehicles"] - len(routes))]
    budget = max(0.5, p.time_limit / 2 / max(1, len(free)))
    for leave, k in sorted(free):
        if not left or leave >= horizon:
            continue
        sub = _sub_instance(inst, [0, *left])
        sub["nodes"][0]["ready"] = leave
        for n in sub["nodes"][1:]:
            n["due"] = max(n["due"], horizon)
        sub["num_vehicles"] = 1
        try:
            extra = solve_best(sub, algo.replace("initial", "regret3"), budget, p.seed)
        except Exception:  # noqa: BLE001 — keep what we have
            break
        if not extra["routes"]:
            continue
        trips = [0 if c == 0 else left[c - 1] for c in extra["routes"][0]]
        if k < len(routes):
            routes[k] += [0, *trips]
        else:
            routes.append(trips)
        done = {c for c in trips if c}
        left = [c for c in left if c not in done]
    if len(left) == len(sol["unassigned"]):
        return inst, sol
    added = {nodes[c]["id"] for r in routes for c in r if c} & set(sol["unassigned"])
    relaxed = dict(inst, nodes=[dict(n, due=max(n["due"], horizon)) if n["id"] in added else n for n in nodes])
    # Replay the joined routes in the solver (no search) to get the schedule and its checks.
    # Only the routed orders go in, so the replay has nothing to add and nothing to swap.
    keep = [0, *sorted({c for r in routes for c in r if c})]
    at = {c: i for i, c in enumerate(keep)}
    late = solve(_sub_instance(relaxed, keep), "initial", 1.0, p.seed, {"routes": [[at[c] for c in r] for r in routes]})
    served = {st["id"] for d in late["route_details"] for st in d["stops"]}
    planned = {n["id"] for n in nodes[1:]} - set(sol["unassigned"])
    if late["unassigned"] or not planned <= served:
        return inst, sol  # should not happen; the on-time plan is the safe answer
    late["routes"] = [[keep[c] for c in r] for r in late["routes"]]
    late["unassigned"] = [n["id"] for n in nodes[1:] if n["id"] not in served]
    late["feasible"] = late["feasible"] and not late["unassigned"]
    late["on_time"] = sol["on_time"]
    late["algorithm"] = sol["algorithm"]
    return relaxed, late


def describe(plan: PlanRequest, solution: dict, conditions: dict | None = None,
             draw: bool = True) -> list[dict]:
    """Driver-friendly schedule: stops with clock times, load and map coordinates.

    `legs` has one polyline per drive to a stop, plus the drive home. When the scooter
    reloads before stop i (listed in `reloads`), legs[i] goes previous stop -> depot ->
    stop i, and `split` is the index of the depot on that polyline. After a live re-plan,
    `here` says where the scooter was at that moment (same idea: `split` on legs[before_stop]).
    With a road graph the legs follow the streets (A* in the C++ solver);
    otherwise they are straight lines and `geometry` says so.
    """
    t0 = to_min(plan.day_start)
    by_id = {o.id: o for o in plan.orders}
    homes = [p.depot for p in per_kitchen(plan)]
    out = []
    for k, det in enumerate(solution.get("route_details", [])):
        home = homes[det.get("kitchen", 0)]
        depot = [home.lat, home.lon]
        reloads = det.get("reloads", [])
        stops = []
        for i, s in enumerate(det["stops"]):
            o = by_id[s["id"]]
            late = bool(o.window_end) and s["start"] > to_min(o.window_end) - t0 + 1e-6
            stops.append({"id": o.id, "name": o.name or o.id, "address": o.address, "lat": o.lat,
                          "lon": o.lon, "demand": o.demand, "arrival": to_hhmm(t0 + s["arrival"]),
                          "service_start": to_hhmm(t0 + s["start"]),
                          "window": [o.window_start, o.window_end], "load_after": s["load"],
                          "trip": 1 + sum(r["before_stop"] <= i for r in reloads),
                          # minutes after day_start, for the animation
                          "arrival_min": s["arrival"], "start_min": s["start"],
                          "service_min": o.service_min, "late": late})
        # every point driven through: depot, stops (with the depot again at each reload), depot
        here = det.get("here")
        # leg_of[j] = (which stop the drive path[j] -> path[j+1] is for, what path[j+1] is)
        path, leg_of = [depot], []
        for i, s in enumerate(stops):
            if any(r["before_stop"] == i for r in reloads):
                path.append(depot)
                leg_of.append((i, "reload"))
            if here and here["before_stop"] == i:
                path.append(list(here["pos"]))
                leg_of.append((i, "here"))
            path.append([s["lat"], s["lon"]])
            leg_of.append((i, "stop"))
        path.append(depot)
        leg_of.append((len(stops), "home"))
        out.append({"driver": k + 1, "kitchen": det.get("kitchen", 0), "kitchen_name": home.name, "stops": stops, "distance_km": round(det["distance"] / 1000, 2),
                    "load": det["load"], "start": plan.day_start,
                    "return": to_hhmm(t0 + det["return_time"]), "return_min": det["return_time"],
                    "trips": len(reloads) + 1,
                    "reloads": [{"before_stop": r["before_stop"], "arrival_min": r["arrival"], "leave_min": r["leave"],
                                 "arrival": to_hhmm(t0 + r["arrival"]), "leave": to_hhmm(t0 + r["leave"])}
                                for r in reloads],
                    "here": dict(here) if here else None,
                    "path": path, "_leg_of": leg_of})
    graph = road_graph(plan, conditions) if draw else None
    geoms = None
    if graph and out:
        try:
            from roads.road_matrix import road_paths
            geoms = road_paths(graph, [[tuple(p) for p in r["path"]] for r in out],
                               (conditions or {}).get("time_mods"))
        except Exception:  # noqa: BLE001 — never fail a plan because of drawing
            geoms = None
    for i, r in enumerate(out):
        leg_of = r.pop("_leg_of")
        raw = geoms[i]["legs"] if geoms else [[a, b] for a, b in zip(r["path"], r["path"][1:])]
        r["geometry"] = "road" if geoms else "straight"
        r["leg_nodes"] = geoms[i]["leg_nodes"] if geoms else []
        legs: list[list] = [[] for _ in range(len(r["stops"]) + 1)]
        split = {}
        for (target, kind), line in zip(leg_of, raw):
            legs[target] = legs[target] + (line[1:] if legs[target] else line)
            split[target, kind] = len(legs[target]) - 1
        r["legs"] = legs
        for rl in r["reloads"]:
            rl["split"] = split.get((rl["before_stop"], "reload"), 0)
        if r["here"]:
            r["here"]["split"] = split[r["here"]["before_stop"], "here"]
        far = set()
        for j, d in enumerate(geoms[i]["snap_m"] if geoms else []):
            if j > 0 and leg_of[j - 1][1] == "stop" and d > FAR_FROM_ROAD_M:
                far.add(r["stops"][leg_of[j - 1][0]]["id"])
        r["far_from_road"] = sorted(far)
    return out


def unassigned_orders(plan: PlanRequest, inst: dict, routes: list[dict]) -> list[dict]:
    """Orders in no route, with the reason. A stop that fails even with a scooter to itself
    (checked with the independent validator) has a problem of its own; the rest ran out of time."""
    planned = {s["id"] for r in routes for s in r["stops"]}
    out = []
    for i, o in enumerate(plan.orders, start=1):
        if o.id in planned:
            continue
        if (o.window_end and to_min(o.window_end) < to_min(plan.day_start)) or \
                (o.window_start and to_min(o.window_start) > to_min(plan.day_end)):
            why = "outside_shift"
        elif o.demand > plan.capacity:
            why = "too_big"
        elif any(not e.startswith("customer") for e in validate(inst, [[i]])[1]):
            why = "unreachable"
        else:
            why = "no_time"
        out.append({"id": o.id, "name": o.name or o.id, "address": o.address, "lat": o.lat, "lon": o.lon,
                    "demand": o.demand, "window": [o.window_start, o.window_end], "reason": why})
    return out


def suggest_fixes(plan: PlanRequest, inst: dict, unassigned: list[dict]) -> list[str]:
    """What would get the left-out orders delivered? Each suggestion was tried by solving the
    changed plan, so it is only given when it really worked. Orders that can't be served by
    any scooter are ignored here (they need their own fix)."""
    hopeless = {u["id"] for u in unassigned if u["reason"] != "no_time"}
    if len(hopeless) == len(unassigned):
        return []
    v = plan.vehicle_name.lower()
    trials = [("scooters", f"add {k} more {v}{'s' if k > 1 else ''}", {"vehicles": plan.vehicles + k})
              for k in (1, 2, 3)]
    for extra in EXTRA_SHIFT_MIN:
        end = to_min(plan.day_end) + extra
        if end < 24 * 60:
            trials.append(("shift", f"let the {v}s come back by {to_hhmm(end)}", {"extend-shift": extra}))
    for f in (1.5, 2):
        cap = math.ceil(plan.capacity * f)
        trials.append(("capacity", f"carry {cap} per trip instead of {plan.capacity:g}", {"capacity": cap}))
    sols = solve_variants(inst, [t[2] for t in trials], "savings+ls", max(2.0, min(plan.time_limit, 5.0)), plan.seed)
    out, seen = [], set()
    for (kind, text, _), sol in zip(trials, sols):
        if kind not in seen and set(sol["unassigned"]) <= hopeless:  # smallest change of each kind that works
            seen.add(kind)
            out.append(text)
    return out


def replan_live(plan: PlanRequest, routes: list[dict], now_min: float, done_ids: set[str] | None,
                positions: dict[int, tuple[float, float]], conditions: dict | None,
                time_limit: float, solve_fn) -> dict:
    """Mid-day re-plan after a road is blocked / slowed (or anything else changes).

    Each scooter keeps the parcels it already carries (realistic: they're on board), so
    every scooter is re-planned separately, in two parts:
      1. the rest of the trip it is on: from where it is now, ending at the depot;
      2. its later trips, which have not been loaded yet: a one-scooter multi-trip problem
         that starts when part 1 is back and reloaded.

    Trick for part 1: our solver's routes start and end at node 0. We let node 0 mean
    "here, now" when leaving and "the depot" when returning, by using an asymmetric matrix:
    row 0 = travel from the current position, column 0 = travel to the depot.
    Node 0's ready time is `now`, so all times come out as clock times.
    Returns a solution dict in the solver's format (route_ids / route_details); its distance
    is what is still ahead (see measure_day).
    """
    now = max(now_min, 0.0)
    subs = per_kitchen(plan)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(
            lambda kr: _replan_scooter(subs[kr[1]["kitchen"]], kr[1], now, done_ids, positions.get(kr[0]), conditions,
                                       time_limit, solve_fn), enumerate(routes)))
    sol = _live_solution([det for det, _, _ in results], max((ms for *_, ms in results), default=0.0))
    sol["errors"] = [f"{plan.vehicle_name.lower()} {k + 1}: some deliveries will be late" for k, (_, late, _) in enumerate(results) if late]
    sol["feasible"] = not sol["errors"]
    return sol


def _live_solution(details: list[dict], runtime_ms: float) -> dict:
    return {"route_ids": [ids_with_reloads(d["stops"], d["reloads"]) for d in details], "route_details": details,
            "distance": sum(d["distance"] for d in details), "vehicles": len(details), "feasible": True,
            "errors": [], "algorithm": "live-replan", "runtime_ms": runtime_ms}


def change_live(plan: PlanRequest, routes: list[dict], details: list[dict], now: float, cancel: set[str],
                add: list[Order], positions: dict[int, tuple[float, float]], conditions: dict | None,
                time_limit: float, solve_fn) -> dict:
    """Orders cancelled or added while the scooters are out. Nothing already delivered changes.

    Cancelled: only the scooter that carries the order is re-planned.
    Added: the box is still in the kitchen, so it can only go on a trip that has not left yet.
    Every scooter (also one that is not in use) tries it as part of its next trip, and the one
    that delivers it soonest without making anybody late takes it.
    Edited (same id in both): if the box is already on a scooter, that scooter just gets the new
    address; otherwise it is a cancelled order plus an added one.

    `plan` already has the added orders; `details` are the current schedules in solver format.
    """
    subs = per_kitchen(plan)
    routes, details, runtime = [dict(r) for r in routes], list(details), 0.0

    def replan(k: int, route: dict):
        return _replan_scooter(subs[route["kitchen"]], route, now, None, positions.get(k), conditions,
                               time_limit, solve_fn)

    def keep(k: int, route: dict, det: dict):
        new = describe(plan, {"route_details": [det]}, None, draw=False)[0]
        if k == len(routes):
            routes.append(new)
            details.append(det)
        else:
            routes[k], details[k] = new, det

    with ThreadPoolExecutor(max_workers=4) as pool:
        hit = [k for k, r in enumerate(routes) if any(s["id"] in cancel for s in r["stops"])]
        edited = {o.id: o for o in add if o.id in cancel}
        for k in hit:
            r = routes[k]
            trips_out = 1 + sum(x["leave_min"] <= now for x in r["reloads"])
            kept = []
            for s in r["stops"]:
                if s["id"] not in cancel:
                    kept.append(s)
                elif s["id"] in edited and s["trip"] <= trips_out:  # on board
                    o = edited.pop(s["id"])
                    kept.append(dict(s, lat=o.lat, lon=o.lon))
                    add = [x for x in add if x.id != o.id]
            r["stops"] = kept
        for k, (det, _, ms) in zip(hit, pool.map(lambda k: replan(k, routes[k]), hit)):
            keep(k, routes[k], det)
            runtime = max(runtime, ms)

        left_out = []
        for o in add:
            tries = list(enumerate(routes))
            for j, p in enumerate(subs):  # a kitchen with a spare scooter
                if sum(r["kitchen"] == j for r in routes) < p.vehicles:
                    tries.append((len(routes), {"kitchen": j, "stops": [], "reloads": [], "return_min": -p.reload_min}))
            new_stop = {"id": o.id, "lat": o.lat, "lon": o.lon, "trip": 10 ** 6,  # a trip that has not left
                        "start_min": math.inf, "service_min": o.service_min}
            results = pool.map(lambda kr: replan(kr[0], dict(kr[1], stops=kr[1]["stops"] + [new_stop])), tries)
            due = to_min(o.window_end) - to_min(plan.day_start) if o.window_end else math.inf
            best = None
            for (k, r), (det, late, ms) in zip(tries, results):
                runtime = max(runtime, ms)
                at = next(s["start"] for s in det["stops"] if s["id"] == o.id)
                if at > due + 1e-6 or (late and not any(s["late"] for s in r["stops"])):
                    continue
                if best is None or at < best[0]:
                    best = (at, k, r, det)
            if best:
                keep(*best[1:])
            else:
                left_out.append({"id": o.id, "name": o.name or o.id, "address": o.address, "lat": o.lat, "lon": o.lon,
                                 "demand": o.demand, "window": [o.window_start, o.window_end], "reason": "no_time"})
    sol = _live_solution(details, runtime)
    sol["left_out"] = left_out
    return sol


def measure_day(plan: PlanRequest, sol: dict, conditions: dict | None) -> None:
    """After a change during the day the solver only knows the distance still ahead. Set each
    route's distance to the whole day's (driven + ahead): the sum over every drive of the day."""
    paths = [r["path"] for r in describe(plan, sol, conditions, draw=False)]
    graph = road_graph(plan, conditions)
    if graph:
        from roads.road_matrix import road_paths
        roads = road_paths(graph, [[tuple(p) for p in path] for path in paths], (conditions or {}).get("dist_mods"))
        metres = [sum(c or 0.0 for c in r["leg_cost"]) for r in roads]
    else:
        metres = [plan.detour_factor * sum(haversine_m(*a, *b) for a, b in zip(p, p[1:])) for p in paths]
    for det, m in zip(sol["route_details"], metres):
        det["distance"] = m
    sol["distance"] = sum(d["distance"] for d in sol["route_details"])


def _best(inst: dict, initial: dict, time_limit: float, solve_fn) -> tuple[dict, bool, float]:
    """(best one-scooter solution, was lateness needed, solver time)."""
    cands = [solve_fn(inst, "initial+ls+rr", time_limit, initial=initial),
             solve_fn(inst, "regret3+ls+rr", time_limit)]
    ok = [c for c in cands if c["feasible"] and c["vehicles"] == 1]
    late = not ok
    if late:  # someone will be late whatever we do: minimise distance, flag lateness
        relaxed = dict(inst, nodes=[dict(n, due=1e9) for n in inst["nodes"]])
        ok = [solve_fn(relaxed, "initial+ls+rr", time_limit, initial=initial)]
        cands += ok
    return min(ok, key=lambda c: c["distance"]), late, sum(c.get("runtime_ms", 0.0) for c in cands)


def _replan_scooter(plan, route, now, done_ids, position, conditions, time_limit, solve_fn):
    by_id = {o.id: o for o in plan.orders}
    t0 = to_min(plan.day_start)
    horizon = to_min(plan.day_end) - t0
    depot = (plan.depot.lat, plan.depot.lon)
    stops, old_reloads = route["stops"], route.get("reloads", [])
    if done_ids is None:
        done = [s for s in stops if s["start_min"] + s["service_min"] <= now]
    else:
        done = [s for s in stops if s["id"] in done_ids]
    done_set = {s["id"] for s in done}
    # Trip under way: the last one that has left the depot (or has a delivered stop).
    current = 1 + sum(r["leave_min"] <= now for r in old_reloads)
    current = max([current, *(s.get("trip", 1) for s in done)])
    todo = [s for s in stops if s["id"] not in done_set]
    remaining = [s for s in todo if s.get("trip", 1) <= current]
    later = [s for s in todo if s.get("trip", 1) > current]

    details = [{"id": s["id"], "arrival": s["arrival_min"], "start": s["start_min"], "load": s["load_after"]}
               for s in done]
    reloads = []
    for t, r in enumerate(old_reloads[:current - 1], start=1):
        before = sum(s.get("trip", 1) <= t for s in done)
        if before:
            reloads.append({"before_stop": before, "arrival": r["arrival_min"], "leave": r["leave_min"]})
    distance, late, runtime = 0.0, False, 0.0
    start_point = None
    return_time = route["return_min"]
    if current <= len(old_reloads):
        return_time = old_reloads[current - 1]["arrival_min"]  # back from the current trip

    def node(s, o):
        ready = to_min(o.window_start) - t0 if o.window_start else 0
        due = to_min(o.window_end) - t0 if o.window_end else horizon
        return {"id": o.id, "lat": o.lat, "lon": o.lon, "demand": o.demand, "ready": max(0, ready), "due": due,
                "service": o.service_min}

    if remaining:
        here = position
        if here is None:
            here = (done[-1]["lat"], done[-1]["lon"]) if done and done[-1].get("trip", 1) == current else depot
        if position is not None:
            start_point = {"before_stop": len(done), "at": now, "pos": list(here)}
        pts = [here] + [(s["lat"], s["lon"]) for s in remaining] + [depot]
        D, T, slots, _ = travel_model(pts, plan, conditions, rel_from=now)
        m = len(remaining)

        def remap(M):
            out = [list(M[a][:m + 1]) for a in range(m + 1)]
            for a in range(m + 1):
                out[a][0] = M[a][m + 1]  # "to node 0" = back to the depot
            out[0][0] = 0.0
            return out

        nodes = [{"id": "__here__", "lat": here[0], "lon": here[1], "demand": 0, "ready": now,
                  "due": max(horizon, now), "service": 0}] + [node(s, by_id[s["id"]]) for s in remaining]
        inst = {"name": "live-trip", "nodes": nodes, "num_vehicles": 1, "capacity": 1e18,
                "distance": "haversine", "distance_matrix": remap(D), "time_matrix": remap(T)}
        if slots and len(slots) > 1:
            inst["time_slots"] = [{"start": sl["start"], "time_matrix": remap(sl["time_matrix"])} for sl in slots]
        best, is_late, ms = _best(inst, {"routes": [list(range(1, m + 1))]}, time_limit, solve_fn)
        late, runtime = late or is_late, runtime + ms
        det = best["route_details"][0]
        base_load = sum(by_id[s["id"]].demand for s in done if s.get("trip", 1) == current)
        details += [{"id": st["id"], "arrival": st["arrival"], "start": st["start"],
                     "load": base_load + st["load"]} for st in det["stops"]]
        return_time = det["return_time"]
        distance += best["distance"]

    if later:
        planned_leave = (old_reloads[current - 1]["leave_min"] if current <= len(old_reloads)
                         else return_time + plan.reload_min)
        leave = return_time + plan.reload_min if remaining else max(now, planned_leave)
        pts = [depot] + [(s["lat"], s["lon"]) for s in later]
        D, T, slots, _ = travel_model(pts, plan, conditions, rel_from=leave, rel_to=max(horizon, leave + 1))
        nodes = [{"id": DEPOT_ID, "lat": depot[0], "lon": depot[1], "demand": 0, "ready": leave,
                  "due": max(horizon, leave), "service": 0}] + [node(s, by_id[s["id"]]) for s in later]
        inst = {"name": "live-later", "nodes": nodes, "num_vehicles": 1, "capacity": plan.capacity,
                "multi_trip": True, "reload_time": plan.reload_min,
                "distance": "haversine", "distance_matrix": D, "time_matrix": T}
        if slots and len(slots) > 1:
            inst["time_slots"] = slots
        order: list[int] = []
        for i, s in enumerate(later):
            if i and s["trip"] != later[i - 1]["trip"]:
                order.append(0)
            order.append(i + 1)
        best, is_late, ms = _best(inst, {"routes": [order]}, time_limit, solve_fn)
        late, runtime = late or is_late, runtime + ms
        det = best["route_details"][0]
        offset = len(details)
        if offset:
            reloads.append({"before_stop": offset, "arrival": return_time, "leave": leave})
        reloads += [dict(r, before_stop=r["before_stop"] + offset) for r in det["reloads"]]
        details += [{"id": st["id"], "arrival": st["arrival"], "start": st["start"], "load": st["load"]}
                    for st in det["stops"]]
        return_time = det["return_time"]
        distance += best["distance"]

    return ({"stops": details, "reloads": reloads, "return_time": return_time, "distance": distance,
             "kitchen": route["kitchen"], "here": start_point, "load": max((d["load"] for d in details), default=0)}, late, runtime)

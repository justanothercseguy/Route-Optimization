"""REST API for the route optimizer.

Run locally (from the repository root):
    uvicorn api.main:app --reload
Docs at http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import math

import os
import re
import time
import urllib.parse
import urllib.request
import json
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from api import amazon, db
from api.address import ABBREVIATIONS, AreaNames, names_for, normalise
from api.plan import (DEPOT_ID, Order, PlanRequest, change_live, describe, map_points, measure_day,
                      per_kitchen, replan_live, road_graph, solve_plan, to_min)
from roads import areas, streetmap
from roads import conditions as road_cond
from roads import traffic as road_traffic
from bench import vrp_io

@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    # On a server with Postgres (Render's disk is wiped on every restart), street maps are also
    # kept in the database and copied back to disk here. Locally the disk is enough.
    if db.engine.dialect.name == "postgresql":
        try:
            areas.DATA.mkdir(parents=True, exist_ok=True)
            print(f"restored {db.restore_map_files(areas.DATA)} map files from the database")
        except Exception as e:  # noqa: BLE001 - maps can always be downloaded again
            print(f"could not restore maps from the database: {e}")
        areas.STORE["save"] = db.save_map_file
    for spelling, full in db.load_aliases():
        if spelling.startswith("w:"):  # learned word abbreviation, e.g. w:ngr -> nagar
            ABBREVIATIONS[spelling[2:]] = full
    yield


app = FastAPI(title="Delivery Route Optimizer", version="1.0", lifespan=lifespan)
origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",")]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])

app.include_router(amazon.router)

ALGORITHMS = {
    "nn": "Nearest neighbour (driver-from-memory baseline)",
    "savings": "Clarke–Wright savings",
    "sweep": "Sweep",
    "regret3": "Regret-3 insertion",
    "savings+ls": "Savings + local search",
    "savings+ls+sa": "Savings + local search + simulated annealing",
    "savings+ls+rr": "Savings + local search + ruin and recreate (best)",
    "ortools": "Google OR-Tools (comparison only)",
}


@app.get("/health")
def health():
    try:
        solver = str(vrp_io.find_solver())
    except FileNotFoundError:
        solver = None
    return {"ok": solver is not None, "solver": solver}


@app.get("/algorithms")
def algorithms():
    return ALGORITHMS


def current_conditions(plan: PlanRequest, traffic: dict | None = None) -> dict:
    """The street map for this plan and the road conditions on it: closures / slow roads,
    learned speeds, live traffic."""
    graph = road_graph(plan, None)
    events = road_cond.locate_events(db.list_road_events(), graph)
    learned = road_cond.locate_speeds(db.learned_speeds(), graph)
    return {"graph": graph, "events": events, "learned": learned, "traffic": traffic,
            "dist_mods": road_cond.build_modifiers(events, [], None, for_time=False),
            "time_mods": road_cond.build_modifiers(events, learned, traffic, for_time=True)}


def _solve(plan: PlanRequest, start: list | None = None, algo: str | None = None,
           conditions: dict | None = None, explain: bool = False) -> tuple[dict, dict]:
    if not plan.orders:
        raise HTTPException(400, "add at least one order")
    if len({o.id for o in plan.orders}) != len(plan.orders):
        raise HTTPException(400, "order ids must be unique")
    return solve_plan(plan, conditions if conditions is not None else current_conditions(plan), algo, start, explain)


def _response(run_id: int, plan: PlanRequest, inst: dict, sol: dict, conditions: dict | None = None) -> dict:
    if conditions is None:
        conditions = current_conditions(plan)
    routes = describe(plan, sol, conditions)
    planned = {s["id"] for r in routes for s in r["stops"]}
    unassigned = [u for u in sol.get("left_out", []) if u["id"] not in planned]
    stops = [s for r in routes for s in r["stops"]]
    # Left-out orders are reported on their own, not as errors.
    errors = [e for e in sol["errors"] if not e.endswith("is not visited")]
    return {
        "run_id": run_id, "name": plan.name, "algorithm": sol["algorithm"],
        "feasible": not errors and not unassigned, "errors": errors,
        "unassigned": unassigned, "suggestions": sol.get("suggestions", []),
        "late_suggestions": sol.get("late_suggestions", []),
        "checks": sol.get("checks"),
        "late_stops": sum(s["late"] for s in stops), "trips": sum(r["trips"] for r in routes),
        # The plan with every promised time kept, before late deliveries were added: this is
        # what the comparisons with other planners use, since they also keep every time slot.
        "on_time_plan": {"total_km": round(sol.get("on_time", sol)["distance"] / 1000, 2),
                         "undelivered": sol["on_time"]["unassigned"] if "on_time" in sol else len(unassigned)},
        "plan": plan.model_dump(),
        "total_km": round(sol["distance"] / 1000, 2), "vehicles_used": sol["vehicles"],
        "runtime_ms": sol["runtime_ms"], "distance_type": inst.get("distance_type"),
        "routes": routes, "depot": plan.depot.model_dump(),
        "kitchens": [{**p.depot.model_dump(), "vehicles": p.vehicles} for p in per_kitchen(plan)],
        "road_events": conditions["events"],
        "traffic": (road_traffic.get_provider() or road_traffic.TrafficProvider()).name,
        "traffic_aware": plan.traffic_aware,
    }


def _save(plan: PlanRequest, inst: dict, sol: dict, parent_id: int | None = None) -> int:
    """Stores the run without its distance / time matrices: they can be rebuilt from the
    request, and for 1000 orders they would add ~100 MB per run."""
    slim = {k: v for k, v in inst.items() if k not in ("distance_matrix", "time_matrix", "time_slots")}
    return db.save_run(plan.name, plan.model_dump(), slim, sol, parent_id=parent_id)


@app.post("/plan")
def plan_routes(plan: PlanRequest):
    cond = current_conditions(plan)
    provider = road_traffic.get_provider()
    inst, sol = _solve(plan, conditions=cond, explain=provider is None)
    if provider and cond["graph"]:
        # Two passes: plan, ask the traffic provider about the roads we'd actually use,
        # then plan again with those slowdowns.
        routes = describe(plan, sol, cond)
        g = road_cond.load_graph(cond["graph"])
        factors = road_traffic.traffic_factors(provider, [ln for r in routes for ln in r["leg_nodes"]], g[0])
        if factors:
            cond = current_conditions(plan, factors)
        inst, sol = _solve(plan, conditions=cond, explain=True)
    run_id = _save(plan, inst, sol)
    return _response(run_id, plan, inst, sol, cond)


class CompareRequest(BaseModel):
    plan: PlanRequest
    algos: list[str] = Field(default_factory=lambda: ["nn", "savings", "savings+ls", "savings+ls+rr"])


@app.post("/compare")
def compare(req: CompareRequest):
    rows = []
    strict = req.plan.model_copy(update={"late_ok": False})  # like for like: every time slot kept
    for a in req.algos:
        inst, sol = _solve(strict, algo=a)
        rows.append({"algorithm": a, "label": ALGORITHMS.get(a, a), "total_km": round(sol["distance"] / 1000, 2),
                     "vehicles": sol["vehicles"], "feasible": sol["feasible"],
                     "undelivered": len(sol["unassigned"]), "runtime_ms": sol["runtime_ms"]})
    base = rows[0]["total_km"] if rows else None
    for r in rows:
        r["vs_first_pct"] = round(100 * (r["total_km"] - base) / base, 2) if base else None
    return rows


class ReoptimizeRequest(BaseModel):
    add: list[Order] = []
    cancel: list[str] = []
    mode: str = Field("minimal", pattern="^(minimal|full)$",
                      description="minimal = keep routes stable (insert + local search); "
                                  "full = also run simulated annealing")
    time_limit: float | None = None
    now: str | None = Field(None, description="HH:MM when the scooters are already out: delivered stops stay as they are")
    positions: dict[int, list[float]] = Field(default_factory=dict,
                                              description="scooter number (1-based) -> [lat, lon] right now")


@app.post("/runs/{run_id}/reoptimize")
def reoptimize(run_id: int, req: ReoptimizeRequest):
    """An order was added or cancelled mid-day: start from the current routes,
    drop cancelled stops, insert new ones with regret insertion, then improve.
    With `now` (scooters are out), see change_live: what is delivered never changes."""
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    plan = PlanRequest(**run["request"])
    cancel = set(req.cancel)
    now = to_min(req.now) - to_min(plan.day_start) if req.now else 0
    if now > 0:
        old = run["solution"]
        done = {s["id"] for d in old["route_details"] for s in d["stops"]
                if s["start"] + next(o.service_min for o in plan.orders if o.id == s["id"]) <= now}
        if cancel & done:
            raise HTTPException(400, "that order is already delivered")
    orders = [o for o in plan.orders if o.id not in cancel]
    existing = {o.id for o in orders}
    for o in req.add:
        if o.id in existing:
            raise HTTPException(400, f"order id {o.id} already exists")
        orders.append(o)
    plan.orders = orders
    if req.time_limit:
        plan.time_limit = req.time_limit
    cond = current_conditions(plan)
    if now > 0:
        everyone = plan.model_copy(update={"orders": PlanRequest(**run["request"]).orders})
        sol = change_live(plan, describe(everyone, old, None, draw=False), old["route_details"], now, cancel, req.add,
                          {k - 1: (p[0], p[1]) for k, p in req.positions.items()}, cond, 0.4, _live_solver(plan))
        sol["left_out"] += [u for u in old.get("left_out", []) if u["id"] not in cancel]
        measure_day(plan, sol, cond)
        inst = {"name": plan.name, "distance_type": run["instance"].get("distance_type")}
    else:
        keep = {o.id for o in plan.orders} | {DEPOT_ID}
        start = [(d.get("kitchen", 0), [s for s in ids if s in keep])
                 for d, ids in zip(run["solution"]["route_details"], run["solution"]["route_ids"])]
        algo = "initial+ls" if req.mode == "minimal" else "initial+ls+rr"
        inst, sol = _solve(plan, start=start, algo=algo, conditions=cond, explain=True)
    new_id = _save(plan, inst, sol, parent_id=run_id)
    return _response(new_id, plan, inst, sol, cond)


def _live_solver(plan: PlanRequest):
    def solve_fn(inst, algo, tl, initial=None):
        return vrp_io.solve(inst, algo, tl, plan.seed, initial=initial)
    return solve_fn


@app.get("/runs")
def runs():
    return db.list_runs()


@app.get("/runs/{run_id}")
def get_run(run_id: int):
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    plan = PlanRequest(**run["request"])
    return _response(run_id, plan, run["instance"], run["solution"])


# ---------------------------------------------------------------- addresses

class AreaRequest(BaseModel):
    kitchens: list[list[float]] = Field(..., min_length=1, description="[lat, lon] of every kitchen")
    orders: list[list[float]] = []


@app.post("/areas/prepare")
def prepare_area(req: AreaRequest):
    """Get the street map and the area names for wherever these kitchens and orders are. The
    page calls this again and again until `status` is no longer "loading"."""
    kitchens, orders = [tuple(p) for p in req.kitchens], [tuple(p) for p in req.orders]
    return {**areas.prepare(kitchens, orders), "far_orders": areas.far_orders(kitchens, orders)}


def names_near(near: list[list[float]]) -> AreaNames:
    words = tuple((s, n) for s, n in db.load_aliases() if not s.startswith("w:"))
    return names_for(*(near[0] if near else (None, None)), aliases=words)


@app.get("/localities")
def localities(q: str = "", lat: float | None = None, lon: float | None = None):
    """Autocomplete (trie + fuzzy) and typo correction (phonetic + edit distance), with the
    names around (lat, lon). `replaces`: the typed words that a suggestion stands for."""
    names = names_near([[lat, lon]] if lat is not None and lon is not None else [])
    m = names.places.find_in_address(q) or names.streets.find_in_address(q)
    fix = m if m and normalise(m.matched_text) != normalise(m.locality) else None
    suggestions, tail = names.suggest(q)
    return {"suggestions": suggestions, "replaces": tail, "did_you_mean": fix.locality if fix else None,
            "instead_of": fix.matched_text if fix else None}


_last_call = [0.0]
_lock = threading.Lock()
NOMINATIM = os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
NEARBY_KM = 40  # customers are looked for this far around the kitchen first


def _nominatim(path: str, params: dict):
    """One Nominatim call, at most one per second (its usage policy)."""
    with _lock:
        wait = 1.0 - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        url = f"{NOMINATIM}/{path}?" + urllib.parse.urlencode({**params, "format": "json", "accept-language": "en"})
        try:
            req = urllib.request.Request(url, headers={"User-Agent": streetmap.USER_AGENT})
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"geocoder unavailable: {e}")
        finally:
            _last_call[0] = time.time()


def nominatim_search(query: str, box: areas.Box | None = None, only_inside: bool = False) -> dict | None:
    """box: prefer (or with only_inside: only take) results in this area."""
    params = {"q": query, "limit": 5 if only_inside else 1}
    if box:
        params.update(viewbox=f"{box[1]},{box[2]},{box[3]},{box[0]}", bounded=int(only_inside))
    res = _nominatim("search", params)
    if not res:
        return None
    if only_inside:  # several good matches: people order from a kitchen nearby
        mid = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        good = [r for r in res if r.get("importance", 0) >= res[0].get("importance", 0) - 0.1]
        res = [min(good, key=lambda r: vrp_io.haversine_m(*mid, float(r["lat"]), float(r["lon"])))]
    return {"lat": float(res[0]["lat"]), "lon": float(res[0]["lon"]), "display": res[0].get("display_name", "")}


def nominatim_reverse(lat: float, lon: float) -> dict:
    a = _nominatim("reverse", {"lat": lat, "lon": lon, "zoom": 10}).get("address", {})
    city = next((a[k] for k in ("city", "town", "municipality", "village", "county", "state") if k in a), None)
    return {"city": city, "country": a.get("country_code", "").upper() or None}


GEOCODER = {"search": nominatim_search}  # swappable in tests
areas.REVERSE["lookup"] = nominatim_reverse


class GeocodeRequest(BaseModel):
    address: str
    near: list[list[float]] = Field([], description="[lat, lon] of the kitchens: where to look first")
    anywhere: bool = Field(False, description="a kitchen's own address: can be in any city")


def _cache_key(text: str, lat: float, lon: float) -> str:
    """The same street name exists in many cities, so the place is part of the key."""
    return f"{normalise(text)}|{round(lat)},{round(lon)}"[:300]


def _remembered(texts: list[str], near: list[list[float]]) -> tuple[str, dict] | None:
    for t in dict.fromkeys(texts):
        for lat, lon in near:
            for da, do in ((a, b) for a in (0, -1, 1) for b in (0, -1, 1)):  # the kitchen may be at a cell's edge
                hit = db.cache_get(_cache_key(t, round(lat) + da, round(lon) + do))
                if hit and vrp_io.haversine_m(lat, lon, hit["lat"], hit["lon"]) < 1000 * areas.FAR_KM:
                    return t, hit
    return None


@app.post("/geocode")
def geocode(req: GeocodeRequest):
    """Address -> coordinates, anywhere in the world.

    1. Fix the spelling with the names of areas and streets around the kitchen.
    2. Return a cached / user-confirmed pin if we have one (no external call).
    3. Ask Nominatim, only around the kitchens. Small certain fixes are tried before the
       address as it was typed, guesses after it.
    4. Nothing there: look without the area name ("Gaurav Tower"), and keep the answer only if
       it is near that area.
    5. If the address names another town, look for it in the whole world. The page warns when a
       customer is far from every kitchen.
    6. Otherwise use the middle of the street or area and flag the pin as approximate, so the
       user can drag it to the right spot.
    A kitchen's address (`anywhere`) is looked up in the whole world straight away.
    """
    typed, near = req.address.strip(), req.near[:5]
    names = names_near(near)
    fixed, m, street_fixed, st = names.correct(typed)
    sure = m is None or m.method != "fuzzy"
    tries = list(dict.fromkeys([fixed, typed, street_fixed] if sure else [typed, fixed, street_fixed]))
    info = {"input": typed, "corrected_address": fixed, "locality": m.locality if m else None,
            "match_method": m.method if m else None}
    hit = _remembered(tries, near)
    if hit:
        return {**info, "corrected_address": hit[0], "lat": hit[1]["lat"], "lon": hit[1]["lon"],
                "display": hit[1]["display"], "cached": True, "confirmed": bool(hit[1]["confirmed"]), "approximate": False}
    boxes = [areas.box_around(g, NEARBY_KM) for g in areas.join_overlapping([[tuple(p)] for p in near], NEARBY_KM)]
    down = []

    def look(query, box=None, only_inside=False):
        try:
            return GEOCODER["search"](query, box, only_inside)
        except HTTPException as e:  # geocoder down: fall back to the middle of the area below
            down.append(e)
            return None

    found, used, approximate = None, fixed, False
    if req.anywhere or not boxes:
        # A kitchen can be in any city: try the address, then simpler forms of it
        # ("near ..." removed, then the first parts dropped: "Cubbon Park Rd, Bengaluru").
        for q in simpler_queries(typed):
            found, used = look(q, None if req.anywhere else (boxes[0] if boxes else None)), q
            if found:
                break
        if req.anywhere and not found:
            if down:
                raise down[0]
            raise HTTPException(404, {"message": "address not found", **info, "suggestions": []})
    for q in tries if boxes and not found else []:
        for b in boxes:
            found, used = found or look(q, b, True), q
        if found:
            break
    middle = None
    if not found and (m or st):
        spot, where = (names.streets, st) if st else (names.places, m)
        lat, lon = spot.coords[where.locality]
        middle = {"lat": lat, "lon": lon, "display": f"{where.locality} (middle)"}
        rest = re.sub(re.escape(m.locality), "", fixed, flags=re.IGNORECASE).strip(" ,") if m else ""
        if len(re.findall(r"[^\W\d_]{3,}", rest)) >= 2 and not st:  # a landmark, not just a house number
            for b in boxes:
                found, used = found or look(rest, b, True), fixed
            if found and vrp_io.haversine_m(found["lat"], found["lon"], lat, lon) > 4000:
                found = None  # same name in another part of the city
    last = typed.rsplit(",", 1)[-1] if "," in typed else ""
    other_town = last and not names.places.find_in_address(last) and not names.streets.find_in_address(last)
    if not found and boxes and not req.anywhere and (other_town or not middle):
        found, used = look(typed), typed
    if not found and middle:
        found, used, approximate = middle, street_fixed, True
        info["locality"] = (st or m).locality
    if not found:
        if down:
            raise down[0]
        raise HTTPException(404, {"message": "address not found", **info, "suggestions": names.suggest(typed)[0]})
    if not approximate:
        db.cache_put(_cache_key(used, found["lat"], found["lon"]), found["lat"], found["lon"], found["display"])
    return {**info, "corrected_address": used, **found, "cached": False, "confirmed": False, "approximate": approximate}


_LANDMARK_WORDS = r"(near|nr\.?|opp\.?|opposite|behind|beside|next to|in front of)\b"


def simpler_queries(address: str, most: int = 4) -> list[str]:
    """The address, then simpler versions a map search is more likely to know."""
    clean = re.sub(r"^[^\w(]+", "", address).strip()          # bullets and symbols in front
    parts = [p.strip() for p in clean.split(",") if p.strip()]
    no_near = [p for p in parts if not re.match(_LANDMARK_WORDS, p, re.IGNORECASE)]
    out = [clean, ", ".join(no_near)]
    for k in range(1, len(no_near) - 1):                        # keep at least two parts
        out.append(", ".join(no_near[k:]))
    return [q for q in dict.fromkeys(out) if q][:most]


class ConfirmRequest(BaseModel):
    address: str
    lat: float
    lon: float
    locality: str | None = None  # the area the user agreed it belongs to
    spelling: str | None = None  # how the user wrote that area (if not detectable)


@app.post("/geocode/confirm")
def confirm_location(req: ConfirmRequest):
    """The owner confirms (or drags) the pin. We remember the exact location for this
    address, and learn the user's spelling of the area for next time."""
    names = names_near([[req.lat, req.lon]])
    fixed, m, _, _ = names.correct(req.address)
    for text in {fixed, req.address}:
        db.cache_put(_cache_key(text, req.lat, req.lon), req.lat, req.lon, fixed, confirmed=True)
    learned = None
    spelling = req.spelling or (m.matched_text if m else None)
    if req.locality and spelling and normalise(spelling) != normalise(req.locality) and req.locality in names.places.coords:
        words = names.places.learn(spelling, req.locality)
        db.save_alias(normalise(spelling), req.locality)
        for short, full in words:
            db.save_alias(f"w:{short}", full)
        learned = {"spelling": spelling, "locality": req.locality, "abbreviations": words}
    return {"ok": True, "learned": learned}


# ---------------------------------------------------------------- road conditions

NO_MAP = "there is no street map for this place yet"


def _road_near(lat: float, lon: float) -> dict:
    graph = areas.graph_at(lat, lon)
    if not graph:
        raise HTTPException(400, NO_MAP)
    e = road_cond.nearest_edge(lat, lon, graph)
    if not e or e["distance_m"] > 150:
        raise HTTPException(404, "no road within 150 m of that point")
    return e


class SnapRequest(BaseModel):
    points: list[list[float]] = Field(..., max_length=1000, description="[lat, lon] of each point")


@app.post("/roads/snap")
def snap_to_roads(req: SnapRequest):
    """Nearest street-map junction for each point, and how far away it is. Used to keep the
    simulated sample customers on streets (not in a lake or the sea). One vectorised pass
    over the map's nodes per point: O(points x nodes)."""
    import numpy as np
    if not req.points:
        return {"points": []}
    graph = areas.graph_at(*req.points[0])
    g = road_cond.load_graph(graph) if graph else None
    if not g:
        raise HTTPException(400, NO_MAP)
    nodes = np.asarray(g[0], dtype=float)  # [lat, lon]
    out = []
    for lat, lon in req.points:
        dy = (nodes[:, 0] - lat) * 110540
        dx = (nodes[:, 1] - lon) * 111320 * math.cos(math.radians(lat))
        d2 = dx * dx + dy * dy
        k = int(d2.argmin())
        out.append({"lat": float(nodes[k, 0]), "lon": float(nodes[k, 1]), "distance_m": float(math.sqrt(d2[k]))})
    return {"points": out}


@app.get("/roads/nearest")
def nearest_road(lat: float, lon: float):
    return _road_near(lat, lon)


class RoadEventRequest(BaseModel):
    lat: float
    lon: float
    kind: str = Field("closed", pattern="^(closed|slow)$")
    factor: float = Field(2.0, gt=1.0, le=10.0, description="slow: how many times slower")
    both_directions: bool = True
    source: str = Field("dispatcher", pattern="^(dispatcher|driver)$")
    note: str = ""


@app.post("/roads/events")
def add_road_event(req: RoadEventRequest):
    """Mark the road nearest to (lat, lon) as closed or slow. Applies to every plan
    and re-plan from now on, until removed."""
    e = _road_near(req.lat, req.lon)
    eid = db.add_road_event(u=e["u"], v=e["v"], kind=req.kind, factor=req.factor,
                            both_directions=int(req.both_directions and e["two_way"]),
                            source=req.source, note=req.note, line=e["line"])
    # A divided road is mapped as two one-way roads: the other direction is closed too, as a
    # linked event ("pair:<id>") that is shown with this one and opened again with it.
    side = road_cond.parallel_edges(e, areas.graph_at(req.lat, req.lon)) if req.both_directions else []
    for p in side:
        db.add_road_event(u=p["u"], v=p["v"], kind=req.kind, factor=req.factor, both_directions=int(p["two_way"]),
                          source=req.source, note=f"pair:{eid}", line=p["line"])
    return {"id": eid, **e, "kind": req.kind, "linked": len(side)}


@app.get("/roads/events")
def road_events():
    return db.list_road_events()


@app.delete("/roads/events/{event_id}")
def remove_road_event(event_id: int):
    db.deactivate_road_event(event_id)
    for ev in db.list_road_events():
        if ev.get("note") == f"pair:{event_id}":
            db.deactivate_road_event(ev["id"])
    return {"ok": True}


class LiveReplanRequest(BaseModel):
    now: str = Field(..., description="current clock time HH:MM")
    done: list[str] | None = Field(None, description="delivered order ids (default: per the plan's schedule)")
    positions: dict[int, list[float]] = Field(default_factory=dict,
                                              description="scooter number (1-based) -> [lat, lon] right now")
    time_limit: float = Field(1.0, gt=0, le=30)


@app.post("/runs/{run_id}/replan_live")
def replan_live_endpoint(run_id: int, req: LiveReplanRequest):
    """Re-plan the stops not yet delivered, from where each scooter is now, using the
    current road conditions (closed / slow roads, learned speeds, traffic)."""
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    plan = PlanRequest(**run["request"])
    cond = current_conditions(plan)
    routes = describe(plan, run["solution"], cond)
    now_min = to_min(req.now) - to_min(plan.day_start)
    positions = {k - 1: (p[0], p[1]) for k, p in req.positions.items()}
    sol = replan_live(plan, routes, now_min, set(req.done) if req.done is not None else None,
                      positions, cond, req.time_limit, _live_solver(plan))
    measure_day(plan, sol, cond)
    # A live re-plan never picks up orders that were left out before: carry them over.
    sol["left_out"] = run["solution"].get("left_out", [])
    inst = {"name": plan.name, "distance_type": run["instance"].get("distance_type")}
    new_id = _save(plan, inst, sol, parent_id=run_id)
    resp = _response(new_id, plan, inst, sol, cond)
    resp["live"] = {"now": req.now}
    return resp


class ActualsRequest(BaseModel):
    driver: int = Field(..., ge=1, description="scooter number (1-based)")
    departed: str | None = Field(None, description="HH:MM the scooter left the depot")
    arrivals: dict[str, str] = Field(..., description="order id -> actual arrival HH:MM")


@app.post("/runs/{run_id}/actuals")
def record_actuals(run_id: int, req: ActualsRequest):
    """Learn road speeds from a driver's real arrival times (moving average per road)."""
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    plan = PlanRequest(**run["request"])
    by_id = {o.id: o for o in plan.orders}
    seq = sorted((to_min(t), oid) for oid, t in req.arrivals.items() if oid in by_id)
    if not seq:
        raise HTTPException(400, "no known orders in arrivals")
    pts = [(plan.depot.lat, plan.depot.lon)] + [(by_id[oid].lat, by_id[oid].lon) for _, oid in seq]
    cond = current_conditions(plan)
    if not cond["graph"]:
        raise HTTPException(400, NO_MAP)
    nodes = road_cond.load_graph(cond["graph"])[0]
    from roads.road_matrix import road_paths
    m_per_min = plan.speed_kmh * 1000 / 60
    current = {(r["u"], r["v"], r["hour"]): r["factor"] for r in cond["learned"]}
    leave = to_min(req.departed) if req.departed else to_min(plan.day_start)
    by_hour: dict[int, dict] = {}
    used = 0
    for i, (arr, oid) in enumerate(seq):
        actual = arr - leave
        hour = int(leave % 1440) // 60  # learn separately for each hour of the day
        # predicted time for this leg at that hour (profile + what we learned so far)
        mods = road_cond.build_modifiers(cond["events"], cond["learned"], None, True, minute_of_day=leave,
                                         graph=cond["graph"])
        leg = road_paths(cond["graph"], [[pts[i], pts[i + 1]]], mods)[0]
        predicted = (leg["leg_cost"][0] or 0) / m_per_min
        cur_h = {k: v for k, v in current.items() if k[2] == hour}
        cur_h = {(u, v): f for (u, v, _h), f in cur_h.items()}
        upd = road_cond.learn_leg(leg["leg_nodes"][0], predicted, actual, {**cur_h, **by_hour.get(hour, {})})
        if upd:
            used += 1
            by_hour.setdefault(hour, {}).update(upd)
        o = by_id[oid]
        ready = to_min(o.window_start) if o.window_start else 0
        leave = max(arr, ready) + o.service_min
    for hour, upd in by_hour.items():
        db.save_speeds({(tuple(nodes[u]), tuple(nodes[v])): f for (u, v), f in upd.items()}, hour)
    return {"legs_used": used, "roads_updated": sum(len(u) for u in by_hour.values()),
            "hours": sorted(by_hour)}


@app.get("/traffic")
def traffic_status():
    p = road_traffic.get_provider()
    return {"provider": p.name if p else None,
            "note": "set TRAFFIC_PROVIDER=tomtom|here and its API key to enable live traffic"}

"""Google OR-Tools on the same plan, as a second yardstick for the app's own routes.

Used only for comparison, never to make the plan. It gets the same orders, roads, time
windows, service times, boxes per trip, reloads and time limit as our solver:

- Reloads: each scooter may visit optional "reload" copies of the kitchen. At a reload the
  boxes on board go back to zero (capacity dimension with slack only there) and it spends
  `reload_time` minutes.
- Traffic: OR-Tools has no time-of-day travel times, so it gets the slowest slot of each road
  (a plan that is on time when every road is at its slowest is also on time in real traffic).
- Orders that can't fit may be left out, at a very high cost, so it always returns a plan.

The answer is then re-checked by the independent Python validator with the real
(time-dependent) travel times, and scored with exact distances, exactly like our own routes.
"""
from __future__ import annotations

import math
import time

from bench import vrp_io

SCALE = 100            # OR-Tools works in integers: 0.01 m and 0.01 min
DROP_PENALTY = 10**9   # leaving an order out costs more than any detour


def solve(instance: dict, time_limit: float = 2.0) -> dict:
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    nodes = instance["nodes"]
    n = len(nodes)
    dist = vrp_io.distance_matrix(instance)
    tm = vrp_io.time_matrix(instance, dist)
    slots = instance.get("time_slots") or []
    if slots:  # slowest slot per road
        tm = [[max(s["time_matrix"][i][j] for s in slots) for j in range(n)] for i in range(n)]
    m = int(instance.get("num_vehicles", 1))
    cap = int(instance.get("capacity", 10**9))
    multi = bool(instance.get("multi_trip"))
    reload_time = float(instance.get("reload_time", 0.0))
    total = sum(nd.get("demand", 0) for nd in nodes[1:])
    # enough reload stops for every scooter to come back as often as it could need to
    reloads = (m * max(0, math.ceil(total / max(cap, 1)) - 1) + m) if multi else 0
    reloads = min(reloads, 3 * (n - 1))
    where = list(range(n)) + [0] * reloads          # model node -> instance node
    N = len(where)
    is_reload = [False] * n + [True] * reloads

    manager = pywrapcp.RoutingIndexManager(N, m, 0)
    routing = pywrapcp.RoutingModel(manager)

    def node(i):
        return manager.IndexToNode(i)

    dist_idx = routing.RegisterTransitCallback(
        lambda i, j: int(round(dist[where[node(i)]][where[node(j)]] * SCALE)))
    routing.SetArcCostEvaluatorOfAllVehicles(dist_idx)

    def demand(i):
        k = node(i)
        return -cap if is_reload[k] else int(nodes[where[k]].get("demand", 0))
    d_idx = routing.RegisterUnaryTransitCallback(demand)
    routing.AddDimensionWithVehicleCapacity(d_idx, cap, [cap] * m, True, "Load")
    load = routing.GetDimensionOrDie("Load")
    for k in range(1, N):
        idx = manager.NodeToIndex(k)
        if not is_reload[k]:
            load.SlackVar(idx).SetValue(0)

    def stay(k):  # minutes spent at model node k before driving on
        if k == 0:
            return 0.0
        return reload_time if is_reload[k] else nodes[where[k]].get("service", 0.0)
    t_idx = routing.RegisterTransitCallback(
        lambda i, j: int(math.ceil((stay(node(i)) + tm[where[node(i)]][where[node(j)]]) * SCALE - 1e-9)))
    horizon = int(math.ceil(nodes[0].get("due", 24 * 60) * SCALE))
    routing.AddDimension(t_idx, horizon, horizon, False, "Time")
    td = routing.GetDimensionOrDie("Time")
    for k in range(1, n):
        idx = manager.NodeToIndex(k)
        r = int(math.ceil(nodes[k].get("ready", 0) * SCALE))
        d = int(math.floor(nodes[k].get("due", horizon / SCALE) * SCALE))
        td.CumulVar(idx).SetRange(r, max(r, d))
        routing.AddDisjunction([idx], DROP_PENALTY)
    for k in range(n, N):
        routing.AddDisjunction([manager.NodeToIndex(k)], 0)  # reloads are optional and free
    start = int(nodes[0].get("ready", 0) * SCALE)
    for v in range(m):
        td.CumulVar(routing.Start(v)).SetRange(start, horizon)
        td.CumulVar(routing.End(v)).SetRange(start, horizon)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(int(time_limit * 1000))

    t0 = time.perf_counter()
    sol = routing.SolveWithParameters(params)
    runtime_ms = (time.perf_counter() - t0) * 1000

    routes: list[list[int]] = []
    if sol:
        for v in range(m):
            r, idx = [], sol.Value(routing.NextVar(routing.Start(v)))
            while not routing.IsEnd(idx):
                r.append(where[node(idx)])  # a reload becomes 0 = "back to the kitchen"
                idx = sol.Value(routing.NextVar(idx))
            while r and r[-1] == 0:
                r.pop()
            while r and r[0] == 0:
                r.pop(0)
            r = [c for k, c in enumerate(r) if not (c == 0 and k > 0 and r[k - 1] == 0)]
            if r:
                routes.append(r)
    served = {c for r in routes for c in r if c}
    left = [c for c in range(1, n) if c not in served]
    ok, errors, d = vrp_io.validate(instance, routes)
    errors = [e for e in errors if not (e.startswith("customer") and e.endswith("0 times"))]
    return {
        "algorithm": "ortools",
        "routes": routes,
        "route_ids": [[nodes[c]["id"] for c in r] for r in routes],
        "route_details": [],
        "distance": d,
        "vehicles": len(routes),
        "feasible": not errors and not left,
        "errors": errors,
        "unassigned": [nodes[c]["id"] for c in left],
        "runtime_ms": runtime_ms,
    }

"""Google OR-Tools baseline — used ONLY for comparison, never inside our solver.

Same instance, same time limit: OR-Tools builds a first solution with
PATH_CHEAPEST_ARC and improves it with Guided Local Search.

OR-Tools needs integers, so distances/times are scaled by SCALE. Travel times are
rounded *up* (ceil) so that a schedule OR-Tools thinks is on time is also on time
with the real (unscaled) numbers; the routes are then re-scored and re-validated
in Python with exact distances, exactly like our own solver's output.
"""
from __future__ import annotations

import math
import time

from bench import vrp_io

SCALE = 100


def solve_ortools(instance: dict, time_limit: float = 5.0) -> dict:
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    nodes = instance["nodes"]
    n = len(nodes)
    dist = vrp_io.distance_matrix(instance)
    tm = vrp_io.time_matrix(instance, dist)
    m = int(instance.get("num_vehicles", n))
    cap = instance.get("capacity", 1e18)

    manager = pywrapcp.RoutingIndexManager(n, m, 0)
    routing = pywrapcp.RoutingModel(manager)

    def dist_cb(i, j):
        return int(round(dist[manager.IndexToNode(i)][manager.IndexToNode(j)] * SCALE))

    dist_idx = routing.RegisterTransitCallback(dist_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(dist_idx)

    if cap < 1e17:
        def demand_cb(i):
            return int(nodes[manager.IndexToNode(i)].get("demand", 0))
        d_idx = routing.RegisterUnaryTransitCallback(demand_cb)
        routing.AddDimensionWithVehicleCapacity(d_idx, 0, [int(cap)] * m, True, "Capacity")

    horizon_due = nodes[0].get("due", 1e9)
    has_tw = any(nd.get("due", 1e9) < 1e8 for nd in nodes)
    if has_tw:
        def time_cb(i, j):
            a, b = manager.IndexToNode(i), manager.IndexToNode(j)
            svc = 0.0 if a == 0 else nodes[a].get("service", 0.0)
            return int(math.ceil((svc + tm[a][b]) * SCALE - 1e-9))
        t_idx = routing.RegisterTransitCallback(time_cb)
        horizon = int(math.ceil(horizon_due * SCALE))
        routing.AddDimension(t_idx, horizon, horizon, False, "Time")
        td = routing.GetDimensionOrDie("Time")
        for node in range(1, n):
            idx = manager.NodeToIndex(node)
            r = int(math.ceil(nodes[node].get("ready", 0) * SCALE))
            d = int(math.floor(nodes[node].get("due", 1e9) * SCALE))
            td.CumulVar(idx).SetRange(r, max(r, d))
        for v in range(m):
            td.CumulVar(routing.Start(v)).SetRange(int(nodes[0].get("ready", 0) * SCALE), horizon)
            td.CumulVar(routing.End(v)).SetRange(0, horizon)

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
            idx = routing.Start(v)
            r = []
            idx = sol.Value(routing.NextVar(idx))
            while not routing.IsEnd(idx):
                r.append(manager.IndexToNode(idx))
                idx = sol.Value(routing.NextVar(idx))
            if r:
                routes.append(r)
    ok, errors, d = vrp_io.validate(instance, routes) if routes else (False, ["no solution"], float("nan"))
    return {
        "algorithm": "ortools-gls",
        "routes": routes,
        "distance": d,
        "vehicles": len(routes),
        "feasible": ok,
        "errors": errors,
        "runtime_ms": runtime_ms,
    }

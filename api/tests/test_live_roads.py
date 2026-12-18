"""Road closures, slow roads, live re-planning and learned speeds on a synthetic city."""
import json
import os

import pytest


from fastapi.testclient import TestClient  # noqa: E402

from api import db  # noqa: E402
from api.main import app  # noqa: E402
from bench import vrp_io  # noqa: E402
from roads import conditions as rc  # noqa: E402

try:
    vrp_io.find_solver()
    HAVE = True
except FileNotFoundError:
    HAVE = False

pytestmark = pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
W, STEP, LAT0, LON0 = 20, 0.002, 26.84, 75.79


def grid(tmp_path):
    nodes = [[LAT0 + r * STEP, LON0 + c * STEP] for r in range(W) for c in range(W)]
    edges = []
    for r in range(W):
        for c in range(W):
            u = r * W + c
            for v in ([u + 1] if c + 1 < W else []) + ([u + W] if r + 1 < W else []):
                d = vrp_io.haversine_m(*nodes[u], *nodes[v])
                edges += [[u, v, d], [v, u, d]]
    g = tmp_path / "graph.json"
    g.write_text(json.dumps({"nodes": nodes, "edges": edges}))
    rc._load.cache_clear()
    return g, nodes


def plan():
    pts = [(3, 3), (3, 15), (15, 3), (15, 15), (9, 12), (12, 9)]
    orders = [{"id": f"o{i}", "name": f"C{i}", "lat": LAT0 + r * STEP, "lon": LON0 + c * STEP, "demand": 1}
              for i, (r, c) in enumerate(pts)]
    return {"name": "grid", "depot": {"name": "D", "lat": LAT0 + 9 * STEP, "lon": LON0 + 9 * STEP},
            "orders": orders, "vehicles": 2, "capacity": 10, "day_start": "11:00", "day_end": "15:00",
            "algo": "savings+ls", "time_limit": 0.3}


def test_build_modifiers_and_learning():
    events = [{"u": 1, "v": 2, "kind": "closed", "both_directions": 1},
              {"u": 3, "v": 4, "kind": "slow", "factor": 3, "both_directions": 0}]
    learned = [{"u": 3, "v": 4, "factor": 2.0}, {"u": 5, "v": 6, "factor": 1.5}]
    t = {tuple(m[:2]): m[2] for m in rc.build_modifiers(events, learned, None, True)}
    assert t[(1, 2)] == 0 and t[(2, 1)] == 0 and t[(3, 4)] == 6.0 and t[(5, 6)] == 1.5
    d = rc.build_modifiers(events, learned, None, False)
    assert sorted(tuple(m[:2]) for m in d) == [(1, 2), (2, 1)]  # distance: closures only
    up = rc.learn_leg([1, 2, 3], predicted_min=10, actual_min=20, current={})
    assert up[(1, 2)] == pytest.approx(1.3)  # 0.7*1 + 0.3*2


def test_closure_reroutes_and_live_replan(tmp_path, monkeypatch):
    g, nodes = grid(tmp_path)
    monkeypatch.setenv("ROAD_GRAPH", str(g))
    with TestClient(app) as c:
        for ev in db.list_road_events():
            db.deactivate_road_event(ev["id"])
        first = c.post("/plan", json=plan()).json()
        assert first["feasible"] and first["routes"][0]["geometry"] == "road"
        # close a road on the first leg of scooter 1 (click between two of its nodes)
        leg = first["routes"][0]["legs"][0]
        mid = len(leg) // 2
        a, b = leg[mid], leg[mid + 1]
        click = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        near = c.get("/roads/nearest", params={"lat": click[0], "lon": click[1]}).json()
        assert near["distance_m"] < 50
        ev = c.post("/roads/events", json={"lat": click[0], "lon": click[1], "kind": "closed"}).json()
        assert ev["id"] > 0 and len(c.get("/roads/events").json()) == 1
        # live re-plan at 11:05 from the depot: no route may use the closed edge
        live = c.post(f"/runs/{first['run_id']}/replan_live", json={"now": "11:05"}).json()
        assert sum(len(r["stops"]) for r in live["routes"]) == 6
        closed = {(ev["u"], ev["v"]), (ev["v"], ev["u"])}
        for r in live["routes"]:
            for ln in r["leg_nodes"]:
                assert not any(e in closed for e in zip(ln, ln[1:]))
        # a driver reports their position mid-route
        live2 = c.post(f"/runs/{first['run_id']}/replan_live",
                       json={"now": "11:20", "positions": {"1": nodes[5 * W + 5]}}).json()
        assert live2["routes"][0]["stops"]
        c.delete(f"/roads/events/{ev['id']}")
        assert c.get("/roads/events").json() == []


def test_learning_speeds_from_actuals(tmp_path, monkeypatch):
    g, _ = grid(tmp_path)
    monkeypatch.setenv("ROAD_GRAPH", str(g))
    with TestClient(app) as c:
        first = c.post("/plan", json=plan()).json()
        r0 = first["routes"][0]
        # the driver took twice as long as planned for every leg
        arrivals = {}
        for s in r0["stops"]:
            h, m = map(int, s["arrival"].split(":"))
            t = 11 * 60 + 2 * (h * 60 + m - 11 * 60)
            arrivals[s["id"]] = f"{t // 60:02d}:{t % 60:02d}"
        res = c.post(f"/runs/{first['run_id']}/actuals", json={"driver": 1, "arrivals": arrivals}).json()
        assert res["roads_updated"] > 0
        assert any(r["factor"] > 1.0 for r in db.learned_speeds())

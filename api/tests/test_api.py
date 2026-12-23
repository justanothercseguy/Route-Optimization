import json
import os

import pytest


from fastapi.testclient import TestClient  # noqa: E402

from api.address import AreaNames, LocalityMatcher, levenshtein, normalise, phonetic_key  # noqa: E402
from api.main import app  # noqa: E402
from bench import vrp_io  # noqa: E402
from roads import areas  # noqa: E402

try:
    vrp_io.find_solver()
    HAVE = True
except FileNotFoundError:
    HAVE = False


def test_levenshtein():
    assert levenshtein("kitten", "sitting") == 3
    assert levenshtein("", "abc") == 3
    assert levenshtein("same", "same") == 0


def names(*places, streets=()):
    at = lambda xs: [{"name": n, "lat": 26.87, "lon": 75.76} for n in xs]  # noqa: E731
    return AreaNames(at(places), at(streets))


def test_locality_fuzzy_and_trie():
    m = names("Malviya Nagar", "Mansarovar", "Raja Park").places
    assert m.find_in_address("Malviya Ngr").locality == "Malviya Nagar"
    assert m.find_in_address("Mansrovar").locality == "Mansarovar"
    assert m.find_in_address("qwertyuiop") is None
    assert "Malviya Nagar" in m.trie.complete("mal")


def test_names_in_any_language():
    assert normalise("Schönhauser Allee") == "schonhauser allee" and normalise("Hauptstr. 5") == "hauptstrasse 5"
    assert normalise("Straße") == "strasse" and normalise("Łódź") == "lodz" and normalise("São João") == "sao joao"
    n = names("Prenzlauer Berg", "मालवीय नगर", "渋谷区", "Дорогомилово",
              streets=["Kastanienallee", "Schönhauser Allee", "Oderberger Straße"])
    assert n.correct("Kastanienalle 12, Prenzlaur Berg")[2] == "Kastanienallee 12, Prenzlauer Berg"
    assert n.correct("Oderberger Str. 4")[3].locality == "Oderberger Straße"
    assert n.places.find_in_address("12, मालवीय नगर").locality == "मालवीय नगर"
    assert n.places.find_in_address("Дорагомилово, 7").locality == "Дорогомилово"
    lisbon = names("Avenida", streets=["Avenida da Liberdade"])
    assert lisbon.correct("Avenida da Liberdad 180")[1:3] == (None, "Avenida da Liberdade 180")
    assert n.suggest("渋")[0] == ["渋谷区"]
    assert n.suggest("12 Schonh") == (["Schönhauser Allee"], "Schonh")
    assert n.correct("Alexanderplatz 1")[0] == "Alexanderplatz 1"  # unknown names are left alone


def test_phonetic_and_address_scan():
    assert phonetic_key("Maalviya Nagar") == phonetic_key("Malvia Nagar")
    m = LocalityMatcher(["Malviya Nagar", "Vaishali Nagar", "Raja Park"], {})
    assert m.find_in_address("12-B, opp. park, Malvya Ngr, Jaipur").locality == "Malviya Nagar"
    assert m.find_in_address("vaishaali ngr").locality == "Vaishali Nagar"
    fixed, match = m.correct_address("12-B, Malvya Ngr, Jaipur")
    assert fixed == "12-B, Malviya Nagar, Jaipur" and match.method in ("phonetic", "fuzzy")


def test_learning_from_confirmations():
    m = LocalityMatcher(["Shyam Nagar", "Gopal Vihar"], {})
    assert m.find_in_address("SN colony") is None
    m.learn("SN colony", "Shyam Nagar")             # whole-spelling alias
    assert m.find_in_address("SN colony").locality == "Shyam Nagar"
    words = m.learn("Gopal Vhr", "Gopal Vihar")     # word abbreviation vhr -> vihar
    assert ("vhr", "vihar") in words


def fake_geocoder(calls, known):
    """known: query start -> (lat, lon). Answers only inside the box when asked to."""
    def search(query, box=None, only_inside=False):
        calls.append(query)
        for start, (lat, lon) in known.items():
            if query.startswith(start) and not (only_inside and not areas.inside((lat, lon), box)):
                return {"lat": lat, "lon": lon, "display": start}
        return None
    return search


def test_geocode_corrects_retries_and_learns(tmp_path, monkeypatch):
    import api.main as m
    calls, jaipur, berlin = [], [[26.85, 75.80]], [[52.53, 13.40]]
    monkeypatch.setattr(areas, "DATA", tmp_path)
    for k, (box, places) in {"a": ((26.8, 75.7, 26.9, 75.9), ["Malviya Nagar", "Mansarovar"]),
                             "b": ((52.5, 13.3, 52.6, 13.5), ["Mitte"])}.items():
        (tmp_path / k).mkdir()
        rows = [{"name": n, "lat": (box[0] + box[2]) / 2, "lon": (box[1] + box[3]) / 2} for n in places]
        (tmp_path / k / "meta.json").write_text(json.dumps({"box": box, "names_box": box}))
        (tmp_path / k / "names.json").write_text(json.dumps({"places": rows, "streets": []}))
    monkeypatch.setitem(m.GEOCODER, "search", fake_geocoder(calls, {
        "12-B, Malviya Nagar": (26.85, 75.81), "Station Road 1": (52.52, 13.41), "Marienplatz 1, Munich": (48.137, 11.575)}))
    with TestClient(app) as c:
        geo = lambda a, near, **kw: c.post("/geocode", json={"address": a, "near": near, **kw})  # noqa: E731
        r = geo("12-B, Malvya Ngr", jaipur).json()
        assert r["corrected_address"] == "12-B, Malviya Nagar" and not r["approximate"]
        # second time: served from the cache, no external call
        n = len(calls)
        assert geo("12-B, Malvya Ngr", jaipur).json()["cached"] and len(calls) == n
        # unknown house: middle of the area, marked as approximate
        r = geo("plot 99, Mansrovar", jaipur).json()
        assert r["approximate"] and r["locality"] == "Mansarovar"
        # nothing matches at all
        assert geo("qwertyuiop", jaipur).status_code == 404
        # the same address means something else in another city, also in the cache
        assert geo("Station Road 1", berlin).json()["lat"] == 52.52
        c.post("/geocode/confirm", json={"address": "Station Road 1", "lat": 26.86, "lon": 75.81})
        assert geo("Station Road 1", jaipur).json()["lat"] == 26.86
        assert geo("Station Road 1", berlin).json()["lat"] == 52.52
        # another town named in the address, and a kitchen's own address: the whole world
        assert geo("Marienplatz 1, Munich", berlin).json()["lat"] == 48.137
        assert geo("12-B, Malviya Nagar", berlin, anywhere=True).json()["lat"] == 26.85
        # the owner tells us "MNIT side" is Malviya Nagar -> learned for next time, here only
        r = c.post("/geocode/confirm", json={"address": "near MNIT side", "lat": 26.86, "lon": 75.81,
                                             "locality": "Malviya Nagar", "spelling": "MNIT side"}).json()
        assert r["learned"]["locality"] == "Malviya Nagar"
        ask = lambda at: c.get("/localities", params={"q": "MNIT side", "lat": at[0][0], "lon": at[0][1]}).json()  # noqa: E731
        assert ask(jaipur)["did_you_mean"] == "Malviya Nagar" and ask(berlin)["did_you_mean"] is None


def plan(n=12):
    import random
    rng = random.Random(3)
    orders = [{"id": f"o{i}", "name": f"Customer {i}", "lat": 26.85 + rng.uniform(-0.02, 0.02),
               "lon": 75.80 + rng.uniform(-0.02, 0.02), "demand": 1,
               "window_start": "12:00", "window_end": "14:00"} for i in range(n)]
    return {"name": "test", "depot": {"name": "Kitchen", "lat": 26.85, "lon": 75.80},
            "orders": orders, "vehicles": 3, "capacity": 6, "day_start": "11:00",
            "algo": "savings+ls", "time_limit": 0.5}


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_plan_and_reoptimize():
    with TestClient(app) as c:
        r = c.post("/plan", json=plan())
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["feasible"]
        assert sum(len(rt["stops"]) for rt in body["routes"]) == 12
        for rt in body["routes"]:
            for s in rt["stops"]:
                assert "12:00" <= s["service_start"] <= "14:00"
        rid = body["run_id"]
        r2 = c.post(f"/runs/{rid}/reoptimize", json={
            "cancel": ["o0", "o1"],
            "add": [{"id": "new1", "lat": 26.86, "lon": 75.81, "window_start": "12:30", "window_end": "13:30"}]})
        assert r2.status_code == 200, r2.text
        ids = {s["id"] for rt in r2.json()["routes"] for s in rt["stops"]}
        assert "new1" in ids and "o0" not in ids and len(ids) == 11
        assert c.get(f"/runs/{r2.json()['run_id']}").status_code == 200
        cmp_ = c.post("/compare", json={"plan": plan(), "algos": ["nn", "savings+ls"]})
        assert cmp_.status_code == 200 and len(cmp_.json()) == 2


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_road_geometry(tmp_path, monkeypatch):
    import json as _json
    W = 30  # grid of streets ~100 m apart around the test orders
    nodes = [[26.83 + r * 0.0015, 75.78 + c * 0.0015] for r in range(W) for c in range(W)]
    edges = []
    for r in range(W):
        for c in range(W):
            u = r * W + c
            for v in ([u + 1] if c + 1 < W else []) + ([u + W] if r + 1 < W else []):
                d = vrp_io.haversine_m(*nodes[u], *nodes[v])
                edges += [[u, v, d], [v, u, d]]
    g = tmp_path / "graph.json"
    g.write_text(_json.dumps({"nodes": nodes, "edges": edges}))
    monkeypatch.setenv("ROAD_GRAPH", str(g))
    with TestClient(app) as c:
        body = c.post("/plan", json=plan(8)).json()
    assert body["distance_type"].startswith("road")
    for rt in body["routes"]:
        assert rt["geometry"] == "road"
        assert len(rt["legs"]) == len(rt["stops"]) + 1
        assert all(len(leg) >= 2 for leg in rt["legs"])
        assert rt["far_from_road"] == []
    with TestClient(app) as c:  # a point on the grid snaps to itself; one 1.1 km off it is far
        pts = c.post("/roads/snap", json={"points": [nodes[40], [nodes[0][0], nodes[0][1] - 0.01]]}).json()["points"]
    assert pts[0]["distance_m"] < 1 and pts[1]["distance_m"] > 900


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_traffic_aware_instance_validates():
    """A rush-hour plan carries time slots, and the independent Python validator accepts it."""
    from api.plan import PlanRequest, build_instance
    req = dict(plan(), day_start="08:00", day_end="14:00")
    for o in req["orders"]:
        o["window_start"], o["window_end"] = "08:30", "13:00"
    inst = build_instance(PlanRequest(**req, traffic_aware=True))
    assert len(inst.get("time_slots", [])) > 1
    static = build_instance(PlanRequest(**req, traffic_aware=False))
    assert "time_slots" not in static
    sol = vrp_io.solve(inst, "savings+ls+sa", 0.5, 1)
    ok, errors, _ = vrp_io.validate(inst, sol["routes"])
    assert sol["feasible"] and ok, errors


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_scooters_reload_instead_of_exceeding_the_fleet():
    """1 scooter, 12 parcels, room for 5: three trips, never a second scooter."""
    p = dict(plan(), vehicles=1, capacity=5, reload_min=10)
    for o in p["orders"]:
        o["window_start"], o["window_end"] = None, None
    with TestClient(app) as c:
        body = c.post("/plan", json=p).json()
        assert body["feasible"] and body["vehicles_used"] == 1 and body["unassigned"] == []
        r = body["routes"][0]
        assert r["trips"] == 3 == body["trips"] and len(r["reloads"]) == 2
        assert len(r["stops"]) == 12 and len(r["legs"]) == 13
        for t in (1, 2, 3):
            assert sum(s["demand"] for s in r["stops"] if s["trip"] == t) <= 5
        for rl in r["reloads"]:
            assert rl["leave_min"] == pytest.approx(rl["arrival_min"] + 10)
            assert r["legs"][rl["before_stop"]][rl["split"]] == [26.85, 75.80]  # passes the depot
        # add + cancel keeps the trips; a live re-plan mid-day keeps every order exactly once
        again = c.post(f"/runs/{body['run_id']}/reoptimize", json={
            "cancel": ["o0"], "add": [{"id": "new1", "lat": 26.86, "lon": 75.81}]}).json()
        assert again["vehicles_used"] == 1 and again["unassigned"] == []
        mid = r["reloads"][0]["leave"]
        live = c.post(f"/runs/{body['run_id']}/replan_live", json={"now": mid, "time_limit": 0.2}).json()
        ids = [s["id"] for s in live["routes"][0]["stops"]]
        assert sorted(ids) == sorted(o["id"] for o in p["orders"])
        assert live["routes"][0]["trips"] == 3
        times = [s["start_min"] for s in live["routes"][0]["stops"]]
        assert times == sorted(times)
        # with a known position, the new route passes through it at that time
        where = [26.8555, 75.8055]
        live = c.post(f"/runs/{body['run_id']}/replan_live",
                      json={"now": "11:05", "positions": {"1": where}, "time_limit": 0.2}).json()
        r = live["routes"][0]
        assert r["here"]["pos"] == where and r["here"]["at"] == 5
        assert r["legs"][r["here"]["before_stop"]][r["here"]["split"]] == pytest.approx(where, abs=1e-3)
        assert r["stops"][r["here"]["before_stop"]]["arrival_min"] >= 5


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_orders_that_cannot_fit_are_listed_with_a_fix():
    p = dict(plan(), vehicles=1, capacity=50, day_end="20:00", late_ok=False)
    for o in p["orders"]:  # 12 stops of 10 minutes inside one hour: too much for one scooter
        o["window_start"], o["window_end"], o["service_min"] = "12:00", "13:00", 10
    p["orders"][0]["demand"] = 99
    with TestClient(app) as c:
        body = c.post("/plan", json=p).json()
        assert not body["feasible"] and body["vehicles_used"] == 1 and body["errors"] == []
        why = {u["id"]: u["reason"] for u in body["unassigned"]}
        assert why.pop("o0") == "too_big"
        assert why and set(why.values()) == {"no_time"}
        assert any("scooter" in s for s in body["suggestions"])
        assert len(why) + 1 + len(body["routes"][0]["stops"]) == 12


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_two_kitchens_each_use_their_own_scooters():
    p = dict(plan(), vehicles=1, extra_kitchens=[{"name": "North", "lat": 26.95, "lon": 75.80, "vehicles": 2}])
    for i, o in enumerate(p["orders"]):
        o["window_start"] = o["window_end"] = None
        if i % 2:
            o["lat"] += 0.1  # close to the north kitchen
    with TestClient(app) as c:
        body = c.post("/plan", json=p).json()
        assert body["feasible"] and [k["name"] for k in body["kitchens"]][1] == "North"
        seen = []
        for r in body["routes"]:
            home = body["kitchens"][r["kitchen"]]
            assert r["legs"][0][0] == r["legs"][-1][-1] == [home["lat"], home["lon"]]
            assert all((s["lat"] > 26.9) == (r["kitchen"] == 1) for s in r["stops"])
            seen += [s["id"] for s in r["stops"]]
        assert sorted(seen) == sorted(o["id"] for o in p["orders"])
        for k, kitchen in enumerate(body["kitchens"]):
            assert sum(r["kitchen"] == k for r in body["routes"]) <= kitchen["vehicles"]
        # a kitchen without enough scooters passes orders to the other one
        p.update(capacity=3, multi_trip=False)
        p["extra_kitchens"][0]["vehicles"] = 4
        body = c.post("/plan", json=p).json()
        planned = sum(len(r["stops"]) for r in body["routes"])
        assert planned + len(body["unassigned"]) == 12 and any(
            s["lat"] < 26.9 for r in body["routes"] if r["kitchen"] == 1 for s in r["stops"])


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_changes_during_the_day_leave_delivered_stops_alone():
    p = dict(plan(), vehicles=2, capacity=6)
    for o in p["orders"]:
        o["window_start"], o["window_end"] = None, None
    with TestClient(app) as c:
        body = c.post("/plan", json=p).json()
        stops = sorted((s for r in body["routes"] for s in r["stops"]), key=lambda s: s["start_min"])
        now = stops[4]["start_min"] + stops[4]["service_min"] + 1
        clock = f"{int(p['day_start'][:2]) + int(now) // 60:02d}:{int(now) % 60:02d}"
        # the API rounds to minutes, so compare with the same rounded clock
        now = int(now)
        done = {s["id"]: (s["arrival_min"], s["start_min"]) for s in stops if s["start_min"] + s["service_min"] <= now}
        assert len(done) >= 4
        url = f"/runs/{body['run_id']}/reoptimize"
        assert c.post(url, json={"now": clock, "cancel": [stops[0]["id"]]}).status_code == 400
        new = c.post(url, json={"now": clock, "cancel": [stops[-1]["id"]],
                                "add": [{"id": "late1", "lat": 26.87, "lon": 75.82}]}).json()
        after = {s["id"]: s for r in new["routes"] for s in r["stops"]}
        assert stops[-1]["id"] not in after and len(after) == 12 and new["unassigned"] == []
        for i, (arrival, start) in done.items():
            assert (after[i]["arrival_min"], after[i]["start_min"]) == (arrival, start)
        assert all(s["start_min"] >= now for i, s in after.items() if i not in done)
        # the new box was still in the kitchen: its trip leaves after the order came in
        r = next(r for r in new["routes"] if any(s["id"] == "late1" for s in r["stops"]))
        i = next(i for i, s in enumerate(r["stops"]) if s["id"] == "late1")
        assert max(x["leave_min"] for x in r["reloads"] if x["before_stop"] <= i) >= now
        for t in range(1, r["trips"] + 1):
            assert sum(s["demand"] for s in r["stops"] if s["trip"] == t) <= 6
        # changing it again works on the changed plan
        again = c.post(f"/runs/{new['run_id']}/reoptimize", json={"now": clock, "cancel": ["late1"]}).json()
        assert len([s for r in again["routes"] for s in r["stops"]]) == 11
        # a new address for a box that is already on its way stays on the same scooter
        k, moving = next((k, s) for k, r in enumerate(body["routes"]) for s in r["stops"]
                         if s["trip"] == 1 and s["id"] not in done)
        order = dict(next(o for o in p["orders"] if o["id"] == moving["id"]), lat=26.845, lon=75.79)
        edit = c.post(url, json={"now": clock, "cancel": [moving["id"]], "add": [order]}).json()
        s = next(s for s in edit["routes"][k]["stops"] if s["id"] == moving["id"])
        assert (s["lat"], s["lon"], s["trip"]) == (26.845, 75.79, 1)
        assert len([s for r in edit["routes"] for s in r["stops"]]) == 12


def test_best_of_several_starts():
    """Side by side starts never give a worse plan than the first start alone."""
    from api.plan import PlanRequest, build_instance
    inst = build_instance(PlanRequest(**plan(25)), None)
    one = vrp_io.solve(inst, "savings+ls+sa", 60, 1, iterations=2000)
    many = vrp_io.solve_variants(inst, [{"seed": s} for s in (1, 2, 3)], iterations=2000, time_limit=60)
    assert many[0]["distance"] == one["distance"]  # same seed, same answer
    best = vrp_io.solve_best(inst, "savings+ls+sa", 0.3, 1, starts=3)
    assert best["feasible"] and vrp_io.validate(inst, best["routes"])[0]


def test_simpler_queries_for_kitchen_addresses():
    from api.main import simpler_queries
    q = simpler_queries("• State Central Library, Cubbon Park Rd, near Ambedkar Veedhi, Bengaluru")
    assert q[0].startswith("State Central Library") and "near" not in q[1]
    assert "Cubbon Park Rd, Bengaluru" in q


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_orders_that_miss_their_time_go_out_late_on_a_later_trip():
    p = dict(plan(), vehicles=1, capacity=5, day_end="16:00", algo="savings+ls+rr", time_limit=1)
    for o in p["orders"]:  # 12 stops of 10 minutes inside one hour: too much for one scooter
        o["window_start"], o["window_end"], o["service_min"] = "12:00", "13:00", 10
    with TestClient(app) as c:
        strict = c.post("/plan", json=dict(p, late_ok=False)).json()
        body = c.post("/plan", json=p).json()
        on_time = {s["id"] for s in strict["routes"][0]["stops"]}
        stops = body["routes"][0]["stops"]
        late = {s["id"] for s in stops if s["late"]}
        assert strict["unassigned"] and not body["unassigned"] and len(stops) == 12
        assert on_time == {s["id"] for s in stops if not s["late"]}  # nobody on time became late
        assert late and all(s["trip"] > 1 for s in stops if s["late"]) and body["late_stops"] == len(late)
        assert body["routes"][0]["return"] <= "16:00" and body["errors"] == []
        assert not body["checks"]["engine_errors"] and not body["checks"]["python_errors"]
        # comparisons use the plan with every promised time kept
        assert body["on_time_plan"] == {"total_km": strict["total_km"], "undelivered": len(strict["unassigned"])}


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_ruin_and_recreate_keeps_the_fleet_and_box_limits():
    p = dict(plan(40), vehicles=2, capacity=8, algo="savings+ls+rr", time_limit=1, day_end="16:00")
    with TestClient(app) as c:
        body = c.post("/plan", json=p).json()
    assert body["vehicles_used"] <= 2 and len(body["routes"]) <= 2
    assert all(r["load"] <= 8 for r in body["routes"])
    assert not body["checks"]["engine_errors"] and not body["checks"]["python_errors"]


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_order_outside_shift_gets_its_own_reason():
    p = plan(4)
    p["day_start"], p["day_end"] = "13:00", "15:00"
    p["orders"][0]["window_start"], p["orders"][0]["window_end"] = "11:00", "12:00"
    for o in p["orders"][1:]:
        o["window_start"], o["window_end"] = "13:15", "14:30"
    with TestClient(app) as c:
        body = c.post("/plan", json=p).json()
    assert [(u["id"], u["reason"]) for u in body["unassigned"]] == [("o0", "outside_shift")]


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_plan_is_checked_twice_and_ortools_compares():
    pytest.importorskip("ortools")
    with TestClient(app) as c:
        body = c.post("/plan", json=plan()).json()
        assert body["checks"]["python_ran"] and not body["checks"]["python_errors"]
        assert not body["checks"]["engine_errors"]
        row = c.post("/compare", json={"plan": plan(), "algos": ["ortools"]}).json()[0]
        assert row["algorithm"] == "ortools" and row["total_km"] > 0


def test_vehicle_count_has_no_hidden_cap_and_type_is_kept():
    from api.plan import PlanRequest
    req = PlanRequest(**dict(plan(), vehicles=500, vehicle_name="van"))
    assert req.vehicles == 500 and req.vehicle_name == "van"


def _grid_graph(tmp_path, W=30):
    import json as _json
    nodes = [[26.83 + r * 0.0015, 75.78 + c * 0.0015] for r in range(W) for c in range(W)]
    edges = []
    for r in range(W):
        for c in range(W):
            u = r * W + c
            for v in ([u + 1] if c + 1 < W else []) + ([u + W] if r + 1 < W else []):
                d = vrp_io.haversine_m(*nodes[u], *nodes[v])
                edges += [[u, v, d], [v, u, d]]
    g = tmp_path / "graph.json"
    g.write_text(_json.dumps({"nodes": nodes, "edges": edges}))
    return g, nodes


def _uses(routes, u, v):
    for rt in routes:
        for leg in rt["leg_nodes"]:
            for a, b in zip(leg, leg[1:]):
                if {a, b} == {u, v}:
                    return True
    return False


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_blocked_road_is_never_driven(tmp_path, monkeypatch):
    """Block a street a route drives on: the live re-plan, a new plan and the drawn paths
    must all avoid it (fails if any leg still crosses the blocked edge)."""
    g, nodes = _grid_graph(tmp_path)
    monkeypatch.setenv("ROAD_GRAPH", str(g))
    with TestClient(app) as c:
        body = c.post("/plan", json=plan(8)).json()
        leg = max((leg for rt in body["routes"] for leg in rt["leg_nodes"]), key=len)
        u, v = leg[len(leg) // 2], leg[len(leg) // 2 + 1]
        assert _uses(body["routes"], u, v)
        mid = [(nodes[u][0] + nodes[v][0]) / 2, (nodes[u][1] + nodes[v][1]) / 2]
        ev = c.post("/roads/events", json={"lat": mid[0], "lon": mid[1], "kind": "closed"}).json()
        try:
            assert {ev["u"], ev["v"]} == {u, v}
            live = c.post(f"/runs/{body['run_id']}/replan_live", json={"now": "11:00", "positions": {}}).json()
            assert not _uses(live["routes"], u, v), "live re-plan still drives through the blocked road"
            fresh = c.post("/plan", json=plan(8)).json()
            assert not _uses(fresh["routes"], u, v), "new plan drives through the blocked road"
        finally:
            c.delete(f"/roads/events/{ev['id']}")


def test_blocking_one_half_of_a_divided_road_blocks_both(tmp_path):
    """Two one-way carriageways 20 m apart (east- and westbound) and a side street: closing
    the eastbound one also finds the westbound one."""
    import json as _json
    from roads import conditions as rc
    nodes = [[26.85, 75.80], [26.85, 75.81], [26.85018, 75.81], [26.85018, 75.80], [26.86, 75.80]]
    edges = [[0, 1, 1000], [2, 3, 1000], [0, 4, 1100], [4, 0, 1100]]
    g = tmp_path / "graph.json"
    g.write_text(_json.dumps({"nodes": nodes, "edges": edges}))
    e = rc.nearest_edge(26.85, 75.805, g)
    assert (e["u"], e["v"]) == (0, 1) and not e["two_way"]
    assert [(p["u"], p["v"]) for p in rc.parallel_edges(e, g)] == [(2, 3)]

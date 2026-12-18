"""The Amazon comparison, on a tiny made-up route in the dataset's format."""
import json

import pytest
from fastapi.testclient import TestClient

from api import amazon
from api.main import app
from bench import vrp_io
from bench.fetch_amazon_demo import iter_top_level

RID = "RouteID_00000000-aaaa"


def fake_route():
    pos = {"ST": (47.60, -122.33), "A": (47.61, -122.33), "B": (47.62, -122.33), "C": (47.63, -122.33)}
    stops = {k: {"lat": a, "lng": b, "type": "Station" if k == "ST" else "Dropoff", "zone_id": None}
             for k, (a, b) in pos.items()}
    times = {a: {b: abs(pos[a][0] - pos[b][0]) * 30000 for b in pos} for a in pos}
    box = {"P1": {"time_window": {"start_time_utc": None, "end_time_utc": None},
                  "planned_service_time_seconds": 60, "dimensions": {"depth_cm": 1, "height_cm": 1, "width_cm": 1}}}
    return {"id": RID, "city": "Seattle",
            "route": {"station_code": "DSE4", "date_YYYY_MM_DD": "2018-07-28", "departure_time_utc": "15:00:00",
                      "executor_capacity_cm3": 100.0, "route_score": "High", "stops": stops},
            "actual": {"ST": 0, "B": 1, "A": 2, "C": 3}, "packages": {k: box for k in "ABC"}, "travel_times": times}


def test_our_plan_next_to_the_drivers(tmp_path, monkeypatch):
    try:
        vrp_io.find_solver()
    except FileNotFoundError:
        pytest.skip("build the C++ solver first")
    (tmp_path / "routes").mkdir()
    (tmp_path / "routes" / f"{RID}.json").write_text(json.dumps(fake_route()))
    monkeypatch.setattr(amazon, "DATA", tmp_path)
    for f in (amazon._load, amazon._list, amazon._compare):
        f.cache_clear()
    with TestClient(app) as c:
        assert [(r["city"], r["stops"], r["start"]) for r in c.get("/amazon/routes").json()] == [("Seattle", 3, "08:00")]
        r = c.get(f"/amazon/routes/{RID}/compare?seconds=0.2").json()
        assert c.get("/amazon/routes/RouteID_ff/compare").status_code == 404
    assert [s["id"] for s in r["driver"]["stops"]] == ["B", "A", "C"]
    assert r["driver"]["drive_min"] == pytest.approx(40) and r["ours"]["drive_min"] == pytest.approx(30)
    assert r["ours"]["return_min"] == pytest.approx(33)  # 30 min driving + 3 x 1 min at the door
    for f in (amazon._load, amazon._list, amazon._compare):
        f.cache_clear()


def test_streaming_reader_splits_routes(monkeypatch):
    import io
    from bench import fetch_amazon_demo
    text = '{"RouteID_a": {"x": NaN, "y": {"z": 1}}, "RouteID_b": {"x": 2}}'
    monkeypatch.setattr(fetch_amazon_demo, "_open", lambda name, d: io.BytesIO(text.encode()))
    got = dict(iter_top_level("any"))
    assert list(got) == ["RouteID_a", "RouteID_b"] and got["RouteID_a"]["y"] == {"z": 1} and got["RouteID_b"] == {"x": 2}

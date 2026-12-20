"""Street maps on demand: building the graph from OSM ways, and choosing / reusing maps."""
import json

import pytest

from bench.vrp_io import haversine_m
from roads import areas, streetmap


def way(nodes, **tags):
    """nodes: {osm id: (lat, lon)} in order."""
    return {"type": "way", "nodes": list(nodes), "geometry": [{"lat": a, "lon": b} for a, b in nodes.values()],
            "tags": {"highway": "residential", **tags}}


SQUARE = {1: (10.0, 20.0), 2: (10.0, 20.01), 3: (10.01, 20.01), 4: (10.01, 20.0)}


def test_graph_from_ways():
    ring = {**SQUARE}
    ways = [way({k: ring[k] for k in (1, 2, 3)}, name="Ring"), way({k: ring[k] for k in (3, 4)}),
            way({k: ring[k] for k in (4, 1)}, oneway="yes", highway="primary"),
            way({1: ring[1], 9: (9.99, 20.0)}, oneway="yes"),        # leads out and never back
            way({3: ring[3], 8: (10.02, 20.01)}, access="private")]
    g = streetmap.build_graph(ways)
    at = {tuple(n): i for i, n in enumerate(g["nodes"])}
    assert set(at) == set(SQUARE.values())  # the dead-end one-way and the private road are gone
    edges = {(u, v): (m, c) for u, v, m, c in g["edges"]}
    a, d = at[SQUARE[1]], at[SQUARE[4]]
    assert (d, a) in edges and (a, d) not in edges and edges[(d, a)][1] == "major"
    # the corner at 2 is no junction, but it is a real bend, so it stays
    assert (a, at[SQUARE[2]]) in edges
    assert edges[(a, at[SQUARE[2]])][0] == pytest.approx(haversine_m(*SQUARE[1], *SQUARE[2]), abs=0.1)
    assert [s["name"] for s in streetmap.street_names(ways)] == ["Ring"]


def test_small_bends_are_straightened_but_keep_their_length():
    zigzag = {i: (10.0 + (0.00005 if i % 2 else 0), 20.0 + i * 0.001) for i in range(11)}  # about 5 m sideways
    g = streetmap.build_graph([way(zigzag)])
    assert len(g["nodes"]) == 2
    pts = list(zigzag.values())
    assert g["edges"][0][2] == pytest.approx(sum(haversine_m(*p, *q) for p, q in zip(pts, pts[1:])), abs=0.1)


def test_groups_and_boxes():
    berlin, pune, pune2 = (52.52, 13.40), (18.52, 73.85), (18.53, 73.86)
    groups = areas.groups_for([berlin, pune, pune2], [(52.53, 13.41), (18.50, 73.80), (0.0, 0.0)])
    assert len(groups) == 2 and sorted(map(len, groups)) == [2, 3]  # one map per city, the stray order in none
    assert areas.far_orders([berlin, pune], [(52.53, 13.41), (0.0, 0.0)]) == [1]
    # 1.5 km is 1.5 km at any latitude
    for lat in (0.0, 52.5, 69.6):
        s, w, n, e = areas.box_around([(lat, 10.0)], 1.5)
        assert haversine_m(lat, w, lat, e) == pytest.approx(3000, rel=0.02)
        assert haversine_m(s, 10, n, 10) == pytest.approx(3000, rel=0.02)
    wide = [(18.0, 73.0), (18.4, 73.5)]
    boxes = areas.street_boxes(wide, areas.box_around(wide, 1.5))
    assert len(boxes) == 2 and all(any(areas.inside(p, b) for b in boxes) for p in wide)


def test_maps_are_downloaded_once_and_reused(tmp_path, monkeypatch):
    calls = []
    grid = [way({(r, c): (r / 100, c / 100) for c in range(-9, 10)}, name=f"Street {r}") for r in range(-9, 10)]
    grid += [way({(r, c): (r / 100, c / 100) for r in range(-9, 10)}) for c in range(-9, 10)]

    def fetch(_box, _streets):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the free map servers are busy right now")
        return grid

    monkeypatch.delenv("ROAD_GRAPH", raising=False)
    monkeypatch.setattr(areas, "DATA", tmp_path)
    monkeypatch.setattr(areas, "_jobs", {})
    monkeypatch.setattr(areas, "RETRY_S", 0)
    monkeypatch.setattr(streetmap, "fetch_streets", fetch)
    monkeypatch.setattr(streetmap, "fetch_places", lambda _box: [{"name": "Middle", "lat": 0.0, "lon": 0.0}])
    monkeypatch.setitem(areas.REVERSE, "lookup", lambda la, lo: {"city": "Null Town", "country": "XX"})
    home, order = (0.0, 0.0), (0.01, 0.01)
    assert areas.graph_for([home], [order]) is None
    failed = areas._download  # run the first download to its end by hand
    areas._jobs["k"] = {"status": "loading"}
    failed("k", [home], (-0.1, -0.1, 0.1, 0.1), [(-0.1, -0.1, 0.1, 0.1)])
    assert areas._jobs["k"]["status"] == "failed" and areas.graph_for([home], [order]) is None
    ready = areas.prepare([home], [order], wait=True)
    assert (ready["status"], ready["city"], ready["country"]) == ("ready", "Null Town", "XX")
    graph = areas.graph_for([home], [order])
    assert len(json.loads(graph.read_text())["nodes"]) == 19 * 19
    assert areas.prepare([home], [(0.02, 0.02)])["status"] == "ready" and len(calls) == 2  # covered: no new download
    assert areas.graph_for([home], [(0.2, 0.2)]) is None  # outside this map


def test_area_cap_skips_download(tmp_path, monkeypatch):
    """On a small server a too-big area is not downloaded; plans fall back to estimates."""
    monkeypatch.setattr(areas, "DATA", tmp_path)
    monkeypatch.setattr(areas, "MAX_AREA_KM2", 1.0)
    monkeypatch.setattr(areas.streetmap, "fetch_streets",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not download")))
    state = areas.prepare([(26.9, 75.8)], [(26.95, 75.85)])
    assert state["status"] == "failed" and "too big" in state["error"]

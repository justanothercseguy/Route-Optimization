"""Road tools on a synthetic grid graph (no OSM download needed)."""
import json
import math

import pytest

from bench import vrp_io

try:
    vrp_io.find_solver()
    HAVE = True
except FileNotFoundError:
    HAVE = False


@pytest.mark.skipif(not HAVE, reason="build the C++ solver first")
def test_matrix_and_path_on_grid(tmp_path):
    from roads.road_matrix import road_matrix, shortest_path
    W = 10
    nodes = [[26.85 + r * 0.001, 75.80 + c * 0.001] for r in range(W) for c in range(W)]
    edges = []
    for r in range(W):
        for c in range(W):
            u = r * W + c
            for v in ([u + 1] if c + 1 < W else []) + ([u + W] if r + 1 < W else []):
                d = vrp_io.haversine_m(*nodes[u], *nodes[v])
                edges += [[u, v, d], [v, u, d]]
    g = tmp_path / "g.json"
    g.write_text(json.dumps({"nodes": nodes, "edges": edges}))
    m, snapped = road_matrix(g, [tuple(nodes[0]), tuple(nodes[99]), tuple(nodes[9])])
    assert snapped == [0, 99, 9]
    assert m[0][0] == 0
    assert m[0][1] == pytest.approx(m[1][0], rel=1e-9)
    # Manhattan-style grid: corner to corner = 9 steps right + 9 steps up
    assert m[0][2] == pytest.approx(sum(vrp_io.haversine_m(*nodes[c], *nodes[c + 1]) for c in range(9)))
    for method in ("dijkstra", "astar", "bidir"):
        r = shortest_path(g, tuple(nodes[0]), tuple(nodes[99]), method)
        assert r["distance"] == pytest.approx(m[0][1])
    assert not math.isinf(m[1][2])

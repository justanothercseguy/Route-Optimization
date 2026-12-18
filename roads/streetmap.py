"""Streets and place names from OpenStreetMap for any box on Earth (Overpass API).

Raw OSM data is a list of ways (polylines of nodes). build_graph turns it into the road graph
the C++ solver reads:
  1. junctions   a node used by two ways, or at the end of a way, becomes a graph node;
  2. shape       between junctions we keep only the bends that matter (Douglas-Peucker, 15 m),
                 so lines look right on the map and the graph stays small;
  3. one-way     a one-way street gives one directed edge, any other street two;
  4. connected   only the largest strongly connected part is kept (Kosaraju, O(V + E)), so
                 that every stop can reach every other one.
Map data (c) OpenStreetMap contributors, ODbL.
"""
from __future__ import annotations

import json
import math
import os
import time
import urllib.parse
import urllib.request

from bench.vrp_io import haversine_m
from roads.traffic_profile import road_class

Box = tuple[float, float, float, float]  # south, west, north, east

# Public servers, tried in this order. Set OVERPASS_URLS (comma separated) to use your own.
SERVERS = [u.strip() for u in os.environ.get(
    "OVERPASS_URLS", "https://maps.mail.ru/osm/tools/overpass/api/interpreter,"
                     "https://overpass.private.coffee/api/interpreter,"
                     "https://overpass.kumi.systems/api/interpreter").split(",") if u.strip()]
USER_AGENT = os.environ.get("GEOCODER_USER_AGENT", "route-optimizer-demo")
MAIN = "motorway|trunk|primary|secondary|tertiary"
ALL = MAIN + "|unclassified|residential|living_street|road"
BEND_M = 15  # bends smaller than this are straightened (the true length is kept)


def overpass(query: str, timeout: int = 180) -> list[dict]:
    """Run a query on the first server that answers properly. The free servers are often busy
    for a few seconds, so go round twice more, after a pause."""
    data = urllib.parse.urlencode({"data": f"[out:json][timeout:{timeout}];{query}"}).encode()
    for pause in (0, 6, 15):
        time.sleep(pause)
        problems = []
        for url in SERVERS:
            try:
                req = urllib.request.Request(url, data, {"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=timeout + 20) as r:
                    res = json.loads(r.read())  # a busy server may answer 200 with an HTML error page
                if "error" in res.get("remark", ""):  # ran out of time or memory: the data is cut off
                    raise ValueError(res["remark"])
                return res["elements"]
            except Exception as e:  # noqa: BLE001 - try the next server
                problems.append(f"{urllib.parse.urlparse(url).netloc}: {str(e)[:80]}")
    print("map download failed:", "; ".join(problems))
    raise RuntimeError("the free map servers are busy right now")


def _bbox(b: Box) -> str:
    return "({:.5f},{:.5f},{:.5f},{:.5f})".format(*b)


def fetch_streets(main_box: Box, street_boxes: list[Box]) -> list[dict]:
    """Main roads in main_box plus every street in street_boxes."""
    parts = "".join(f'way["highway"~"^({ALL})(_link)?$"]{_bbox(b)};' for b in street_boxes)
    if street_boxes != [main_box]:
        parts += f'way["highway"~"^({MAIN})(_link)?$"]{_bbox(main_box)};'
    return overpass(f"({parts});out body geom qt;")


def fetch_places(box: Box) -> list[dict]:
    """Named areas: suburbs and villages, but also housing colonies and stations, because in
    many cities those are the names people put in an address."""
    b = _bbox(box)
    kinds = "city|town|suburb|quarter|neighbourhood|locality|village|hamlet"
    els = overpass(f'(node["place"~"^({kinds})$"]["name"]{b};way["place"~"^({kinds})$"]["name"]{b};'
                   f'way["landuse"="residential"]["name"]{b};node["railway"="station"]["name"]{b};);out tags center qt;')
    out = {}
    for e in els:
        at = e.get("center", e)
        if "lat" not in at:
            continue
        tags = e["tags"]
        for name in {tags.get("name"), tags.get("name:en")} - {None, ""}:
            # the same name twice: a real place beats a station or a colony
            if name not in out or "place" in tags:
                out[name] = [round(at["lat"], 6), round(at["lon"], 6)]
    return [{"name": n, "lat": la, "lon": lo} for n, (la, lo) in sorted(out.items())]


def street_names(ways: list[dict]) -> list[dict]:
    """One entry per street name, at the middle of its longest way."""
    best = {}
    for w in ways:
        g = w["geometry"]
        tags = w.get("tags", {})
        for name in {tags.get("name"), tags.get("name:en")} - {None, ""}:
            if name not in best or len(g) > best[name][0]:
                p = g[len(g) // 2]
                best[name] = (len(g), p["lat"], p["lon"])
    return [{"name": n, "lat": la, "lon": lo} for n, (_, la, lo) in sorted(best.items())]


def _direction(tags: dict) -> int:
    """1 = only along the way, -1 = only against it, 0 = both."""
    one = tags.get("oneway", "")
    if one in ("-1", "reverse"):
        return -1
    if one in ("yes", "1", "true"):
        return 1
    if one != "no" and (tags.get("junction") == "roundabout" or tags.get("highway") == "motorway"):
        return 1
    return 0


def _keep_bends(pts: list[tuple[float, float]]) -> list[int]:
    """Douglas-Peucker: indices of the points needed to stay within BEND_M of the line."""
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    kx = 111320 * math.cos(math.radians(pts[0][0]))
    xy = [(lon * kx, lat * 110540) for lat, lon in pts]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = xy[a], xy[b]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        far, where = BEND_M, None
        for i in range(a + 1, b):
            px, py = xy[i][0] - ax, xy[i][1] - ay
            t = max(0.0, min(1.0, (px * dx + py * dy) / L2)) if L2 else 0.0
            d = math.hypot(px - t * dx, py - t * dy)
            if d > far:
                far, where = d, i
        if where is not None:
            keep.add(where)
            stack += [(a, where), (where, b)]
    return sorted(keep)


def largest_component(n: int, edges) -> set[int]:
    """Largest strongly connected component (Kosaraju, without recursion)."""
    out, back = [[] for _ in range(n)], [[] for _ in range(n)]
    for u, v in edges:
        out[u].append(v)
        back[v].append(u)
    seen, order = [False] * n, []
    for s in range(n):  # pass 1: nodes in order of finishing a depth-first search
        if seen[s]:
            continue
        seen[s] = True
        stack = [(s, iter(out[s]))]
        while stack:
            u, it = stack[-1]
            v = next((x for x in it if not seen[x]), None)
            if v is None:
                order.append(u)
                stack.pop()
            else:
                seen[v] = True
                stack.append((v, iter(out[v])))
    best: list[int] = []
    for s in reversed(order):  # pass 2: on reversed edges, each search is one component
        if not seen[s]:
            continue
        seen[s] = False
        comp = [s]
        for u in comp:
            for v in back[u]:
                if seen[v]:
                    seen[v] = False
                    comp.append(v)
        if len(comp) > len(best):
            best = comp
    return set(best)


def build_graph(ways: list[dict]) -> dict:
    """OSM ways -> {"nodes": [[lat, lon], ...], "edges": [[u, v, metres, class], ...]}."""
    ways = [w for w in ways if len(w.get("geometry", [])) >= 2 and None not in w["geometry"]
            and w["tags"].get("area") != "yes" and w["tags"].get("access") not in ("private", "no")
            and w["tags"].get("motor_vehicle") != "no"]
    uses: dict[int, int] = {}
    for w in ways:
        for i, n in enumerate(w["nodes"]):
            uses[n] = uses.get(n, 0) + (2 if i in (0, len(w["nodes"]) - 1) else 1)
    ids: dict[int, int] = {}
    nodes: list[list[float]] = []
    best: dict[tuple[int, int], tuple[float, str]] = {}

    def node(osm_id: int, p: tuple[float, float]) -> int:
        if osm_id not in ids:
            ids[osm_id] = len(nodes)
            nodes.append([round(p[0], 6), round(p[1], 6)])
        return ids[osm_id]

    for w in ways:
        pts = [(p["lat"], p["lon"]) for p in w["geometry"]]
        cls, way = road_class(w["tags"]["highway"]), _direction(w["tags"])
        cuts = [i for i, n in enumerate(w["nodes"]) if uses[n] > 1]
        for a, b in zip(cuts, cuts[1:]):
            bends = [a + i for i in _keep_bends(pts[a:b + 1])]
            for i, j in zip(bends, bends[1:]):
                metres = sum(haversine_m(*p, *q) for p, q in zip(pts[i:j], pts[i + 1:j + 1]))
                u, v = node(w["nodes"][i], pts[i]), node(w["nodes"][j], pts[j])
                for pair in ([(u, v)] if way > 0 else [(v, u)] if way < 0 else [(u, v), (v, u)]):
                    if u != v and (pair not in best or metres < best[pair][0]):
                        best[pair] = (metres, cls)
    keep = largest_component(len(nodes), best) if nodes else set()
    new = {old: i for i, old in enumerate(sorted(keep))}
    return {"nodes": [nodes[i] for i in sorted(keep)],
            "edges": [[new[u], new[v], round(m, 2), cls] for (u, v), (m, cls) in best.items() if u in new and v in new]}

"""Download a Jaipur road network (and building footprints) from OpenStreetMap.

    pip install osmnx
    python -m roads.download_osm                       # default area: south Jaipur
    python -m roads.download_osm --graph-only --center 26.88 75.80 --radius 11000   # most of the city
    python -m roads.download_osm --place "Jaipur, Rajasthan, India"   # whole city (bigger)

Writes (git-ignored):
    data/jaipur/graph.json      {"nodes": [[lat, lon], ...], "edges": [[u, v, length_m, class], ...]}
    data/jaipur/buildings.json  [[lat, lon], ...]  building centroids (delivery addresses)
    data/jaipur/localities.json [{"name", "lat", "lon", "kind"}]  suburb / neighbourhood /
                                quarter / locality names from OSM — the address matcher's
                                vocabulary (no hand-written list needed, works for any city)

OSM data is © OpenStreetMap contributors, ODbL licence. Downloads go through the
Overpass API — keep requests small and infrequent.
"""
from __future__ import annotations

import argparse
import json
import os

from bench.vrp_io import REPO_ROOT

OUT = REPO_ROOT / "data" / "jaipur"
# Malviya Nagar / Jawahar Circle / Mansarovar area — a few km across: big enough to be
# realistic, small enough to download quickly.
DEFAULT_CENTER = (26.8530, 75.8050)


def export_graph(G) -> dict:
    """OSMnx MultiDiGraph -> compact JSON with integer node ids 0..V-1.

    One-way streets stay one-way (the graph is directed). Parallel edges are
    collapsed to the shortest one. A 4th field gives the road class (major /
    secondary / local) used by the time-of-day traffic profiles.
    """
    from roads.traffic_profile import road_class
    ids = {osm_id: i for i, osm_id in enumerate(G.nodes)}
    nodes = [[G.nodes[n]["y"], G.nodes[n]["x"]] for n in G.nodes]
    best: dict[tuple[int, int], tuple[float, str]] = {}
    for u, v, data in G.edges(data=True):
        key = (ids[u], ids[v])
        length = float(data.get("length", 0.0))
        if key not in best or length < best[key][0]:
            best[key] = (length, road_class(data.get("highway")))
    edges = [[u, v, round(w, 2), cls] for (u, v), (w, cls) in best.items()]
    return {"nodes": nodes, "edges": edges}


LOCALITY_TAGS = {"place": ["suburb", "neighbourhood", "quarter", "locality", "hamlet", "village"]}


def export_localities(gdf) -> list[dict]:
    """OSM place features -> [{"name", "lat", "lon", "kind"}], one entry per distinct name."""
    out, seen = [], set()
    pts = gdf.geometry.to_crs(gdf.estimate_utm_crs()).centroid.to_crs(epsg=4326)
    for (_, row), c in zip(gdf.iterrows(), pts):
        names = {row.get("name"), row.get("name:en")}
        for name in names:
            if not isinstance(name, str) or not name.strip() or c is None or c.is_empty:
                continue
            key = name.strip().lower()
            if key in seen:
                continue
            seen.add(key)
            out.append({"name": name.strip(), "lat": round(c.y, 6), "lon": round(c.x, 6),
                        "kind": row.get("place", "")})
    return sorted(out, key=lambda d: d["name"])


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--place", default=None, help="place name for OSMnx (default: radius around centre)")
    p.add_argument("--radius", type=float, default=3000, help="metres around the default centre")
    p.add_argument("--center", type=float, nargs=2, default=DEFAULT_CENTER, metavar=("LAT", "LON"))
    p.add_argument("--graph-only", action="store_true", help="only download the road network")
    a = p.parse_args(argv)
    import osmnx as ox

    ox.settings.overpass_url = os.environ.get("OVERPASS_URL", ox.settings.overpass_url)
    if a.graph_only:  # same city, larger area: leaves localities.json and buildings.json alone
        G = ox.graph_from_point(tuple(a.center), dist=a.radius, network_type="drive")
        G = ox.truncate.largest_component(G, strongly=True)
        g = export_graph(G)
        (OUT / "graph.json").write_text(json.dumps(g))
        print(f"graph: {len(g['nodes'])} nodes, {len(g['edges'])} edges -> {OUT / 'graph.json'}")
        return

    if a.place:
        G = ox.graph_from_place(a.place, network_type="drive")
    else:
        G = ox.graph_from_point(tuple(a.center), dist=a.radius, network_type="drive")
    # keep the largest strongly connected component so every stop can reach every other
    G = ox.truncate.largest_component(G, strongly=True)
    OUT.mkdir(parents=True, exist_ok=True)
    g = export_graph(G)
    (OUT / "graph.json").write_text(json.dumps(g))
    print(f"graph: {len(g['nodes'])} nodes, {len(g['edges'])} edges -> {OUT / 'graph.json'}")

    # Locality names for the address matcher: always for the whole city, even when the
    # road graph is only a small area.
    try:
        city = a.place or "Jaipur, Rajasthan, India"
        places = ox.features_from_place(city, tags=LOCALITY_TAGS)
        locs = export_localities(places)
        (OUT / "localities.json").write_text(json.dumps(locs, ensure_ascii=False, indent=0))
        print(f"localities: {len(locs)} -> {OUT / 'localities.json'}")
    except Exception as e:  # noqa: BLE001
        print(f"locality download failed ({e}); the API will use its small built-in seed list")

    try:
        if a.place:
            feats = ox.features_from_place(a.place, tags={"building": True})
        else:
            feats = ox.features_from_point(tuple(a.center), tags={"building": True}, dist=a.radius)
        cents = feats.geometry.to_crs(feats.estimate_utm_crs()).centroid.to_crs(epsg=4326)
        pts = [[round(c.y, 6), round(c.x, 6)] for c in cents if c is not None and not c.is_empty]
        (OUT / "buildings.json").write_text(json.dumps(pts))
        print(f"buildings: {len(pts)} -> {OUT / 'buildings.json'}")
    except Exception as e:  # noqa: BLE001
        print(f"building download failed ({e}); make_instance will sample graph nodes instead")


if __name__ == "__main__":
    main()

"""Street map for each saved Amazon route, from OpenStreetMap.

    python -m bench.fetch_amazon_demo
    python -m roads.download_amazon_maps      # -> data/amazon/maps/<route id>.json

Used to draw the routes on real streets and to estimate their kilometres (Amazon's data has
travel times but no distances). To keep downloads small we take every street near the stops,
but only the bigger roads on the way to the delivery station, which can be 30 km away.
"""
from __future__ import annotations

import json

from bench.vrp_io import REPO_ROOT
from roads.areas import box_around
from roads.streetmap import build_graph, fetch_streets

DATA = REPO_ROOT / "data" / "amazon"


def main():
    (DATA / "maps").mkdir(parents=True, exist_ok=True)
    for path in sorted((DATA / "routes").glob("*.json")):
        out = DATA / "maps" / path.name
        if out.exists():
            continue
        stops = json.loads(path.read_text(encoding="utf-8"))["route"]["stops"].values()
        homes = [(s["lat"], s["lng"]) for s in stops if s["type"] != "Station"]
        everything = [(s["lat"], s["lng"]) for s in stops]
        try:
            g = build_graph(fetch_streets(box_around(everything, 1.5), [box_around(homes, 0.8)]))
        except RuntimeError as e:
            print(f"{path.stem[:20]}: {e}; run this again later", flush=True)
            continue
        out.write_text(json.dumps(g), encoding="utf-8")
        print(f"{path.stem[:20]}: {len(g['nodes'])} nodes, {len(g['edges'])} edges", flush=True)


if __name__ == "__main__":
    main()

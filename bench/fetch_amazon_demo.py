"""Save a few real Amazon Last Mile routes for the web app.

    python -m bench.fetch_amazon_demo                 # 3 routes per city -> data/amazon/routes/*.json

Source: 2021 Amazon Last Mile Routing Research Challenge, AWS Open Data, licence CC BY-NC 4.0
(attribution, non-commercial). The four files add up to 2.3 GB, but they all list the routes
in the same order, so we stream each one only until we have the routes we want.

Which routes: the FIRST ones in the file for each city among those Amazon scored "High"
(good driver routes). They are not picked by how well our solver does on them.
"""
from __future__ import annotations

import argparse
import codecs
import json
import re

from bench.parsers.amazon_lastmile import _open
from bench.vrp_io import REPO_ROOT

OUT = REPO_ROOT / "data" / "amazon" / "routes"
# Delivery stations are named after the airport code of their city.
CITIES = {"DLA": "Los Angeles", "DSE": "Seattle", "DCH": "Chicago", "DAU": "Austin", "DBO": "Boston"}


def iter_top_level(name: str):
    """Yield (key, value) of a huge {"RouteID_..": {...}, ...} file without reading all of it.

    Finds the end of a route by looking for the next `, "RouteID_` (ids never appear inside
    a value), then parses just that piece. json.loads accepts the NaN values in the file.
    """
    start = re.compile(r'"(RouteID_[^"]+)"\s*:\s*')
    decode = codecs.getincrementaldecoder("utf-8")().decode
    buf = ""
    with _open(name, None) as f:
        while True:
            chunk = f.read(1 << 18)
            buf += decode(chunk)
            while True:
                m = start.search(buf)
                nxt = start.search(buf, m.end()) if m else None
                if not nxt:
                    break
                yield m[1], json.loads(buf[m.end():nxt.start()].rstrip().rstrip(","))
                buf = buf[nxt.start():]
            if not chunk:
                m = start.search(buf)
                if m:
                    yield m[1], json.loads(buf[m.end():].rstrip()[:-1])
                return


def collect(name: str, wanted: list[str]) -> dict:
    found = {}
    for rid, value in iter_top_level(name):
        if rid in wanted:
            found[rid] = value
            if len(found) == len(wanted):
                break
    return found


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--per-city", type=int, default=3)
    a = p.parse_args(argv)
    routes, left = {}, {c: a.per_city for c in CITIES}
    for rid, r in iter_top_level("route_data.json"):
        c = r["station_code"][:3]
        if r["route_score"] == "High" and left.get(c, 0):
            routes[rid] = r
            left[c] -= 1
            if not any(left.values()):
                break
    print(f"{len(routes)} routes chosen; fetching their packages, travel times and driven order ...")
    ids = list(routes)
    parts = {n: collect(f"{n}.json", ids) for n in ("actual_sequences", "package_data", "travel_times")}
    OUT.mkdir(parents=True, exist_ok=True)
    for rid in ids:
        data = {"id": rid, "city": CITIES[routes[rid]["station_code"][:3]], "route": routes[rid],
                "actual": parts["actual_sequences"][rid]["actual"], "packages": parts["package_data"][rid],
                "travel_times": parts["travel_times"][rid]}
        (OUT / f"{rid}.json").write_text(json.dumps(data), encoding="utf-8")
        print(f"  {data['city']:<12} {len(data['actual']) - 1:>4} stops  {rid}")
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()

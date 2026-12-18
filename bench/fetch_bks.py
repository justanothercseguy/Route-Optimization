"""Fetch Solomon best-known solutions from the SINTEF "100 customers" page into
bench/bks/solomon.csv (columns: instance, vehicles, distance, reference).

    python -m bench.fetch_bks

The page is an HTML table; if its layout changes, copy the table by hand into
the CSV (these are published reference values, not our results).
"""
from __future__ import annotations

import csv
import re
import urllib.request
from pathlib import Path

URL = "https://www.sintef.no/projectweb/top/vrptw/100-customers/"
OUT = Path(__file__).resolve().parent / "bks" / "solomon.csv"


def parse_table(html: str) -> list[dict]:
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S | re.I):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
        if len(cells) >= 3 and re.fullmatch(r"[A-Z]{1,2}\d{3}", cells[0].upper()):
            try:
                rows.append({"instance": cells[0].upper(), "vehicles": int(cells[1]),
                             "distance": float(cells[2]), "reference": cells[3] if len(cells) > 3 else ""})
            except ValueError:
                continue
    return rows


def main():
    req = urllib.request.Request(URL, headers={"User-Agent": "route-optimizer-benchmarks"})
    html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    rows = parse_table(html)
    if not rows:
        raise SystemExit("could not find the table; copy it manually into " + str(OUT))
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["instance", "vehicles", "distance", "reference"])
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} best-known solutions to {OUT}")


if __name__ == "__main__":
    main()

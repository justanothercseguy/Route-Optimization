"""Discover benchmark instances under data/ and their best-known solutions (BKS).

data/solomon/*.txt                Solomon VRPTW (original format)
data/cvrplib/**/*.vrp (+ .sol)    CVRPLIB; BKS read from the matching .sol file
bench/bks/solomon.csv             Solomon BKS (instance,vehicles,distance), copied
                                  from the SINTEF page by fetch_bks.py
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterator

from bench.parsers.cvrplib import parse_vrplib, read_solution_cost
from bench.parsers.solomon import parse_solomon
from bench.vrp_io import REPO_ROOT

DATA = REPO_ROOT / "data"
BKS_DIR = Path(__file__).resolve().parent / "bks"


def load_bks_csv(path: Path) -> dict[str, float]:
    if not path.exists():
        return {}
    with path.open() as f:
        return {row["instance"].upper(): float(row["distance"]) for row in csv.DictReader(f)}


def iter_instances(families: list[str], data_dir: Path = DATA, limit: int | None = None,
                   name_filter: str | None = None) -> Iterator[tuple[dict, float | None]]:
    count = 0
    if "solomon" in families:
        bks = load_bks_csv(BKS_DIR / "solomon.csv")
        for f in sorted((data_dir / "solomon").glob("*.txt")):
            if name_filter and name_filter.lower() not in f.stem.lower():
                continue
            inst = parse_solomon(f)
            yield inst, bks.get(inst["name"].upper())
            count += 1
            if limit and count >= limit:
                return
    if "cvrplib" in families:
        for f in sorted((data_dir / "cvrplib").rglob("*.vrp")):
            if name_filter and name_filter.lower() not in f.stem.lower():
                continue
            inst = parse_vrplib(f)
            yield inst, read_solution_cost(f.with_suffix(".sol"))
            count += 1
            if limit and count >= limit:
                return

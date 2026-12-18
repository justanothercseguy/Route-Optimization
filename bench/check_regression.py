"""Fail CI if solution quality regresses: every solution feasible and the mean gap
of an algorithm below a threshold.

    python bench/check_regression.py results.csv --algo savings+ls+sa --max-mean-gap 1.0
"""
import argparse
import sys

import pandas as pd

p = argparse.ArgumentParser()
p.add_argument("csv")
p.add_argument("--algo", required=True)
p.add_argument("--max-mean-gap", type=float, required=True)
a = p.parse_args()
df = pd.read_csv(a.csv)
sub = df[df["algorithm"] == a.algo]
if sub.empty:
    sys.exit(f"no rows for {a.algo}")
if not sub["feasible"].all():
    sys.exit(f"{a.algo}: infeasible solutions found")
gap = sub["gap_pct"].mean()
print(f"{a.algo}: mean gap {gap:.3f}% over {len(sub)} runs (limit {a.max_mean_gap}%)")
sys.exit(0 if gap <= a.max_mean_gap else 1)

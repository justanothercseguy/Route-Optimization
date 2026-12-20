"""Build docs/RESULTS.md (tables) and docs/img/*.png (charts) from results/*.csv.

Uses the newest CSV of each suite. Numbers are never typed by hand: re-run the
benchmarks, then re-run this script.

    python -m bench.report
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from bench.vrp_io import REPO_ROOT

RESULTS = REPO_ROOT / "results"
DOCS = REPO_ROOT / "docs"
IMG = DOCS / "img"


def latest(prefix: str) -> Path | None:
    files = sorted(RESULTS.glob(f"{prefix}_*.csv"))
    return files[-1] if files else None


def md(df: pd.DataFrame) -> str:
    return df.to_markdown(index=False, floatfmt=".2f") if len(df) else "_no data_"


def standard_section(path: Path) -> list[str]:
    df = pd.read_csv(path)
    out = [f"## Benchmarks vs best-known solutions\n\nSource: `{path.name}`\n"]
    feas = df.groupby("algorithm")["feasible"].mean().mul(100).rename("feasible_%")
    g = df[df["feasible"]].groupby(["family", "algorithm"]).agg(
        instances=("instance", "nunique"), mean_gap_pct=("gap_pct", "mean"),
        median_gap_pct=("gap_pct", "median"), mean_vehicles=("vehicles", "mean"),
        mean_runtime_ms=("runtime_ms", "mean")).reset_index()
    g = g.merge(feas, left_on="algorithm", right_index=True)
    out.append(md(g.sort_values(["family", "mean_gap_pct"])))
    if (df["algorithm"] == "ortools-gls").any():
        best_ours = df[df["algorithm"].str.contains(r"\+sa", regex=True) & df["feasible"]]
        best_ours = best_ours.groupby("instance")[["distance", "runtime_ms"]].min()
        ort = df[(df["algorithm"] == "ortools-gls") & df["feasible"]].set_index("instance")[
            ["distance", "runtime_ms"]]
        j = best_ours.join(ort, lsuffix="_ours", rsuffix="_ortools", how="inner")
        if len(j):
            j["ours_vs_ortools_pct"] = 100 * (j["distance_ours"] - j["distance_ortools"]) / j["distance_ortools"]
            out.append("\n### Our solver vs Google OR-Tools (same time limit)\n")
            out.append(f"Instances compared: {len(j)}. Mean distance difference "
                       f"(negative = ours shorter): **{j['ours_vs_ortools_pct'].mean():.2f}%**; "
                       f"ours shorter on {(j['ours_vs_ortools_pct'] < 0).sum()} of {len(j)}.\n")
            out.append(md(j.reset_index()))
    # chart: mean gap per algorithm
    if g["mean_gap_pct"].notna().any():
        import matplotlib.pyplot as plt
        IMG.mkdir(parents=True, exist_ok=True)
        fig, ax = plt.subplots(figsize=(8, 4))
        gg = g.dropna(subset=["mean_gap_pct"]).groupby("algorithm")["mean_gap_pct"].mean().sort_values()
        ax.barh(gg.index, gg.values, color="#4c72b0")
        ax.set_xlabel("mean gap to best-known (%)")
        ax.set_title("Solution quality by algorithm")
        fig.tight_layout()
        fig.savefig(IMG / "gap_by_algorithm.png", dpi=120)
        plt.close(fig)
        out.append("\n![gap by algorithm](img/gap_by_algorithm.png)\n")
    return out


def scaling_section(path: Path) -> list[str]:
    df = pd.read_csv(path)
    df["n"] = df["n"].astype(str)
    out = [f"\n## Runtime scaling (random instances)\n\nSource: `{path.name}`\n"]
    t = df.pivot_table(index="n", columns="algorithm", values="runtime_ms").reset_index()
    out.append("Runtime (ms):\n\n" + md(t))
    d = df.pivot_table(index="n", columns="algorithm", values="distance").reset_index()
    out.append("\nDistance:\n\n" + md(d))
    return out


def exact_section(path: Path) -> list[str]:
    df = pd.read_csv(path)
    out = [f"\n## Gap to the exact optimum (Held–Karp, single-vehicle TSP, ≤ 15 stops)\n\n"
           f"Source: `{path.name}`\n"]
    g = df.groupby("algorithm").agg(runs=("instance", "count"), mean_gap_pct=("gap_pct", "mean"),
                                    max_gap_pct=("gap_pct", "max"),
                                    optimal_found_pct=("gap_pct", lambda s: 100 * (s.abs() < 1e-6).mean()))
    out.append(md(g.reset_index()))
    hk = df[df["algorithm"] == "held-karp"].groupby("n")["runtime_ms"].mean().reset_index()
    hk["n"] = hk["n"].astype(str)
    out.append("\nHeld–Karp runtime (ms) by number of stops — note the 2ⁿ growth:\n\n" + md(hk))
    return out


def quality_section() -> list[str]:
    files = sorted(RESULTS.glob("quality_vs_time_*.json"))
    if not files:
        return []
    data = json.loads(files[-1].read_text())
    import matplotlib.pyplot as plt
    IMG.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 4))
    for run in data:
        h = run["history"]
        if not h:
            continue
        ref = run["bks"] or h[-1][1]
        ax.step([p[0] / 1000 for p in h], [100 * (p[1] - ref) / ref for p in h], where="post",
                label=run["instance"])
    ax.set_xlabel("time (s)")
    ax.set_ylabel("gap to best-known (%)")
    ax.set_title("Simulated annealing: quality vs time")
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(IMG / "quality_vs_time.png", dpi=120)
    plt.close(fig)
    return [f"\n## Quality vs time\n\nSource: `{files[-1].name}`\n\n![quality vs time](img/quality_vs_time.png)\n"]


def amazon_section() -> list[str]:
    """Amazon Last Mile, from scratch: our planner vs OR-Tools vs the driver (bench/evaluate_amazon.py)."""
    def newest(split, algo):
        files = sorted(RESULTS.glob(f"amazon_system_{split}_{algo}_*.csv"))
        return files[-1] if files else None

    after, before = newest("holdout", "savings-ls-rr"), newest("holdout", "savings-ls-sa")
    if not after:
        return []
    out = ["\n## Amazon Last Mile: our planner vs Google OR-Tools vs the real driver\n",
           "Each planner gets only what the app gets for any business: the stops, the station, "
           "Amazon's travel-time matrix, per-stop service times, delivery time windows and van "
           "capacity. **Neither planner ever sees the driver's order**; both build the route from "
           "scratch with one CPU thread and 2 seconds. All three routes (ours, OR-Tools, the driver's "
           "actual sequence) are then driven the same way and scored on the same matrix.\n",
           "Routes: 240 'High'-quality routes. A fixed hash of the route id puts about 1 in 4 in a "
           "*tuning* set (used while improving the solver) and the rest in a *held-out* set, which "
           "was only run for the final numbers below.\n"]

    def summary(path, label):
        df = pd.read_csv(path)
        row = {"planner run": label, "routes": len(df), "mean stops": round(df["stops"].mean(), 1)}
        for who in ("ours", "ortools"):
            row[f"{who} vs driver, travel %"] = round(df[f"{who}_vs_driver_pct"].mean(), 2)
        row["ours vs OR-Tools, travel %"] = round(df["ours_vs_ortools_pct"].mean(), 2)
        row["ours shorter than OR-Tools on"] = f"{int((df['ours_vs_ortools_pct'] > 0).sum())}/{len(df)}"
        for who in ("driver", "ours", "ortools"):
            row[f"late stops {who}"] = int(df[f"{who}_late_stops"].sum())
        row["windows relaxed (ours/OR-Tools)"] = (f"{int((df['ours_relaxed_min'].fillna(1) != 0).sum())}/"
                                                  f"{int((df['ortools_relaxed_min'].fillna(1) != 0).sum())}")
        return row, df

    rows = []
    for path, label in [(newest("tune", "savings-ls-sa"), "tuning set, before (annealing)"),
                        (newest("tune", "savings-ls-rr"), "tuning set, after (ruin and recreate)"),
                        (before, "HELD-OUT, before (annealing)"), (after, "HELD-OUT, after (ruin and recreate)")]:
        if path:
            rows.append(summary(path, label)[0])
    out.append(md(pd.DataFrame(rows).set_index("planner run").T.reset_index().rename(columns={"index": ""})))
    _, df = summary(after, "")
    out.append(f"\nSources: " + ", ".join(f"`{p.name}`" for p in sorted(RESULTS.glob("amazon_system_*.csv"))) + ".\n")
    out.append(f"Held-out, after: total route time (travel + service + waiting) is "
               f"{100 * (df['driver_total_s'] - df['ours_total_s']).sum() / df['driver_total_s'].sum():.2f}% "
               f"shorter than the drivers' in sum; median travel-time gain vs the driver "
               f"{df['ours_vs_driver_pct'].median():.2f}%, vs OR-Tools {df['ours_vs_ortools_pct'].median():.2f}%.\n")
    out.append("Positive % = ours (or OR-Tools) is shorter than the base. Late stops are counted against "
               "Amazon's original windows. \"Windows relaxed\" = routes where no on-time order was found, "
               "so the planner moved every deadline later by the same step until it found one (a rule "
               "that uses nothing about the driver).\n")
    out.append("**What this does and does not show.** It shows how good the planner is at the "
               "optimisation problem it is given, against a standard industrial solver on equal terms. "
               "It does not show that drivers would save this much time on the road: the matrix is "
               "Amazon's estimate, and drivers also plan for parking, building access, safety, "
               "customer habits and other things that are not in the data. The drivers' order was "
               "produced with that knowledge; ours was not.\n")
    out.append("Older Amazon runs (`results/superseded/`) started our search from the driver's own "
               "order. They measured how much a given order can be rearranged, not what the planner "
               "builds on its own, so they are no longer reported.\n")
    return out


def traffic_section() -> list[str]:
    p = latest("traffic")
    if not p:
        return []
    df = pd.read_csv(p)
    out = [f"\n## Traffic-aware vs static plans (simulated)\n\nSource: `{p.name}`\n",
           "Synthetic grid city with main / secondary / local roads. The \"true\" traffic is the "
           "default time-of-day profile in `roads/traffic_profile.py` (ASSUMED Jaipur-style peaks, not "
           "measured). Both plans are then driven through that traffic. *Static* plans with all-day "
           "average speeds; *traffic-aware* plans with the travel time of each departure slot. "
           f"{df['orders'].iloc[0]} orders with 1-hour windows, {df['seed'].nunique()} seeds per start time.\n"]
    g = df.groupby(["start", "mode"]).agg(
        runs=("seed", "count"), runs_with_late=("late_stops", lambda s: int((s > 0).sum())),
        late_stops_total=("late_stops", "sum"), mean_lateness_min=("lateness_min", "mean"),
        mean_km=("km", "mean"), mean_scooters=("scooters_used", "mean"),
        mean_drive_h=("drive_hours", "mean"), mean_wait_h=("wait_hours", "mean")).reset_index()
    out.append(md(g))
    out.append("\n`drive_h` is time spent moving; `wait_h` is idle time before a window opens. "
               "Traffic-aware plans sometimes use an extra scooter or wait more, because they know "
               "a stop cannot be reached in time through the rush hour.\n")
    return out


def multitrip_section() -> list[str]:
    p = latest("multitrip")
    if not p:
        return []
    df = pd.read_csv(p)
    out = [f"\n## Several trips per scooter (simulated)\n\nSource: `{p.name}`\n",
           f"Random orders, {df['vehicles'].iloc[0]} scooters, {df['seed'].nunique()} seeds. "
           "*single-trip*: every scooter leaves the kitchen once. *multi-trip*: a scooter may come "
           "back, reload and go out again within the same shift. Same solver and time limit.\n"]
    g = df.groupby(["day", "orders", "mode"]).agg(
        delivered_pct=("delivered_pct", "mean"), mean_trips=("trips", "mean"), mean_km=("km", "mean"),
        km_per_delivery=("km_per_delivery", "mean"), mean_runtime_ms=("runtime_ms", "mean")).reset_index()
    out.append(md(g))
    out.append("\nOrders that are not delivered did not fit in the shift; the product lists them and "
               "suggests a fix.\n")
    return out


def main():
    parts = ["# Results\n", "_Generated by `python -m bench.report`. Do not edit by hand._\n"]
    for prefix, fn in [("standard", standard_section), ("scaling", scaling_section),
                       ("exact", exact_section)]:
        p = latest(prefix)
        if p:
            parts += fn(p)
    parts += quality_section()
    parts += amazon_section()
    parts += traffic_section()
    parts += multitrip_section()
    DOCS.mkdir(exist_ok=True)
    (DOCS / "RESULTS.md").write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"wrote {DOCS / 'RESULTS.md'}")


if __name__ == "__main__":
    main()

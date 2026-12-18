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
    files = sorted(RESULTS.glob("amazon_2*.csv"))  # realistic runs (excludes amazon_simple_*)
    out = []
    if files:
        p = files[-1]
        df = pd.read_csv(p)
        on_time = df[df["mode"] == "on-time"]
        out.append(f"\n## Amazon Last Mile: our routes vs what drivers actually drove\n\nSource: `{p.name}`\n")
        out.append(
            "Realistic setting: Amazon's own travel-time matrix, per-stop service times, package "
            "delivery time windows and van capacity. Both orders are scored the same way. "
            "Lateness is measured against the original windows.\n")
        summary = pd.DataFrame([{
            "routes": len(df),
            "mean_stops": df["stops"].mean(),
            "mean_stops_with_window": df["stops_with_window"].mean(),
            "routes_ours_fully_on_time": int((df["ours_late_stops"] == 0).sum()),
            "routes_driver_fully_on_time": int((df["driver_late_stops"] == 0).sum()),
            "late_stops_driver_total": int(df["driver_late_stops"].sum()),
            "late_stops_ours_total": int(df["ours_late_stops"].sum()),
            "capacity_relaxed_routes": int(df["capacity_relaxed"].sum()),
        }])
        out.append(md(summary))
        out.append(f"\nTravel time vs the driver (positive = ours shorter): mean "
                   f"**{df['improvement_pct'].mean():.2f}%**, median {df['improvement_pct'].median():.2f}%, "
                   f"min {df['improvement_pct'].min():.2f}%, max {df['improvement_pct'].max():.2f}%; "
                   f"ours shorter on {(df['improvement_pct'] > 0).sum()} of {len(df)} routes.\n")
        out.append(f"Total route time incl. service and waiting: mean "
                   f"**{df['total_time_improvement_pct'].mean():.2f}%** shorter.\n")
        out.append(md(df.groupby("mode")["improvement_pct"].describe().reset_index()))
    simple = sorted(RESULTS.glob("amazon_simple_*.csv"))
    if simple:
        ds = pd.read_csv(simple[-1])
        out.append(f"\nFor reference, the earlier *simplified* run (shortest tour only: no windows, no "
                   f"service times, no capacity; `{simple[-1].name}`) gave a mean of "
                   f"{ds['improvement_pct'].mean():.2f}% on {len(ds)} routes. The realistic numbers above "
                   f"are the ones to quote.\n")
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

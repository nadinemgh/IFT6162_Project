import argparse
import json
from pathlib import Path

import matplotlib
import plot_annual as annual
import plot_legacy_aggregate as legacy
import plot_quarter_month as quarter_month
import plot_spring as spring
import plot_summary as summary
from plot_style import style

FIGURES = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(
        description="Regenerate the presentation PNGs from archived runs."
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    matplotlib.use("Agg")
    args.output.mkdir(parents=True, exist_ok=True)
    style()

    benchmark, guarded = annual.load_history()
    mean = (
        benchmark.groupby(["year", "arm"])
        .mean(numeric_only=True)
        .drop(columns=["seed"])
        .reset_index()
    )
    indicators = mean.assign(protocol="shared_benchmark")
    for metric, name, units, scale in annual.METRICS:
        annual.plot(
            metric,
            name,
            units,
            scale,
            mean.pivot(index="year", columns="arm", values=metric),
            guarded.pivot(index="year", columns="arm", values=metric),
            args.output,
        )
    traces = quarter_month.load_traces()
    for metric, name, units, scale in quarter_month.METRICS:
        quarter_month.plot(traces, metric, name, units, scale, args.output)

    frozen = FIGURES / "ottawa_frozen_history_v1"
    plan = json.loads((frozen / "plan.json").read_text())
    for year in plan["flood_case_years"]:
        spring.plot(year, plan["variant"], args.output)
    comparison = json.loads((frozen / "comparison.json").read_text())
    summary.aggregate(indicators, comparison["four_controller_benchmark"], args.output)
    summary.completion(comparison, args.output)
    early_release = FIGURES / "flood_case_early_release_v2"
    summary.flood_headroom(
        json.loads((early_release / "summary.json").read_text()),
        json.loads((early_release / "earlier_release_bounds.json").read_text()),
        args.output,
    )
    scopes = json.loads((FIGURES / "plot_inputs/stackelberg_aggregate.json").read_text())
    legacy.plot(scopes, args.output)


if __name__ == "__main__":
    main()

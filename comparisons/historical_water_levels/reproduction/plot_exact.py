"""Plot the three benchmark policies alongside one replay of the operators' exact releases."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import physical_plots as charts
from physical_data import (
    COHORTS,
    FLOODS,
    LEVELS,
    METRICS,
    PARTS,
    RELEASES,
    YEARS,
    published_baseline,
)
from plot_style import style
from prepare_engine import ENGINE, HISTORY, REVISION, RUN

from reservoir_control.evaluation.provenance import digest

EXACT = "real_exact"
CONTROLLERS = ("rule_curve", "external_mpc", "stackelberg_mpc")
POLICIES = {arm: charts.POLICIES[arm] for arm in CONTROLLERS}
POLICIES[EXACT] = ("Real releases (exact flow)", "#26343f", ":")
SHORT = ["Plan 2014", "Forecast MPC", "Stackelberg", "Real releases"]
SCOPE = "The three policies observe the simulator’s ice and minimum dam-head limits."
CANVAS, SAVE, LEGEND = charts.canvas, charts.save, charts.policy_legend


def canvas(title, subtitle, size=(12, 6.2)):
    """Identify the source of the levels and costs in the figures that introduce the replay."""
    if title == "Operating cost":
        subtitle = "Project cost using simulated water levels for each release schedule, 2001–2020."
    elif title == "Performance versus the Plan 2014 baseline":
        subtitle = (
            "Change in mean annual cost or impact. Each policy is compared over the same years."
        )
    elif "spring flood replay" in title:
        subtitle = "March through June. The real-release replay sends the recorded Lake Ontario outflow through the model."
    return CANVAS(title, subtitle, size)


def legend(fig, arms=None, *, real_label=None):
    """Use the exact-flow label consistently wherever the team chart draws a legend."""
    LEGEND(fig, arms=POLICIES if arms is None else arms)


def save(fig, output, name, note):
    """Replace captions and axis labels that previously referred to measured water levels."""
    if name == "benchmark_aggregate":
        hydro = list(METRICS).index("hydropower_value")
        for ax, cohort in zip(fig.axes, COHORTS, strict=True):
            ax.set_title(cohort)
            ax.set_xticks(
                range(3), ["Forecast-based\nMPC", "Stackelberg\nMPC", "Real releases\n(exact flow)"]
            )
            # The color matrix reverses hydropower because higher energy value is favorable.
            gains = -ax.images[0].get_array()[hydro]
            for annotation in ax.texts:
                col, row = annotation.get_position()
                if row == hydro:
                    annotation.set_text(f"{gains[col]:+.2f}%")
        note = "All levels and impacts are simulated. Teal indicates improvement. Colors saturate at ±25%."
    elif name == "cost":
        note = "Lower scores are better. The exact-flow replay uses every recorded Lake Ontario release. The earlier baseline used the 12,000 m³/s cap."
    elif name == "flood_case_headroom":
        fig.axes[0].set_yticks(range(len(SHORT)), SHORT)
        note = "Levels are simulated. Lake Ontario uses its end-of-period level. The Pointe-Claire target depends on the starting Lake Ontario level."
    elif name == "hard_limit_completion":
        note = "Shoreline exceedances incur a cost. The three policies also face physical release limits. The real releases are delivered in full."
    elif name.startswith("spring_flood"):
        note = "Both water levels are simulated. Tan marks the flood targets. All four schedules have the same modeled Ottawa release."
    elif name.startswith("macro_"):
        note = "Real releases are the operators’ recorded Lake Ontario outflows. The model calculates Ottawa releases, water levels and impacts. Shading marks the flood years."
    return SAVE(fig, output, name, note)


def annual_levels(periods, output):
    """Show both modeled shorelines over the full flood years for the four schedules."""
    fig = CANVAS(
        "Water levels under each release schedule",
        "Full-year simulations of both shorelines. Each January starts from the same lake level for all four schedules.",
        (12, 7.8),
    )
    axes = fig.subplots(2, 2, sharex=True, sharey="row")
    fig.subplots_adjust(left=0.10, right=0.97, bottom=0.13, top=0.75, wspace=0.12, hspace=0.35)
    legend(fig)
    for j, year in enumerate(FLOODS):
        for i, (column, label) in enumerate(
            zip(LEVELS, ["Lake Ontario", "Pointe-Claire"], strict=True)
        ):
            ax = axes[i, j]
            ax.axvspan(12.5, 24.5, color="#e7eff3", zorder=0)
            for arm in POLICIES:
                line = periods.xs((year, arm), level=("year", "arm"))[column]
                charts.draw(ax, line.index, line, arm)
            ax.set_title(f"{year}  ·  {label}", loc="left", weight="bold", size=11)
            charts.axes_style(ax, "m IGLD 1985" if j == 0 else "")
            ax.set_xticks(
                [2.5, 10.5, 18.5, 26.5, 34.5, 42.5], ["Jan", "Mar", "May", "Jul", "Sep", "Nov"]
            )
            ax.set_xlim(0.5, 48.5)
    return SAVE(
        fig,
        output,
        "real_release_levels",
        "Shading marks April–June. For the real-release line, the model receives the operators’ exact Lake Ontario outflows.",
    )


def main():
    """Verify the historical comparator and render the local gallery from the saved replays."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RUN / "exact_flow_plots")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    reference = Path(__file__).resolve().parents[1] / "diagnostics/sensitivity_checksums.json"
    receipt = json.loads(reference.read_bytes())
    audit = json.loads((RUN / "verification.json").read_bytes())
    hashes = {name: digest(RUN / name) for name in ("annual.csv", "quarter_months.csv")}
    if any(receipt["files_sha256"][name] != value for name, value in hashes.items()):
        raise ValueError("A saved replay table differs from the validated experiment")
    hashes["recorded_quarter_months"] = digest(HISTORY)
    if hashes["recorded_quarter_months"] != audit["inputs_sha256"]["recorded_quarter_months"]:
        raise ValueError("The recorded release source has changed")
    annual = (
        pd.read_csv(RUN / "annual.csv")
        .loc[lambda table: table.arm.isin(POLICIES)]
        .set_index(["year", "arm"])
        .sort_index()
    )
    periods = (
        pd.read_csv(RUN / "quarter_months.csv")
        .loc[lambda table: table.arm.isin(POLICIES)]
        .set_index(["year", "arm", "period"])
        .sort_index()
    )
    keys = pd.MultiIndex.from_product([YEARS, sorted(POLICIES)], names=["year", "arm"])
    pd.testing.assert_index_equal(annual.index, keys)
    pd.testing.assert_index_equal(
        periods.index,
        pd.MultiIndex.from_product(
            [YEARS, sorted(POLICIES), range(1, 49)], names=periods.index.names
        ),
    )
    if not np.isfinite(annual[list(METRICS)]).all().all():
        raise ValueError("Missing annual score or impact")
    np.testing.assert_allclose(periods.cost.groupby(["year", "arm"]).sum(), annual.cost)
    np.testing.assert_allclose(annual[list(PARTS)].sum(axis=1), annual.cost)
    ottawa = periods[RELEASES[1]].unstack("arm")
    np.testing.assert_allclose(ottawa.sub(ottawa[EXACT], axis="index"), 0, rtol=0, atol=1e-5)
    real = periods.xs(EXACT, level="arm")
    recorded = (
        pd.read_csv(HISTORY)
        .rename(columns={"quarter_month": "period"})
        .set_index(["year", "period"])
        .sort_index()
    )
    pd.testing.assert_index_equal(real.index, recorded.index)
    error = (real[RELEASES[0]] - recorded.lake_ontario_release_m3_s).abs()
    np.testing.assert_allclose(
        real[RELEASES[0]], recorded.lake_ontario_release_m3_s, atol=1e-8, rtol=0
    )

    run_tables = []
    for cohort in ("events", "reserved"):
        base = RUN / "evaluation" / cohort
        plan = json.loads((base / "plan.json").read_bytes())
        if (
            plan["hard_flood_checks"]
            or plan["design"]["lake_ontario_limit_mode"] != "onlyPhysicalLimits"
            or plan["design"]["annual_downstream_capacity_m3_s"] is not None
        ):
            raise ValueError(f"Unexpected limit settings for {cohort}")
        run_tables.append(pd.read_csv(base / "runs.csv").query("arm in @CONTROLLERS"))
        for filename in ("plan.json", "runs.csv"):
            key = f"{cohort}/{filename}"
            hashes[key] = digest(base / filename)
            if hashes[key] != audit["inputs_sha256"][key]:
                raise ValueError(f"Unverified benchmark input: {key}")
    run_tables.append(
        real.groupby(level="year")
        .size()
        .rename("executed_periods")
        .reset_index()
        .assign(arm=EXACT, status="completed")
    )
    runs = pd.concat(run_tables)
    if (
        len(runs) != len(keys)
        or not runs.status.eq("completed").all()
        or not runs.executed_periods.eq(48).all()
    ):
        raise ValueError("Incomplete policy-year comparison")
    previous_baseline = published_baseline(hashes)
    board = ENGINE / "final_plots/plot_inputs/board_weekly_outflows.csv"
    hashes["board_weekly"] = digest(board)
    if hashes["board_weekly"] != audit["inputs_sha256"]["board_weekly"]:
        raise ValueError("Unverified Board release record")
    style()
    with patch.multiple(
        charts,
        POLICIES=POLICIES,
        SIMULATED=tuple(POLICIES),
        HISTORY=EXACT,
        SHORT=SHORT,
        canvas=canvas,
        save=save,
        policy_legend=legend,
        SCOPE=SCOPE,
    ):
        figures = [
            charts.annual_plot(annual, metric, output, previous_baseline) for metric in METRICS
        ]
        figures.extend(charts.macro_plot(periods, metric, output) for metric in METRICS)
        figures.extend(
            charts.spring_plot(periods, year, output, 75.5, carillon=True) for year in FLOODS
        )
        figures.extend(charts.flood_diagnostics(runs, annual, output))
        figures.append(annual_levels(periods, output))
        # These two chart templates already include an explicit real-release column or line.
        with patch.object(charts, "SIMULATED", CONTROLLERS):
            figures.extend(charts.aggregate(annual, output))
            figures.append(charts.release_comparison(periods, HISTORY, board, output))
    original = json.loads((ENGINE / "final_plots/physical_limits_manifest.json").read_bytes())
    expected = set(original["figures_sha256"]) | {"real_release_levels.png"}
    if {p.name for p in figures} != expected or len(figures) != len(expected):
        raise ValueError("Incomplete figure set")
    manifest = {
        "team_revision": REVISION,
        "simulator_revision": audit["upstream"],
        "arms": list(POLICIES),
        "real_quarter_months": len(real),
        "max_absolute_release_error_m3_s": float(error.max()),
        "inputs_sha256": hashes,
        "renderer_sha256": digest(Path(__file__)),
        "figures_sha256": {p.name: digest(p) for p in sorted(figures)},
    }
    (output / "figure_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()

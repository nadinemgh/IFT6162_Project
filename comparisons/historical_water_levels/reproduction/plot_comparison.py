"""Render the full local gallery plus two diagnostics for the recorded-release experiment."""

import argparse
import json
import logging
from pathlib import Path
from shutil import copyfile
from unittest.mock import patch

import numpy as np
import pandas as pd
import physical_plots as charts
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from matplotlib.lines import Line2D
from matplotlib.ticker import StrMethodFormatter
from physical_data import COHORTS, FLOODS, METRICS, YEARS, published_baseline
from physical_data import HISTORY as GAUGES
from plot_style import INK, MUTED, style
from prepare_engine import ENGINE, HISTORY, RUN
from replay_real import BOUNDED, EXACT

from reservoir_control.evaluation.provenance import digest

POLICIES = {
    "rule_curve": ("Plan 2014 baseline", "#3a5c85", "-"),
    "external_mpc": ("Forecast MPC", "#b85828", "-"),
    "stackelberg_mpc": ("Stackelberg MPC", "#047f76", "--"),
    BOUNDED: ("Real · model limits", "#844391", "-"),
    EXACT: ("Real · exact flow", "#ae7242", (0, (5, 2, 1, 2))),
    GAUGES: ("Real · gauges", "#202d36", ":"),
}
MODELED = tuple(key for key in POLICIES if key != GAUGES)
SHORT = [
    "Plan 2014",
    "Forecast MPC",
    "Stackelberg",
    "Real · limits",
    "Real · exact",
    "Real · gauges",
]
ORIGINAL_SAVE = charts.save
ORIGINAL_CANVAS = charts.canvas


def legend(fig, arms=None, *, real_label=None):
    """Keep all policy and observational labels distinct in the figure legend."""
    names = list(POLICIES if arms is None else arms)
    handles = [
        Line2D([], [], color=POLICIES[key][1], ls=POLICIES[key][2], lw=2.4, label=POLICIES[key][0])
        for key in names
    ]
    fig.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.06, 0.855),
        ncols=len(handles),
        columnspacing=1.03,
        handlelength=2.1,
        handletextpad=0.45,
        frameon=False,
        fontsize=8.65,
    )


def canvas(title, subtitle, size=(12, 6.2)):
    """Label the source of real-release outcomes in the adapted benchmark figures."""
    if title == "Operating cost":
        subtitle = "Annual scores for the three policies, two replays of real releases and the real gauge record."
    elif "spring flood replay" in title:
        subtitle = "March through June. The two real-release replays share the simulated river with the policies."
    return ORIGINAL_CANVAS(title, subtitle, size)


def annotated_save(fig, output, name, note):
    """Place accurate comparison notes on the extended benchmark charts."""
    if name == "cost":
        note = "Lower scores are better. Real · gauges uses measured levels. Real · exact flow and Real · model limits both use simulated levels."
    elif name.startswith("macro_"):
        note = "Both real-release replays yield modeled impacts and Ottawa releases. The gauge record supplies real Lake Ontario flow and operating score only."
    elif name.startswith("spring_flood"):
        note = "Tan marks the Lake Ontario threshold and the range of Pointe-Claire targets. All Ottawa release traces are modeled and coincide."
    elif name == "hard_limit_completion":
        note = "Flood stages are scored as penalties. Ice and minimum head apply to the policies and the model-limits replay. The exact-flow replay fixes every release."
    elif name in METRICS and name != "cost":
        note = "All impacts are simulator estimates. The physical-limits and exact-flow replays both use the operators’ recorded Lake Ontario schedule."
    return ORIGINAL_SAVE(fig, output, name, note)


def aggregate(annual, output):
    """Show mean cost and modeled impacts relative to the matched Plan 2014 baseline."""
    fig = ORIGINAL_CANVAS(
        "Performance versus the Plan 2014 baseline",
        "Change in the mean annual score or impact. Each comparison uses the same calendar years.",
        (16.5, 6),
    )
    axes = fig.subplots(1, 3, sharey=True)
    fig.subplots_adjust(left=0.159, right=0.985, top=0.73, bottom=0.23, wspace=0.09)
    names = ["external_mpc", "stackelberg_mpc", BOUNDED, EXACT, GAUGES]
    labels = [
        "Forecast\nMPC",
        "Stackelberg\nMPC",
        "Real\nmodel limits",
        "Real\nexact flow",
        "Real\ngauges",
    ]
    cmap = LinearSegmentedColormap.from_list("replay_change", ["#72ada8", "#f6f7f4", "#dfa47e"])
    cmap.set_bad("#e7ebed")
    for ax, (scope, years) in zip(axes, COHORTS.items(), strict=True):
        changes, count = charts.percentage(annual, years, list(POLICIES))
        if count != len(years):
            raise ValueError(f"Missing matched year in {scope}")
        matrix = changes.loc[names].T
        direction = matrix.copy()
        direction.loc["hydropower_value"] *= -1
        ax.imshow(direction, cmap=cmap, norm=TwoSlopeNorm(0, vmin=-25, vmax=25), aspect="auto")
        for (row, col), value in np.ndenumerate(matrix.to_numpy()):
            precision = 2 if matrix.index[row] == "hydropower_value" else 1
            ax.text(
                col,
                row,
                "—" if pd.isna(value) else f"{value:+.{precision}f}%",
                ha="center",
                va="center",
                fontsize=9.3,
                color=INK,
            )
        ax.set_xticks(range(len(names)), labels, fontsize=8.6)
        ax.set_yticks(range(len(METRICS)), [metric[0] for metric in METRICS.values()])
        ax.tick_params(length=0, pad=5)
        ax.set_title(scope, weight="bold", fontsize=12, pad=8)
    fig.text(
        0.07,
        0.093,
        "Model limits can reduce the recorded release. Exact flow delivers it in full. The gauges column scores the measured water levels.",
        color=MUTED,
        size=10,
    )
    return ORIGINAL_SAVE(
        fig,
        output,
        "benchmark_aggregate",
        "Teal indicates a better outcome. Colors saturate at ±25%. Dashes mark impacts without a measured counterpart.",
    )


def real_levels(periods, output):
    """Put both shoreline trajectories for the two real-release replays beside the gauges."""
    fig = ORIGINAL_CANVAS(
        "Where do simulated and real water levels differ?",
        "Gauge records and simulated water levels for the operators’ real Lake Ontario releases.",
        (12, 7.8),
    )
    axes = fig.subplots(2, 2, sharex=True, sharey="row")
    fig.subplots_adjust(left=0.105, right=0.97, bottom=0.13, top=0.72, wspace=0.09, hspace=0.35)
    legend(fig, [BOUNDED, EXACT, GAUGES])
    for j, year in enumerate(FLOODS):
        for i, (column, label) in enumerate(
            [("ontario_end_m", "Lake Ontario"), ("pointe_claire_m", "Pointe-Claire")]
        ):
            ax = axes[i, j]
            ax.axvspan(12.5, 24.5, color="#e7eff3", zorder=0)
            for key in [BOUNDED, EXACT, GAUGES]:
                line = periods.xs((year, key), level=("year", "arm"))[column]
                charts.draw(ax, line.index, line, key)
            ax.set_title(f"{year}  ·  {label}", loc="left", weight="bold", fontsize=11)
            charts.axes_style(ax, "m IGLD 1985" if j == 0 else "")
            ax.set_xticks(
                [2.5, 10.5, 18.5, 26.5, 34.5, 42.5], ["Jan", "Mar", "May", "Jul", "Sep", "Nov"]
            )
            ax.set_xlim(0.5, 48.5)
    return ORIGINAL_SAVE(
        fig,
        output,
        "real_release_levels",
        "Shading marks April–June. Both model paths start from the benchmark’s January lake level and use the modeled Ottawa inflows.",
    )


def adjustments(real, output):
    """Locate every reduction by year and show requested versus delivered flows in the flood years."""
    panel = real[real.arm == BOUNDED].copy()
    clipped = panel.loc[panel.cut_m3_s > 1e-5]
    fig = ORIGINAL_CANVAS(
        "When did the simulator reduce the real release?",
        "Recorded quarter-month Lake Ontario outflow versus delivery under model limits.",
        (12, 7.5),
    )
    grid = fig.add_gridspec(
        2, 2, left=0.095, right=0.965, bottom=0.13, top=0.79, hspace=0.55, wspace=0.18
    )
    ax = fig.add_subplot(grid[0, :])
    counts = pd.crosstab(clipped.year, clipped.cut_regime).reindex(
        index=YEARS, columns=["I", "MH"], fill_value=0
    )
    ax.bar(YEARS, counts.I, color="#517b9a", label="Ice limit")
    ax.bar(YEARS, counts.MH, bottom=counts.I, color="#ae7242", label="Minimum dam head")
    charts.axes_style(ax, "Periods reduced")
    ax.set_title(
        f"{len(clipped)} reductions in {len(panel):,} quarter-months",
        loc="left",
        fontsize=12,
        weight="bold",
    )
    ax.legend(loc="upper left", frameon=False, ncols=2, fontsize=9)
    charts.year_axis(ax)
    for j, year in enumerate(FLOODS):
        ax = fig.add_subplot(grid[1, j])
        frame = panel.loc[panel.year == year].sort_values("period")
        ax.plot(
            frame.period,
            frame.recorded_release_m3_s,
            c=POLICIES[GAUGES][1],
            lw=2.4,
            label="Recorded request",
        )
        ax.plot(
            frame.period,
            frame.ontario_applied_m3_s,
            c=POLICIES[BOUNDED][1],
            lw=1.6,
            ls="--",
            label="Delivered in model",
        )
        adjusted = frame.loc[frame.cut_m3_s > 1e-5]
        ax.vlines(
            adjusted.period,
            adjusted.ontario_applied_m3_s,
            adjusted.recorded_release_m3_s,
            color="#b08a42",
            lw=2.4,
        )
        ax.scatter(
            adjusted.period, adjusted.ontario_applied_m3_s, c=POLICIES[BOUNDED][1], s=16, zorder=4
        )
        ax.set_title(f"{year}  ·  {len(adjusted)} reduced", loc="left", fontsize=11, weight="bold")
        charts.axes_style(ax, "Release (m³/s)" if j == 0 else "")
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        ax.set_xticks(
            [2.5, 10.5, 18.5, 26.5, 34.5, 42.5], ["Jan", "Mar", "May", "Jul", "Sep", "Nov"]
        )
        if j == 0:
            ax.legend(frameon=False, fontsize=8, loc="upper left")
    return ORIGINAL_SAVE(
        fig,
        output,
        "real_release_adjustments",
        "Each gold segment marks the size of a reduction. The exact-flow replay delivers the full recorded request on those dates.",
    )


def main():
    """Render each production filename and the two real-release diagnostics in a local folder."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RUN / "final_plots")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(exist_ok=True, parents=True)
    annual = pd.read_csv(RUN / "annual.csv").set_index(["year", "arm"]).sort_index()
    periods = (
        pd.read_csv(RUN / "quarter_months.csv").set_index(["year", "arm", "period"]).sort_index()
    )
    real = pd.read_csv(RUN / "real/trajectories.csv")
    original = published_baseline({})
    reference_runs = pd.concat(
        [pd.read_csv(RUN / "evaluation" / name / "runs.csv") for name in ("events", "reserved")]
    )
    real_runs = (
        real.groupby(["arm", "year"])
        .size()
        .rename("executed_periods")
        .reset_index()
        .assign(status="completed")
    )
    runs = pd.concat([reference_runs, real_runs], ignore_index=True)
    style()
    # The original scorecard is intentionally a two-policy figure. Regenerate it from fresh scores.
    scratch = output.parent / (output.name + "_scorecard_source")
    scratch.mkdir(exist_ok=True)
    _, scorecard = charts.aggregate(annual, scratch)
    copyfile(scorecard, output / scorecard.name)
    figures = [output / scorecard.name]
    with patch.multiple(
        charts,
        POLICIES=POLICIES,
        SIMULATED=MODELED,
        SHORT=SHORT,
        canvas=canvas,
        save=annotated_save,
        policy_legend=legend,
        SCOPE="Model-limits replays enforce ice and minimum dam head.",
    ):
        figures.extend(charts.annual_plot(annual, metric, output, original) for metric in METRICS)
        figures.extend(charts.macro_plot(periods, metric, output) for metric in METRICS)
        figures.extend(
            charts.spring_plot(periods, year, output, 75.5, carillon=True) for year in FLOODS
        )
        figures.extend(charts.flood_diagnostics(runs, annual, output))
        figures.extend(
            [aggregate(annual, output), real_levels(periods, output), adjustments(real, output)]
        )
        # Recorded releases are already shown on every panel; a second identical exact-flow row adds no information.
        with patch.object(charts, "SIMULATED", tuple(key for key in MODELED if key != EXACT)):
            figures.append(
                charts.release_comparison(
                    periods,
                    HISTORY,
                    ENGINE / "final_plots/plot_inputs/board_weekly_outflows.csv",
                    output,
                )
            )
    original_names = set(
        json.loads((ENGINE / "final_plots/physical_limits_manifest.json").read_bytes())[
            "figures_sha256"
        ]
    )
    expected = original_names | {"real_release_levels.png", "real_release_adjustments.png"}
    if {f.name for f in figures} != expected or len(figures) != len(expected):
        raise ValueError(
            "Figure inventory differs from the complete benchmark plus two diagnostics"
        )
    (output / "figure_manifest.json").write_text(
        json.dumps({path.name: digest(path) for path in sorted(figures)}, indent=2) + "\n",
        encoding="utf-8",
    )
    logging.info("%d figures in %s", len(figures), output)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()

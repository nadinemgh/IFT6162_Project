"""Compare the benchmark policies with historical release requests under the same physical rules."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd
import physical_plots as charts
from matplotlib.ticker import MaxNLocator
from physical_data import (
    COHORTS,
    FLOODS,
    LEVELS,
    MARGINS,
    METRICS,
    PARTS,
    RELEASES,
    YEARS,
    published_baseline,
    read_replays,
    score,
)
from plot_style import INK, MUTED, style
from prepare_engine import ENGINE, HISTORY, REVISION, RUN
from replay_real import BOUNDED, TOLERANCE

from reservoir_control.evaluation.provenance import digest
from reservoir_control.systems.loslr.coupled import load_protocol
from reservoir_control.systems.loslr.native import UPSTREAM_COMMIT

CONTROLLERS = ("rule_curve", "external_mpc", "stackelberg_mpc")
POLICIES = {key: charts.POLICIES[key] for key in CONTROLLERS}
POLICIES[BOUNDED] = ("Real releases (model limits)", "#26343f", ":")
SHORT = ["Plan 2014", "Forecast MPC", "Stackelberg", "Real replay"]
SCOPE = "All four schedules use the same physical release limits."
NATIVE_CANVAS, NATIVE_SAVE, NATIVE_LEGEND = charts.canvas, charts.save, charts.policy_legend


def read_gauges():
    """Read the dated releases and measured levels used by both comparisons."""
    columns = [
        "year",
        "quarter_month",
        "start",
        "days",
        "pointe_claire_days",
        "lake_ontario_release_m3_s",
        "lake_ontario_end_m",
        "pointe_claire_m",
    ]
    return (
        pd.read_csv(HISTORY, usecols=columns)
        .rename(columns={"quarter_month": "period"})
        .set_index(["year", "period"])
        .sort_index()
    )


def matched_data():
    """Check the recorded requests, simulated deliveries, shared inputs and each realized score."""
    costs = load_protocol()
    runs, policies, hashes = read_replays(RUN / "evaluation", costs)
    receipt = json.loads((RUN / "verification.json").read_bytes())
    if any(value != receipt["inputs_sha256"][key] for key, value in hashes.items()):
        raise ValueError("A benchmark input differs from the validated run")
    fresh = RUN / "shared_limits_check/trajectories.csv"
    hashes["real_replay"] = digest(fresh)
    hashes["recorded_quarter_months"] = digest(HISTORY)
    hashes["gauge_source_checks"] = digest(HISTORY.parent / "source_checks.json")
    if hashes["recorded_quarter_months"] != receipt["inputs_sha256"]["recorded_quarter_months"]:
        raise ValueError("Historical discharge source has changed")
    if hashes["gauge_source_checks"] != receipt["inputs_sha256"]["gauge_source_checks"]:
        raise ValueError("Historical gauge provenance has changed")
    runs = runs[runs.arm.isin(CONTROLLERS)].copy()
    policies = policies[policies.arm.isin(CONTROLLERS)].copy()
    real_trajectories = pd.read_csv(fresh)
    replay = real_trajectories.loc[real_trajectories.arm == BOUNDED].copy()
    replay = score(replay, costs)
    calendar = ["year", "period"]
    replay = replay.set_index(calendar).sort_index()
    measured = read_gauges()
    expected_dates = pd.MultiIndex.from_product([YEARS, range(1, 49)], names=calendar)
    pd.testing.assert_index_equal(replay.index, expected_dates)
    pd.testing.assert_index_equal(measured.index, expected_dates)
    np.testing.assert_allclose(
        replay.recorded_release_m3_s, measured.lake_ontario_release_m3_s, atol=TOLERANCE, rtol=0
    )
    for column in ("ontario_allowed_m3_s", "ontario_committed_m3_s"):
        np.testing.assert_allclose(replay[column], replay[RELEASES[0]], atol=TOLERANCE, rtol=0)
    if (
        not replay.status.eq("executed").all()
        or not np.isposinf(replay[["capacity_m3_s", "follower_capacity_m3_s"]]).all().all()
    ):
        raise ValueError("Historical replay stopped or enforced a combined-flow cap")
    cut = measured.lake_ontario_release_m3_s - replay[RELEASES[0]]
    np.testing.assert_allclose(cut, replay.cut_m3_s, rtol=0, atol=TOLERANCE)
    adjusted = replay.loc[cut > TOLERANCE]
    if (cut < -TOLERANCE).any() or not adjusted.cut_regime.isin(["I", "MH", "I+MH", "MH+I"]).all():
        raise ValueError("Unexplained difference between recorded and delivered release")
    forcing = [
        "ontario_realized_supply_m3_s",
        "ottawa_net_inflow_m3_s",
        "background_m3_s",
        "ottawa_executed_release_m3_s",
        "ottawa_lake_arrival_m3_s",
    ]
    starts = [
        "ontario_start_m",
        "ontario_previous_release_m3_s",
        "ottawa_start_storage_m3",
        "ottawa_start_transit_m3",
    ]
    for arm in CONTROLLERS:
        policy = policies[policies.arm == arm].set_index(calendar).sort_index()
        pd.testing.assert_index_equal(policy.index, expected_dates)
        np.testing.assert_allclose(replay[forcing], policy[forcing], rtol=0, atol=TOLERANCE)
        np.testing.assert_allclose(
            replay.xs(1, level="period")[starts],
            policy.xs(1, level="period")[starts],
            rtol=0,
            atol=1e-7,
        )
    steps = (
        pd.concat([policies, replay.reset_index()], ignore_index=True)
        .set_index(["year", "arm", "period"])
        .sort_index()
    )
    scored = [*METRICS, *PARTS]
    if not np.isfinite(steps[[*scored, *LEVELS, *RELEASES]]).all().all():
        raise ValueError("Incomplete simulated series")
    np.testing.assert_allclose(steps[list(PARTS)].sum(axis=1), steps.cost, rtol=1e-9, atol=1e-10)
    groups = steps.groupby(level=["year", "arm"])
    annual = groups[scored].sum().join(groups[MARGINS].min())
    counts = replay.groupby(level="year").size().rename("executed_periods").reset_index()
    runs = pd.concat([runs, counts.assign(arm=BOUNDED, status="completed")], ignore_index=True)
    if (
        len(runs) != len(YEARS) * len(POLICIES)
        or not runs.status.eq("completed").all()
        or not runs.executed_periods.eq(48).all()
    ):
        raise ValueError("The four schedules must each complete every year")
    previous = (
        pd.read_csv(RUN / "annual.csv").set_index(["year", "arm"]).loc[annual.index, annual.columns]
    )
    np.testing.assert_allclose(annual, previous, rtol=1e-10, atol=1e-7)
    return steps, annual, runs, adjusted, hashes, measured


def flood_year_gauge_levels(measured):
    """Pair both full gauge years with the original simulator's historical-inflow replay."""
    directory = RUN / "native_gauge_replay"
    receipt = json.loads((directory / "manifest.json").read_bytes())
    table = directory / "quarter_months.csv"
    if (
        receipt["simulator_commit"] != UPSTREAM_COMMIT
        or receipt["quarter_months_sha256"] != digest(table)
        or receipt["inputs_sha256"][HISTORY.name] != digest(HISTORY)
        or receipt["script_sha256"] != digest(Path(__file__).with_name("replay_native_gauges.py"))
    ):
        raise ValueError("The native gauge replay or its recorded input has changed")
    dates = pd.MultiIndex.from_product([FLOODS, range(1, 49)], names=["year", "period"])
    native = pd.read_csv(table).set_index(["year", "period"]).sort_index()
    pd.testing.assert_index_equal(native.index, dates)
    levels = (
        measured.loc[dates]
        .rename(
            columns={
                "lake_ontario_end_m": "real_lake_ontario_m",
                "pointe_claire_m": "real_pointe_claire_m",
                "lake_ontario_release_m3_s": "recorded_release_m3_s",
            }
        )
        .copy()
    )
    if not levels.pointe_claire_days.eq(levels.days).all():
        raise ValueError("A flood-year quarter-month is missing Pointe-Claire gauge days")
    pd.testing.assert_series_equal(native.start, levels.start)
    np.testing.assert_allclose(
        native.recorded_release_m3_s, levels.recorded_release_m3_s, rtol=0, atol=1e-9
    )
    levels = levels.join(
        native.drop(columns=["start", "recorded_release_m3_s"]), validate="one_to_one"
    )
    for site in ("lake_ontario", "pointe_claire"):
        levels[f"{site}_difference_cm"] = 100 * (
            levels[f"simulated_{site}_m"] - levels[f"real_{site}_m"]
        )
    if not np.isfinite(levels.select_dtypes("number")).all().all():
        raise ValueError("A flood-year gauge or simulated level is missing")
    return levels, receipt


def canvas(title, subtitle, size=(12, 6.2)):
    """Identify which physical rules and water levels underlie each comparison."""
    if title == "Operating cost":
        subtitle = "Annual scores from simulated water levels and delivered flows. All four schedules use the same rules."
    elif title == "Performance versus the Plan 2014 baseline":
        subtitle = "Percentage change in mean annual cost or impact. Every column uses the same simulator and physical limits."
    elif "spring flood replay" in title:
        subtitle = "March through June. The simulator applies the same physical limits to real release requests and policy decisions."
    return NATIVE_CANVAS(title, subtitle, size)


def legend(fig, arms=None, *, real_label=None):
    """Name the physically limited replay consistently across the original figure templates."""
    NATIVE_LEGEND(fig, POLICIES if arms is None else arms)


def save(fig, output, name, note):
    """Label modeled outcomes, the separate weekly observations and the common rules."""
    if name == "benchmark_aggregate":
        hydro_row = list(METRICS).index("hydropower_value")
        for ax, cohort in zip(fig.axes, COHORTS, strict=True):
            ax.set_title(cohort, weight="bold")
            ax.set_xticks(
                range(3),
                ["Forecast-based\nMPC", "Stackelberg\nMPC", "Real releases\n(model limits)"],
            )
            # The template reverses the hydropower color scale because a higher value is better.
            gains = -ax.images[0].get_array()[hydro_row]
            for annotation in ax.texts:
                column, row = annotation.get_position()
                if row == hydro_row:
                    annotation.set_text(f"{gains[column]:+.2f}%")
        note = "Teal indicates improvement. Colors saturate at ±25%. The simulator calculates all water levels and impacts."
    elif name == "cost":
        # The team's cost template also draws a legacy scenario with a different downstream cap.
        series = fig.axes[0]
        (legacy,) = [
            line for line in series.lines if line.get_label() == "Earlier Plan 2014 baseline"
        ]
        legacy.remove()
        series.get_legend().remove()
        series.relim()
        series.autoscale(enable=True, axis="y")
        note = "Lower scores are better. Each historical quarter-month uses the flow the simulator delivered after checking ice and dam head."
    elif name == "flood_case_headroom":
        fig.axes[0].set_yticks(range(len(SHORT)), SHORT)
        note = "All water levels are simulated. Lake Ontario uses its end level. The Pointe-Claire target follows the starting Lake Ontario level."
    elif name == "hard_limit_completion":
        note = "Every release passes the ice and minimum dam-head checks. High water on either shoreline incurs a cost."
    elif name.startswith("spring_flood"):
        note = "Both shoreline levels are simulated. Tan marks the flood targets. All four schedules have the same modeled Ottawa release."
    elif name.startswith("macro_"):
        note = "The simulator supplies the levels, impacts and delivered releases for all four schedules. Shading marks 2017 and 2019."
    elif name == "lake_ontario_release_comparison":
        for item in fig.texts:
            if item.get_text().startswith("Each panel compares"):
                item.set_text(
                    "The top row shows the Board’s weekly record. The lower rows compare the three policies with real releases replayed under model limits."
                )
            elif item.get_text().startswith("All flows in"):
                item.set_text(
                    "All flows in m³/s. The solid line shows recorded outflow in the weekly row and the model-limited real replay in the quarter-month rows."
                )
        fig.legends[0].get_texts()[0].set_text("Recorded / replayed release")
    return NATIVE_SAVE(fig, output, name, note)


def full_year_levels(steps, output):
    """Plot both simulated shorelines over the full 2017 and 2019 calendars."""
    fig = NATIVE_CANVAS(
        "Water levels under each release schedule",
        "The four schedules start from the same January lake level and face the same physical release limits.",
        (12, 7.8),
    )
    axes = fig.subplots(2, 2, sharex=True, sharey="row")
    fig.subplots_adjust(left=0.10, right=0.97, bottom=0.13, top=0.75, wspace=0.12, hspace=0.35)
    legend(fig)
    for col, year in enumerate(FLOODS):
        for row, (field, site) in enumerate(
            zip(LEVELS, ["Lake Ontario", "Pointe-Claire"], strict=True)
        ):
            ax = axes[row, col]
            ax.axvspan(12.5, 24.5, color="#e7eff3", zorder=0)
            for arm in POLICIES:
                line = steps.xs((year, arm), level=("year", "arm"))[field]
                charts.draw(ax, line.index, line, arm)
            ax.set_title(f"{year}  ·  {site}", loc="left", weight="bold", size=11)
            charts.axes_style(ax, "m IGLD 1985" if col == 0 else "")
            ax.set_xticks(
                [2.5, 10.5, 18.5, 26.5, 34.5, 42.5], ["Jan", "Mar", "May", "Jul", "Sep", "Nov"]
            )
            ax.set_xlim(0.5, 48.5)
    return NATIVE_SAVE(
        fig,
        output,
        "real_release_levels",
        "Shading marks April–June. The real-release replay uses the operators’ recorded Lake Ontario flows as requests.",
    )


def plot_gauge_comparison(paired_levels, output):
    """Compare all 48 quarter-months and show the signed error at each shoreline."""
    fig = NATIVE_CANVAS(
        "Real and simulated water levels in 2017 and 2019",
        "The simulator uses real Lake Ontario releases and its historical inflow from Ottawa and the other tributaries.",
        (13, 9),
    )
    sites = fig.add_gridspec(2, 1, left=0.095, right=0.975, bottom=0.105, top=0.77, hspace=0.43)
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    for row, (site, name) in enumerate(
        (("lake_ontario", "Lake Ontario"), ("pointe_claire", "Pointe-Claire"))
    ):
        grid = sites[row].subgridspec(2, 2, height_ratios=[3.0, 1], hspace=0.10, wspace=0.11)
        level_axes, difference_axes = grid.subplots(sharex=True)
        level_axes[1].sharey(level_axes[0])
        level_axes[1].tick_params(labelleft=False)
        for col, year in enumerate(FLOODS):
            levels = paired_levels.xs(year, level="year")
            ax, difference_ax = level_axes[col], difference_axes[col]
            ax.plot(
                levels.index,
                levels[f"real_{site}_m"],
                color=INK,
                lw=1.8,
                marker="o",
                ms=3.1,
                markevery=4,
                label="Real water level (gauge record)",
            )
            ax.plot(
                levels.index,
                levels[f"simulated_{site}_m"],
                color="#b45529",
                lw=1.85,
                ls=(0, (4, 2.4)),
                label="Third-party simulator (historical inflows)",
            )
            difference = levels[f"{site}_difference_cm"]
            ax.set_title(f"{year}  ·  {name}", loc="left", weight="bold", size=12, pad=7)
            ax.set_title(
                f"Mean absolute difference  {difference.abs().mean():.2f} cm",
                loc="right",
                color=MUTED,
                size=9,
                pad=7,
            )
            charts.axes_style(ax, "Water level (m)" if col == 0 else "")
            ax.yaxis.set_major_locator(MaxNLocator(nbins=4))
            difference_ax.bar(levels.index, difference, width=0.74, color="#b87551", zorder=2)
            difference_ax.axhline(0, color=MUTED, lw=0.9, zorder=3)
            charts.axes_style(difference_ax, "Difference (cm)" if col == 0 else "")
            difference_ax.yaxis.set_major_locator(MaxNLocator(nbins=3, steps=[1, 2, 2.5, 5, 10]))
            difference_ax.set_xlim(0.5, 48.5)
            difference_ax.set_xticks(np.arange(2.5, 49, 4), months)
            difference_ax.tick_params(labelsize=8.5)
    handles, labels = fig.axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper left",
        bbox_to_anchor=(0.061, 0.857),
        ncols=2,
        frameon=False,
        fontsize=10,
    )
    fig.text(
        0.07,
        0.066,
        "Bars show simulated minus real, in centimetres. Each difference panel has its own scale.",
        color=MUTED,
        size=9.4,
    )
    return NATIVE_SAVE(
        fig,
        output,
        "simulated_vs_real_water_levels",
        "Levels in metres (IGLD 1985). Lake Ontario uses end-of-quarter-month levels. Pointe-Claire on Lake St. Louis uses quarter-month means.",
    )


def render_gallery(output):
    """Write and validate the four-schedule figures, gauge comparison, scores and provenance."""
    steps, annual, runs, adjusted, hashes, measured = matched_data()
    paired_levels, native_replay = flood_year_gauge_levels(measured)
    board = ENGINE / "final_plots/plot_inputs/board_weekly_outflows.csv"
    hashes["board_weekly"] = digest(board)
    style()
    with patch.multiple(
        charts,
        POLICIES=POLICIES,
        SIMULATED=tuple(POLICIES),
        HISTORY=BOUNDED,
        SHORT=SHORT,
        SCOPE=SCOPE,
        canvas=canvas,
        policy_legend=legend,
        save=save,
    ):
        earlier = published_baseline({})
        figures = [charts.annual_plot(annual, metric, output, earlier) for metric in METRICS]
        figures.extend(charts.macro_plot(steps, metric, output) for metric in METRICS)
        figures.extend(
            charts.spring_plot(steps, year, output, 75.5, carillon=True) for year in FLOODS
        )
        figures.extend(charts.flood_diagnostics(runs, annual, output))
        figures.append(full_year_levels(steps, output))
        with patch.object(charts, "SIMULATED", CONTROLLERS):
            figures.extend(charts.aggregate(annual, output))
            figures.append(charts.release_comparison(steps, HISTORY, board, output))
    figures.append(plot_gauge_comparison(paired_levels, output))
    official = json.loads((ENGINE / "final_plots/physical_limits_manifest.json").read_bytes())
    expected = set(official["figures_sha256"]) | {
        "real_release_levels.png",
        "simulated_vs_real_water_levels.png",
    }
    if {p.name for p in figures} != expected or len(figures) != len(expected):
        raise ValueError("The benchmark or a water-level comparison figure is missing")
    summary = output / "annual_scores.csv"
    annual.to_csv(summary)
    gauge_table = output / "water_levels_2017_2019.csv"
    paired_levels.to_csv(gauge_table)
    manifest = {
        "team_revision": REVISION,
        "simulator_revision": official["native_commit"],
        "arms": list(POLICIES),
        "lake_ontario_limit_mode": "onlyPhysicalLimits",
        "hard_shoreline_constraints": False,
        "combined_downstream_flow_cap_m3_s": None,
        "simulated_quarter_months_by_arm": steps.groupby(level="arm").size().to_dict(),
        "real_requests_adjusted_by_rule": adjusted.cut_regime.value_counts().to_dict(),
        "real_requests_adjusted_in_flood_years": {
            str(year): int((adjusted.index.get_level_values("year") == year).sum())
            for year in FLOODS
        },
        "inputs_sha256": hashes,
        "renderer_sha256": digest(Path(__file__)),
        "annual_scores_sha256": digest(summary),
        "water_level_comparison": {
            "window": "January–December in 2017 and 2019",
            "sites": ["Lake Ontario", "Pointe-Claire on Lake St. Louis"],
            "datum": "IGLD 1985",
            "series": [
                "real gauge record",
                "third-party simulator with real Lake Ontario releases and its full historical inflows",
            ],
            "difference_cm": "100 × (simulated level − real gauge level), with levels in metres",
            "native_replay_manifest": "../native_gauge_replay/manifest.json",
            "native_replay_manifest_sha256": digest(RUN / "native_gauge_replay/manifest.json"),
            "january_lake_ontario_m": native_replay["january_lake_ontario_m"],
            "mean_absolute_difference_cm": {
                window: selected[["lake_ontario_difference_cm", "pointe_claire_difference_cm"]]
                .abs()
                .groupby(level="year")
                .mean()
                .to_dict("index")
                for window, selected in (
                    ("annual", paired_levels),
                    (
                        "april_june",
                        paired_levels.loc[
                            paired_levels.index.get_level_values("period").isin(range(13, 25))
                        ],
                    ),
                )
            },
            "paired_levels_file": gauge_table.name,
            "quarter_months_per_year": paired_levels.groupby(level="year").size().to_dict(),
            "pointe_claire_gauge_days_per_year": paired_levels.pointe_claire_days.groupby(
                level="year"
            )
            .sum()
            .to_dict(),
            "paired_levels_sha256": digest(gauge_table),
        },
        "figures_sha256": {p.name: digest(p) for p in sorted(figures)},
    }
    (output / "figure_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


def main():
    """Render the gallery and replace changed files after all figures have been validated."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--gauges-only", action="store_true", help="Draw the two-year native replay"
    )
    args = parser.parse_args()
    default = RUN / ("gauge_figure" if args.gauges_only else "shared_limits_plots")
    output = (args.output or default).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as staging:
        gallery = Path(staging)
        if args.gauges_only:
            levels, _ = flood_year_gauge_levels(read_gauges())
            style()
            plot_gauge_comparison(levels, gallery)
            levels.to_csv(gallery / "water_levels_2017_2019.csv")
        else:
            render_gallery(gallery)
        # The user can keep viewing existing figures. Publish the matching manifest last.
        for path in sorted(gallery.iterdir(), key=lambda p: p.name == "figure_manifest.json"):
            target = output / path.name
            if not target.is_file() or digest(target) != digest(path):
                path.replace(target)


if __name__ == "__main__":
    main()

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import MaxNLocator, StrMethodFormatter
from plot_style import COLORS, GRID, INK, MUTED

FIGURES = Path(__file__).resolve().parents[1]
BENCHMARK = FIGURES / "plot_inputs/final_four_controller_flood_cases_v1/trajectories.csv"
HARD = FIGURES / "ottawa_frozen_history_v1"
KEYS = (
    ("ontario_applied_m3_s", "Lake Ontario release", "m³/s"),
    ("ottawa_executed_release_m3_s", "Ottawa operator release", "m³/s"),
    ("ontario_end_m", "Lake Ontario level at period end", "m"),
    ("pointe_claire_m", "Lake St. Louis level at Pointe-Claire", "m"),
)
ARMS = ("external_mpc", "stackelberg_mpc")
MONTHS = ("Mar", "Apr", "May", "Jun")


def spring_data(year, variant):
    benchmark = pd.read_csv(BENCHMARK).query("year == @year")
    by_arm = {
        arm: benchmark.loc[benchmark.arm.eq(arm)].set_index("period")
        for arm in ("rule_curve", *ARMS)
    }
    for arm, series in by_arm.items():
        assert series.index.tolist() == list(range(1, 49)) and series.status.eq("executed").all(), (
            arm
        )
    fields = [key for key, *_ in KEYS] + ["downstream_target_m"]
    np.testing.assert_array_equal(by_arm[ARMS[0]][fields], by_arm[ARMS[1]][fields])
    trial = pd.read_json(HARD / f"{year}_{variant}_trajectories.jsonl", lines=True)
    stops = trial.loc[trial.status.eq("no_admissible_candidate"), "period"].unique()
    (stop,) = stops
    hard = {}
    for arm in ARMS:
        hard[arm] = trial.loc[trial.arm.eq(arm) & trial.status.eq("executed")].set_index("period")
        assert hard[arm].index.tolist() == list(range(1, stop))
    return (
        by_arm["rule_curve"].loc[9:24],
        by_arm[ARMS[1]].loc[9:24],
        {arm: rows.loc[9:24] for arm, rows in hard.items()},
        int(stop),
    )


def plot(year, variant, output):
    plan, shared, hard, stop = spring_data(year, variant)
    stop_month = MONTHS[(stop - 9) // 4]
    series = [
        ("Filtered Plan 2014", plan, "#42526B", "-"),
        ("Both MPCs · shared benchmark", shared, "#147899", (0, (4, 2))),
        ("External MPC · hard limits", hard[ARMS[0]], COLORS[ARMS[0]], "-"),
        ("Stackelberg MPC · hard limits", hard[ARMS[1]], COLORS[ARMS[1]], (0, (3, 2))),
    ]
    fig, panels = plt.subplots(2, 2, figsize=(13, 8), sharex=True)
    fig.subplots_adjust(left=0.094, right=0.973, bottom=0.15, top=0.782, wspace=0.26, hspace=0.35)
    fig.text(0.094, 0.938, f"{year} spring flood replay", fontsize=24, weight="bold", color=INK)
    fig.text(
        0.094,
        0.893,
        f"March–June · Both hard-limit planners stopped at decision {stop} in {stop_month}.",
        fontsize=12,
        color=MUTED,
    )
    for ax, (key, label, units) in zip(panels.flat, KEYS, strict=True):
        for title, rows, color, line in series:
            ax.plot(
                rows.index, rows[key], color=color, ls=line, lw=2, marker="o", ms=2.6, label=title
            )
        ax.axvline(stop, color="#89827B", ls=":", lw=1.3)
        if key == "ontario_end_m":
            ax.axhline(75.50, color="#96604F", ls=(0, (5, 3)), lw=1.25)
            ax.text(
                24.2,
                75.505,
                "75.50 m threshold",
                ha="right",
                va="bottom",
                color="#805245",
                fontsize=9,
            )
        if key == "pointe_claire_m":
            # These stage thresholds depend on each controller's Ontario starting level.
            targets = pd.concat([data.downstream_target_m for _, data, *_ in series], axis=1)
            thresholds = targets.min(axis=1), targets.max(axis=1)
            ax.fill_between(targets.index, *thresholds, step="mid", color="#DAD0B8", alpha=0.63)
            ax.step(
                shared.index,
                shared.downstream_target_m,
                where="mid",
                color="#96604F",
                ls=(0, (5, 3)),
                lw=1.35,
            )
        ax.set_title(label, loc="left", weight="bold", fontsize=12.5, pad=9)
        ax.set_ylabel(units)
        ax.yaxis.set_major_locator(MaxNLocator(5))
        ax.yaxis.set_major_formatter(
            StrMethodFormatter("{x:,.0f}" if units == "m³/s" else "{x:.2f}")
        )
        ax.set_xlim(8.7, 24.4)
        ax.set_xticks([9, 13, 17, 21], MONTHS)
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, pad=5)
    handles, labels = panels[0, 0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper left",
        bbox_to_anchor=(0.087, 0.858),
        ncols=4,
        frameon=False,
        labelcolor=INK,
        handlelength=2.6,
        fontsize=9.5,
    )
    fig.text(
        0.094,
        0.073,
        "Dashed brown lines show flood thresholds. The band spans the Lake St. Louis thresholds across controllers.",
        color=MUTED,
        fontsize=9,
    )
    fig.text(
        0.094,
        0.043,
        "The shared benchmark scores Ontario flood exposure as a penalty. Ottawa inflows and routing are synthetic.",
        color=MUTED,
        fontsize=9,
    )
    fig.savefig(output / f"spring_flood_replay_{year}.png")
    plt.close(fig)

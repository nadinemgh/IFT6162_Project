import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import MaxNLocator, PercentFormatter, StrMethodFormatter
from plot_style import COLORS, GRID, INK, LABELS, MUTED

FIGURES = Path(__file__).resolve().parents[1]
BENCHMARKS = ("final_four_controller_verification_v1", "final_four_controller_flood_cases_v1")
GUARDED = FIGURES / "ottawa_frozen_history_v1"
YEARS = list(range(2001, 2021))
EVENTS = (2017, 2019)
BASELINE = "rule_curve"
EXTERNAL = "external_mpc"
STACKELBERG = "stackelberg_mpc"
PPO = "ppo"
METRICS = (
    ("upstream_coastal", "Upstream coastal impacts", "Thousand building-period impacts", 1e-3),
    ("downstream_coastal", "Downstream coastal impacts", "Thousand building-period impacts", 1e-3),
    ("hydropower_value", "Hydropower value", "USD billions", 1e-9),
    ("recreational_boating", "Recreational boating cost", "USD millions", 1e-6),
    ("cost", "Operating cost score", "Annual score", 1),
)
STAGE = [
    "upstream_coastal",
    "downstream_coastal",
    "negative_energy_value",
    "recreational_boating",
    "cost",
]
INPUTS = [
    "ontario_realized_supply_m3_s",
    "ottawa_net_inflow_m3_s",
    "background_m3_s",
    "capacity_m3_s",
]
BASELINE_COLOR = "#28374B"
PPO_COLOR = "#755392"


def annual(trajectories, runs):
    keys = ["year", "arm", "seed"]
    assert not runs.duplicated(keys).any()
    executed = trajectories.loc[trajectories.status.eq("executed")]
    assert np.isfinite(executed[STAGE]).all().all()
    assert not executed.duplicated([*keys, "period"]).any()
    groups = executed.groupby(keys)
    counts = groups.period.agg(["size", "min", "max"])
    totals = groups[STAGE].sum().join(counts)
    counted = runs.set_index(keys).join(totals)
    assert pd.MultiIndex.from_frame(executed[keys].drop_duplicates()).isin(counted.index).all()
    np.testing.assert_array_equal(counted["size"].fillna(0), counted.executed_periods)
    attended = counted.loc[counted.executed_periods.gt(0)]
    assert attended["min"].eq(1).all() and attended["max"].eq(attended.executed_periods).all()
    complete = counted.status.eq("completed")
    assert (complete == counted.full_cost.notna()).all()
    assert counted.loc[complete, "size"].eq(48).all()
    np.testing.assert_allclose(
        counted.loc[complete, "cost"], counted.loc[complete, "full_cost"], atol=1e-9, rtol=0
    )
    counted.loc[~complete, STAGE] = np.nan
    counted["hydropower_value"] = -counted.pop("negative_energy_value")
    return counted[[*(key for key, *_ in METRICS), "status", "executed_periods"]].reset_index()


def load_history():
    stage = pd.concat(
        [
            pd.read_csv(FIGURES / "plot_inputs" / folder / "trajectories.csv")
            for folder in BENCHMARKS
        ]
    )
    runs = pd.concat(
        [pd.read_csv(FIGURES / "plot_inputs" / folder / "runs.csv") for folder in BENCHMARKS]
    )
    benchmark = annual(stage, runs)
    assert sorted(benchmark.year.unique()) == YEARS and benchmark.status.eq("completed").all()
    assert (
        benchmark.groupby(["year", "arm"])
        .size()
        .unstack()
        .eq({BASELINE: 1, EXTERNAL: 1, STACKELBERG: 1, PPO: 5})
        .all()
        .all()
    )

    plan = json.loads((GUARDED / "plan.json").read_text())
    results = json.loads((GUARDED / "summary.json").read_text())
    guarded_stage = []
    guarded_runs = []
    for year in YEARS:
        name = f"{year}_{plan['variant']}"
        guarded_stage.append(pd.read_json(GUARDED / f"{name}_trajectories.jsonl", lines=True))
        guarded_runs.extend(
            dict(metrics, year=year, arm=arm, seed=-1)
            for arm, metrics in results[name]["results"].items()
        )
    guarded_stage = pd.concat(guarded_stage).assign(seed=-1)
    # The paired differences use the same realized forcing and capacity.
    reference = stage.loc[stage.arm.eq(BASELINE)].set_index(["year", "period"])
    for frame in (stage, guarded_stage):
        executed = frame.loc[frame.status.eq("executed")].set_index(["year", "period"])
        np.testing.assert_allclose(
            executed[INPUTS], reference.loc[executed.index, INPUTS], atol=1e-6, rtol=0
        )
    guarded = annual(guarded_stage, pd.DataFrame(guarded_runs))
    return benchmark, guarded


def plot(metric, name, units, scale, benchmark, guarded, output):
    baseline = benchmark[BASELINE]
    ref = benchmark[EXTERNAL]
    stack = benchmark[STACKELBERG]
    np.testing.assert_allclose(ref, stack, atol=1e-9, rtol=1e-12)
    assert baseline.gt(0).all()
    fig, (level, shared, delta) = plt.subplots(3, 1, figsize=(12.3, 9.3), sharex=True)
    fig.subplots_adjust(left=0.115, right=0.972, bottom=0.125, top=0.835, hspace=0.47)
    fig.text(0.115, 0.949, name, fontsize=24, weight="bold", color=INK)
    direction = "Higher is better" if metric == "hydropower_value" else "Lower is better"
    fig.text(0.115, 0.915, f"Annual totals · 2001–2020 · {direction}", fontsize=11.5, color=MUTED)

    level.set_title("Shared benchmark", loc="left", weight="bold", pad=8)
    level.set_ylabel(units)
    level.yaxis.set_major_formatter(StrMethodFormatter("{x:,.3g}"))
    level.plot(
        YEARS,
        baseline * scale,
        color=BASELINE_COLOR,
        marker="o",
        lw=2,
        ms=4,
        label="Filtered Plan 2014",
    )
    for series, color, marker, line, label in (
        (stack, COLORS[STACKELBERG], "D", "--", "Both MPCs · identical"),
        (benchmark[PPO], PPO_COLOR, "x", ":", "PPO · five-seed mean"),
    ):
        level.plot(
            YEARS, series * scale, color=color, marker=marker, ls=line, lw=1.7, ms=4, label=label
        )
        shared.plot(
            YEARS, 100 * (series / baseline - 1), color=color, marker=marker, ls=line, lw=1.7, ms=4
        )
    handles, labels = level.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper left",
        bbox_to_anchor=(0.109, 0.909),
        ncols=3,
        frameon=False,
        labelcolor=INK,
        handlelength=2.6,
    )

    shared.set_title(
        "Shared benchmark · change from filtered Plan 2014", loc="left", weight="bold", pad=8
    )
    delta.set_title(
        "Frozen hard-limit MPC · change from filtered Plan 2014", loc="left", weight="bold", pad=8
    )
    for arm, marker, line in ((EXTERNAL, "o", "-"), (STACKELBERG, "D", "--")):
        relative = (guarded[arm] / baseline - 1) * 100
        delta.plot(
            YEARS,
            relative,
            ls=line,
            lw=1.75,
            marker=marker,
            ms=5,
            mfc="none",
            color=COLORS[arm],
            label=LABELS[arm],
        )
    for ax in (shared, delta):
        ax.axhline(0, color=BASELINE_COLOR, lw=1.0)
        ax.yaxis.set_major_formatter(PercentFormatter(decimals=1))
        ax.set_ylabel("Change from baseline")
    delta.legend(
        loc="upper right",
        bbox_to_anchor=(1.0, 1.185),
        ncols=2,
        frameon=False,
        labelcolor=INK,
        handlelength=2.6,
    )
    delta.set_xticks(YEARS, [str(year) for year in YEARS], rotation=40, ha="right")
    delta.set_xlim(YEARS[0] - 0.5, YEARS[-1] + 0.5)
    for ax in (level, shared, delta):
        ax.yaxis.set_major_locator(MaxNLocator(5))
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, pad=5)
        for event in EVENTS:
            ax.axvspan(event - 0.32, event + 0.32, color="#D6E7F1", alpha=0.6, lw=0, zorder=0)

    fig.text(
        0.115,
        0.054,
        "Shaded years are the 2017 and 2019 flood cases. Gaps mark incomplete hard-limit runs.",
        color=MUTED,
        fontsize=9,
    )
    fig.text(
        0.115,
        0.027,
        "Hard-limit runs use different planning constraints. Ottawa inputs and routing are synthetic.",
        color=MUTED,
        fontsize=9,
    )
    fig.savefig(output / f"{metric}.png")
    plt.close(fig)

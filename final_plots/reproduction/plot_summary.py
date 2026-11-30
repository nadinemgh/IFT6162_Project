import json

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, SymLogNorm
from plot_style import COLORS, GRID, INK, MUTED

BASELINE = "rule_curve"
EXTERNAL = "external_mpc"
STACK = "stackelberg_mpc"
MPC = (EXTERNAL, STACK)
COLS = (
    "upstream_coastal",
    "downstream_coastal",
    "hydropower_value",
    "recreational_boating",
    "cost",
)
INDICATORS = (
    "Upstream coastal impacts",
    "Downstream coastal impacts",
    "Hydropower value",
    "Recreational boating cost",
    "Operating cost score",
)
LABELS = ("External-ranked MPC", "Stackelberg MPC")


def read(path):
    return json.loads(path.read_text())


def heading(fig, title, subtitle):
    fig.text(0.086, 0.934, title, fontsize=23, weight="bold", color=INK)
    fig.text(0.086, 0.886, subtitle, fontsize=11, color=MUTED)


def footnote(fig, *lines):
    for i, line in enumerate(lines):
        fig.text(0.086, 0.095 - i * 0.035, line, fontsize=9, color=MUTED)


def aggregate(annual, comparison, output):
    data = annual.loc[annual.protocol.eq("shared_benchmark")]
    assert set(data.year) == set(range(2001, 2021))
    groups = (
        ("18 evaluation years", "reserved_18", ~data.year.isin([2017, 2019])),
        ("2017 and 2019", "flood_case_pair", data.year.isin([2017, 2019])),
        ("20 historical years", "historical_20", data.year.ge(2001)),
    )
    fig, panels = plt.subplots(1, 3, figsize=(12.4, 5.9))
    fig.subplots_adjust(left=0.29, right=0.96, top=0.715, bottom=0.2, wspace=0.18)
    heading(
        fig,
        "Performance versus filtered Plan 2014",
        "Shared benchmark · Percentage change in annual means",
    )
    palette = LinearSegmentedColormap.from_list("improvement", ["#66ADAF", "#FAFCFC", "#E0A487"])
    norm = SymLogNorm(1.5, vmin=-40, vmax=40)

    for i, (ax, (title, key, mask)) in enumerate(zip(panels, groups, strict=True)):
        values = data.loc[mask].groupby("arm")[list(COLS)].mean()
        np.testing.assert_allclose(values.loc[STACK], values.loc[EXTERNAL], atol=1e-9, rtol=1e-12)
        for arm, mean in values.cost.items():
            np.testing.assert_allclose(
                mean, comparison[key][arm]["mean_annual_cost"], atol=1e-10, rtol=0
            )
        changes = (100 * (values.loc[[STACK, "ppo"]] / values.loc[BASELINE] - 1)).T.to_numpy()
        color_values = changes.copy()
        color_values[2] *= -1  # Higher hydropower value is favorable.
        ax.imshow(color_values, cmap=palette, norm=norm, aspect="auto")
        for row, col in np.ndindex(changes.shape):
            number = changes[row, col]
            precision = 3 if abs(number) < 0.1 else 1
            ax.text(
                col,
                row,
                f"{number:+.{precision}f}%",
                color=INK,
                ha="center",
                va="center",
                fontsize=10,
            )
        ax.set_title(title, loc="center", fontsize=11.5, weight="bold", pad=11)
        ax.set_xticks([0, 1], ["Both MPCs", "PPO"])
        ax.set_yticks(range(len(INDICATORS)), INDICATORS if i == 0 else [])
        ax.tick_params(length=0, pad=6)
    footnote(
        fig,
        "Teal means improvement. Orange means deterioration. Higher hydropower value is favorable.",
        "The two MPCs matched. PPO averages five seeds per year. The two flood years are part of the 20-year group.",
    )
    fig.savefig(output / "benchmark_aggregate.png")
    plt.close(fig)


def completion(comparison, output):
    years = comparison["guarded_by_year"]
    result = comparison["guarded_mpc"]["historical_20"]
    counts = [len(result["controllers"][arm]["completed_years"]) for arm in MPC]
    paired = result["stackelberg_vs_external"]
    costs = [paired["mean_annual_cost"][name] for name in ("reference", "challenger")]
    paired_years = len(paired["paired_complete_years"])
    stopped = [
        (year, row)
        for year, row in years.items()
        if any(r["status"] != "completed" for r in row.values())
    ]
    fig, (timeline, costs_plot) = plt.subplots(
        1, 2, figsize=(12.4, 6.4), gridspec_kw={"width_ratios": (2, 1)}
    )
    fig.subplots_adjust(left=0.115, right=0.954, top=0.73, bottom=0.20, wspace=0.44)
    heading(
        fig,
        "Hard flood limits and year-end completion",
        f"2001–2020 · External-ranked {counts[0]}/20 years · Stackelberg {counts[1]}/20 years",
    )
    positions = np.arange(len(stopped))
    for index, (arm, label) in enumerate(zip(MPC, LABELS, strict=True)):
        values = [row[arm]["executed_periods"] for _, row in stopped]
        y = positions + (index - 0.5) * 0.32
        timeline.barh(y, values, height=0.28, color=COLORS[arm], label=label)
        for end, loc in zip(values, y, strict=True):
            timeline.text(end + 0.75, loc, str(end), va="center", color=INK, fontsize=9)
    timeline.axvline(48, color=MUTED, lw=1, ls="--")
    timeline.set(
        yticks=positions,
        yticklabels=[year for year, _ in stopped],
        xlim=(0, 53),
        xlabel="Quarter-months completed",
    )
    timeline.invert_yaxis()
    timeline.set_title("Years with an incomplete rollout", loc="left", weight="bold")
    timeline.legend(
        loc="upper left", bbox_to_anchor=(-0.02, 1.20), frameon=False, ncols=2, fontsize=9
    )
    timeline.grid(axis="x", color=GRID)
    timeline.set_axisbelow(True)

    bars = costs_plot.bar([0, 1], costs, color=[COLORS[arm] for arm in MPC], width=0.54)
    costs_plot.bar_label(bars, fmt="%.5f", padding=5, color=INK)
    costs_plot.set(
        ylim=(0, max(costs) * 1.26),
        xticks=[0, 1],
        xticklabels=["External-ranked", "Stackelberg"],
        ylabel="Mean annual cost",
    )
    costs_plot.set_title(
        f"Cost on {paired_years} jointly completed years", loc="left", weight="bold"
    )
    costs_plot.grid(axis="y", color=GRID)
    costs_plot.set_axisbelow(True)
    footnote(
        fig,
        f"Both planners completed the other {paired_years} years and had zero modeled flood exposure or physical violations over executed periods.",
        "The cost comparison uses only jointly completed years. Ottawa inputs and routing are synthetic.",
    )
    fig.savefig(output / "hard_limit_completion.png")
    plt.close(fig)


def flood_headroom(replay, bounds, output):
    years = ["2017", "2019"]
    names = ["January replay gained", "Optimistic upper bound", "Issued forecast required at least"]
    gains = [
        replay["years"][year]["controllers"][STACK]["extra_ontario_headroom_at_shared_period_m"]
        for year in years
    ]
    reference = [bounds["years"][year][STACK] for year in years]
    series = (
        gains,
        [item["extra_headroom_upper_bound_m"] for item in reference],
        [item["issued_minimum_needed_m"] for item in reference],
    )
    fig, ax = plt.subplots(figsize=(12.4, 6.3))
    fig.subplots_adjust(left=0.14, right=0.95, top=0.748, bottom=0.225)
    heading(
        fig,
        "Earlier releases fell short in both flood cases",
        "Extra Ontario level headroom at the original hard-limit stop · Stackelberg replay",
    )
    positions = np.arange(len(years))
    for j, (name, deltas, color) in enumerate(
        zip(names, series, ("#087E83", "#5F7396", "#B5633D"), strict=True)
    ):
        bars = ax.barh(
            positions + (j - 1) * 0.20, 100 * np.array(deltas), height=0.17, label=name, color=color
        )
        ax.bar_label(bars, fmt="%.1f cm", padding=5, color=INK, fontsize=10)
    ax.set(
        yticks=positions,
        yticklabels=["2017 · Decision 13", "2019 · Decision 16"],
        xlim=(0, 26),
        xlabel="Additional headroom (cm)",
    )
    ax.invert_yaxis()
    ax.legend(loc="upper left", bbox_to_anchor=(-0.01, 1.16), frameon=False, ncols=3, fontsize=9)
    ax.grid(axis="x", color=GRID)
    ax.set_axisbelow(True)
    footnote(
        fig,
        "The 2017 bound allows Ottawa releases to vary. The 2019 bound holds archived Ottawa releases fixed",
        "and keeps Ontario levels at or below the archived path. A joint 2019 recovery remains unverified.",
    )
    fig.savefig(output / "flood_case_headroom.png")
    plt.close(fig)

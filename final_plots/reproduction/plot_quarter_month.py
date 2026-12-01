from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import MaxNLocator, StrMethodFormatter
from plot_style import GRID, INK, MUTED

FIGURES = Path(__file__).resolve().parents[1]
FOLDERS = ("final_four_controller_verification_v1", "final_four_controller_flood_cases_v1")
ARMS = ("rule_curve", "external_mpc", "stackelberg_mpc", "ppo")
LABELS = ("Filtered Plan 2014", "External-ranked MPC", "Stackelberg MPC", "PPO · five-seed mean")
YEARS = np.arange(2001, 2021)
EVENTS = (2017, 2019)
PERIODS = 48
METRICS = (
    ("upstream_coastal", "Upstream coastal impacts", "Building impacts per period", 1),
    ("downstream_coastal", "Downstream coastal impacts", "Building impacts per period", 1),
    ("negative_energy_value", "Hydropower value", "USD millions per period", -1e-6),
    ("recreational_boating", "Recreational boating cost", "USD millions per period", 1e-6),
    ("reward", "Operating reward", "Negative operating cost per period", 1),
)
FILENAMES = {"negative_energy_value": "hydropower_value", "reward": "operating_reward"}
RELEASES = ("ontario_applied_m3_s", "ottawa_executed_release_m3_s")
COLORS = ("#414A5F", "#B56C42", "#007A80", "#755498")
LINESTYLES = ("-", "-", (0, (2, 2.5)), "-")
WIDTHS = (1.0, 1.25, 1.0, 0.78)
INPUTS = (
    "ontario_realized_supply_m3_s",
    "ottawa_net_inflow_m3_s",
    "background_m3_s",
    "capacity_m3_s",
)


def load_traces():
    raw = pd.concat(
        [pd.read_csv(FIGURES / "plot_inputs" / folder / "trajectories.csv") for folder in FOLDERS]
    )
    assert sorted(raw.year.unique()) == YEARS.tolist()
    assert set(raw.arm) == set(ARMS) and raw.status.eq("executed").all()
    keys = ["year", "period", "arm"]
    assert not raw.duplicated([*keys, "seed"]).any()
    counts = raw.groupby(keys).size().unstack("arm")
    assert len(counts) == len(YEARS) * PERIODS
    assert (
        counts.eq({"rule_curve": 1, "external_mpc": 1, "stackelberg_mpc": 1, "ppo": 5}).all().all()
    )
    assert (raw.groupby(["year", "arm", "seed"]).period.nunique() == PERIODS).all()
    assert raw.period.between(1, PERIODS).all() and raw.period.eq(raw.quarter_month).all()
    columns = [*(key for key, *_ in METRICS), *RELEASES]
    assert np.isfinite(raw[columns]).all().all()
    np.testing.assert_allclose(raw.reward, -raw.cost, rtol=0, atol=1e-10)
    reference = raw.loc[raw.arm.eq("rule_curve")].set_index(["year", "period"])
    indexed = raw.set_index(["year", "period"])
    np.testing.assert_allclose(
        indexed[list(INPUTS)], reference.loc[indexed.index, list(INPUTS)], rtol=0, atol=1e-6
    )
    means = raw.groupby(keys)[columns].mean().unstack("arm").sort_index()
    for key in columns:
        np.testing.assert_array_equal(means[key]["external_mpc"], means[key]["stackelberg_mpc"])
    return means


def draw_lines(ax, x, data, key, scale):
    for arm, label, color, ls, width in zip(ARMS, LABELS, COLORS, LINESTYLES, WIDTHS, strict=True):
        values = data[key][arm].to_numpy().reshape(len(YEARS), PERIODS) * scale
        # Each year has its own initial state. Leave a line break before the next annual replay.
        values = np.column_stack([values, np.full(len(YEARS), np.nan)])
        ax.plot(
            x,
            values.ravel(),
            color=color,
            ls=ls,
            lw=width,
            label=label,
            alpha=0.75 if arm == "ppo" else 0.91,
        )


def plot(data, metric, title, units, scale, output):
    fig, axes = plt.subplots(3, 1, figsize=(18, 8.3), sharex=True)
    fig.subplots_adjust(left=0.082, right=0.975, top=0.80, bottom=0.13, hspace=0.46)
    fig.text(0.082, 0.948, f"{title} and reservoir releases", color=INK, fontsize=25, weight="bold")
    fig.text(
        0.082,
        0.903,
        "One point per quarter-month · Shared benchmark · 2001–2020",
        color=MUTED,
        fontsize=12,
    )
    periods = np.arange(len(YEARS) * PERIODS).reshape(len(YEARS), PERIODS)
    x = np.column_stack([periods, periods[:, -1] + 0.5]).ravel()
    labels = (
        (metric, title, units, scale),
        (RELEASES[0], "Ontario release", "m³/s", 1),
        (RELEASES[1], "Ottawa operator release", "m³/s", 1),
    )

    for ax, (key, label, ylabel, factor) in zip(axes, labels, strict=True):
        for i, year in enumerate(YEARS):
            start = i * PERIODS - 0.5
            if year in EVENTS:
                ax.axvspan(start, start + PERIODS, color="#D6E7F1", alpha=0.7, lw=0, zorder=0)
            if i:
                ax.axvline(start, color=GRID, lw=0.65)
        draw_lines(ax, x, data, key, factor)
        ax.set_title(label, loc="left", color=INK, weight="bold", fontsize=12, pad=6)
        ax.set_ylabel(ylabel)
        ax.yaxis.set_major_locator(MaxNLocator(4))
        ax.yaxis.set_major_formatter(
            StrMethodFormatter("{x:,.2g}" if key == "reward" else "{x:,.0f}")
        )
        ax.grid(axis="y", color=GRID, lw=0.7)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, pad=4)

    axes[-1].set_xlim(-0.5, len(YEARS) * PERIODS - 0.5)
    axes[-1].set_xticks((np.arange(len(YEARS)) + 0.5) * PERIODS - 0.5, YEARS)
    handles, names = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        names,
        loc="upper left",
        bbox_to_anchor=(0.079, 0.876),
        ncols=4,
        frameon=False,
        labelcolor=INK,
        handlelength=3.5,
        fontsize=10.5,
    )
    fig.text(
        0.082,
        0.055,
        "Shading marks 2017 and 2019. Line breaks mark the start of each annual replay.",
        color=MUTED,
        fontsize=9.5,
    )
    fig.text(
        0.082,
        0.029,
        "The MPC curves overlap exactly. Ottawa inputs and routing are synthetic.",
        color=MUTED,
        fontsize=9.5,
    )
    fig.savefig(output / f"macro_{FILENAMES.get(metric, metric)}.png")
    plt.close(fig)

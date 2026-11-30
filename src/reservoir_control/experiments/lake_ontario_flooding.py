"""Compare historical Lake Ontario net total supply with the permitted outflow in 2017 and 2019.

After initializing the repository's submodules, run from the repository root:

    uv run --locked --group ontario python -m reservoir_control.experiments.lake_ontario_flooding

The two figures go in final_plots. Pass --csv PATH to save all 96 quarter-month
comparisons. The full-year benchmark uses soft flood-stage penalties.
The operating rules and historical net total supply come from the pinned
Lake Ontario–St. Lawrence River (LOSLR) simulator in external/loslr_regulation_optimization.
"""

from argparse import ArgumentParser
from calendar import month_abbr
from math import ceil, floor
from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.colors import ListedColormap
from matplotlib.figure import Figure
from matplotlib.ticker import StrMethodFormatter

from reservoir_control.experiments.coupled_cases import annual_cases
from reservoir_control.experiments.coupled_forecast import (
    forecast_f_ceiling,
    forecast_forcing,
    native_step,
)
from reservoir_control.experiments.final_coupled_env import HardCoupledEnv
from reservoir_control.study_config import (
    COUPLED_CONFIG,
    REPO_ROOT,
    load_follower_config,
    load_settings,
)
from reservoir_control.systems.loslr.coupled import load_protocol, start_states
from reservoir_control.systems.loslr.data import load_inputs
from reservoir_control.systems.loslr.model import OntarioModel
from reservoir_control.systems.loslr.native import native_reference
from reservoir_control.systems.loslr.physics import FLOW_SCALE

YEARS = (2017, 2019)
DEFAULT_FIGURE = REPO_ROOT / "final_plots/lake_ontario_inflow_vs_outflow.png"
LIMITS_FIGURE = REPO_ROOT / "final_plots/lake_ontario_release_limits.png"
INFLOW, LIMIT, RELEASE, CHANNEL = "#60468c", "#b74d16", "#006568", "#657580"
NATIVE, DOWNSTREAM = "#176395", "#a23d76"
INK, GRID, HIGH_WATER = "#19394a", "#dce3e6", "#edf2f4"


def highest_passing_release(applied, upper, blocking_rule):
    """Test whole m³/s from the top down, then refine the highest passing metre to 0.001 m³/s."""
    if blocking_rule(upper) is None:
        return upper, None
    low = applied
    for trial in range(floor(upper), ceil(applied) - 1, -1):
        if blocking_rule(trial) is None:
            low = trial
            break
    high = min(upper, floor(low) + 1)
    rule = blocking_rule(high)
    if rule is None:
        raise ArithmeticError("The upper end of the release bracket must bind")
    while high - low > 0.001:
        trial = (low + high) / 2
        restriction = blocking_rule(trial)
        if restriction is None:
            low = trial
        else:
            high, rule = trial, restriction
    return low, rule


def operating_limits(context, row, step, tolerance):
    """Compute the LOSLR ceiling, the remaining study flow allowance and the combined ceiling."""
    _, problem, level, previous, ice, limits = context
    if problem.routing_matrix[0].any():
        raise ValueError("This diagnostic requires Ottawa's current arrival to be fixed in transit")
    other = step["background_m3_s"] + step["ottawa_arrival_m3_s"]
    if (
        abs(other - problem.other_downstream_m3_s[0] - problem.in_transit_contribution_m3_s[0])
        > tolerance
    ):
        raise ArithmeticError("Routed arrivals differ between the decision and execution")
    room = problem.downstream_capacity_m3_s[0] - other
    forcing = forecast_forcing([row], 0, other)

    def native_rule(release):
        """Return the LOSLR Bv7 rule that would change a proposed release."""
        _, allowed, regime = native_step(
            forcing, forcing["ontNTS_QM1"], release / FLOW_SCALE, (level, previous, ice), limits
        )
        return regime if abs(allowed * FLOW_SCALE - release) > tolerance else None

    def replay_rule(release):
        """Apply the planner's conservative forecast F-limit as well as the native operating rules."""
        if release + other > forecast_f_ceiling(level, forcing["ptclaireR"], release) + tolerance:
            return "F"
        return native_rule(release)

    applied = step["ontario_applied_m3_s"]
    if applied > room + tolerance or replay_rule(applied) is not None:
        raise ArithmeticError("The executed release fails the reconstructed operating limits")
    # Bv7.py's L-limit is at most 10,700 m³/s in navigation season and 11,500 otherwise.
    # Its low-water minimum is below those values in these two flood years.
    native, _ = highest_passing_release(applied, 11_500, native_rule)
    operating, rule = highest_passing_release(applied, room, replay_rule)
    return native, room, operating, rule or "combined flow"


def replay_policy(model, cases, costs, policy):
    """Reconstruct one policy's operating ceiling and record the supply used in the lake balance."""
    env = HardCoupledEnv(model, cases, costs, recovery_mode="peak_protected")
    rows = []
    for index, case in enumerate(cases):
        env.reset(options={"case": index})
        for quarter, forcing in enumerate(case["rows"], start=1):
            context = env.context
            _, _, done, truncated, step = env.apply(policy)
            if (step["status"], step["quarter_month"], done, truncated) != (
                "executed",
                quarter,
                quarter == 48,
                False,
            ):
                raise RuntimeError(
                    f"Incomplete {policy} replay for {case['year']}, period {quarter}"
                )
            applied = step["ontario_applied_m3_s"]
            native, room, limit, rule = operating_limits(
                context, forcing, step, env.tolerance.flow_m3_s
            )
            supply = step["ontario_realized_supply_m3_s"]
            if supply != forcing["ontNTS"]:
                raise ArithmeticError("The executed net supply differs from the historical input")
            level = step["ontario_start_m"]
            rows.append(
                {
                    "year": case["year"],
                    "quarter_month": quarter,
                    "lake_ontario_start_m": level,
                    "lake_ontario_end_m": step["ontario_end_m"],
                    "applied_m3_s": applied,
                    "one_step_operating_limit_m3_s": limit,
                    "native_operating_limit_m3_s": native,
                    "downstream_room_for_lake_ontario_m3_s": room,
                    "combined_ceiling_m3_s": step["capacity_m3_s"],
                    "ottawa_arrival_m3_s": step["ottawa_arrival_m3_s"],
                    "background_m3_s": step["background_m3_s"],
                    "binding_rule": rule,
                    "realized_net_inflow_m3_s": supply,
                    "inflow_minus_limit_m3_s": supply - limit,
                    # Plan 2014 Compendium, Annex B2.2 (channel capacity at the starting level).
                    "channel_capacity_at_start_m3_s": 747.2 * (level - 69.10) ** 1.47,
                }
            )
    return pd.DataFrame(rows)


def plot_year(axes, data, shoreline, *, compare_limits):
    """Draw the flow comparison, unused allowance and calendar for one replay year."""
    flow, unused, calendar = axes
    edges = np.arange(49)
    centres = edges[:-1] + 0.5
    months = list(month_abbr)[1:]
    supply = data.realized_net_inflow_m3_s.to_numpy()
    limit = data.one_step_operating_limit_m3_s.to_numpy()
    actual = data.applied_m3_s.to_numpy()
    excess = data.inflow_minus_limit_m3_s.to_numpy()
    high = data.lake_ontario_start_m.to_numpy() > shoreline
    bounds = np.flatnonzero(np.diff(np.r_[False, high, False]))
    for axis in (flow, unused):
        for start, end in bounds.reshape(-1, 2):
            axis.axvspan(start, end, color=HIGH_WATER, lw=0, zorder=0)
        axis.grid(axis="y", color=GRID, lw=0.7)
        axis.set_axisbelow(True)
        axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    if compare_limits:
        flow.stairs(
            limit, edges, baseline=None, color=LIMIT, lw=4.6, label="Maximum allowed outflow"
        )
        flow.stairs(
            data.native_operating_limit_m3_s,
            edges,
            baseline=None,
            color=NATIVE,
            lw=1.8,
            linestyle=(0, (5, 3)),
            label="Simulator’s Plan 2014 limit",
        )
        flow.stairs(
            data.downstream_room_for_lake_ontario_m3_s,
            edges,
            baseline=None,
            color=DOWNSTREAM,
            lw=2.4,
            linestyle=(0, (1, 2)),
            label="Lake Ontario’s share of the downstream cap",
        )
    else:
        flow.stairs(supply, edges, baseline=None, color=INFLOW, lw=2.1, label="Actual net inflow")
        flow.stairs(
            limit, edges, baseline=None, color=LIMIT, lw=2.6, label="Maximum allowed outflow"
        )
    flow.scatter(
        centres,
        actual,
        s=17,
        facecolor=RELEASE,
        edgecolor="white",
        linewidth=0.45,
        zorder=4,
        label="Release chosen by both MPCs",
    )
    flow.stairs(
        data.channel_capacity_at_start_m3_s,
        edges,
        baseline=None,
        color=CHANNEL,
        lw=1.5,
        linestyle="--",
        label="Channel capacity",
    )
    flow.set_yticks([6000, 8000, 10000, 12000, 14000])
    flow.set_ylim(5500, 14500)
    flow.set_title(
        str(int(data.year.iloc[0])), loc="left", size=18, weight="bold", color=INK, pad=9
    )
    flow.tick_params(axis="x", labelbottom=True)
    peak = int(np.argmax(excess))
    rule_names = {"I": "ice-formation rule", "combined flow": "remaining downstream room"}
    peak_rule = data.binding_rule.iloc[peak]
    flow.annotate(
        f"{limit[peak]:,.0f} m³/s\n{rule_names.get(peak_rule, peak_rule)}",
        xy=(centres[peak], limit[peak]),
        xytext=(centres[peak] + 8, 6560),
        ha="center",
        va="center",
        fontsize=9,
        color=INK,
        bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.95),
        arrowprops=dict(arrowstyle="-", lw=0.85, color=CHANNEL, shrinkB=5),
    )

    spare = np.maximum(0, limit - actual)
    unused.bar(centres, spare, color=LIMIT, width=0.78)
    unused.set_yticks([0, 300, 600])
    unused.set_ylim(0, 650)
    unused.set_title(
        f"Release within 1 m³/s of the limit on {(spare <= 1).sum()} of 48 dates",
        loc="left",
        size=10.5,
        color=INK,
        pad=6,
    )

    if compare_limits:
        delta = data.downstream_room_for_lake_ontario_m3_s - data.native_operating_limit_m3_s
        # The F-limit guard and numerical search agree within 0.01 m³/s on these decisions.
        cells = np.select([delta > 0.01, delta < -0.01], [0, 1], default=2)
        colors = [NATIVE, DOWNSTREAM, "#c6cdd1"]
        calendar_title = "Which limit set the maximum outflow?"
        month = months[peak // 4]
        calendar_note = (
            f"{month}, quarter {peak % 4 + 1}  ·  Simulator {data.native_operating_limit_m3_s.iloc[peak]:,.0f}"
            f"  ·  Downstream room {data.downstream_room_for_lake_ontario_m3_s.iloc[peak]:,.0f} m³/s"
        )
    else:
        cells = excess > 0
        colors = ["#e9edf0", INFLOW]
        calendar_title = f"Net inflow above the limit on {cells.sum()} of 48 dates"
        calendar_note = f"Largest excess  ·  {months[peak // 4]}, quarter {peak % 4 + 1}  ·  {excess[peak]:,.0f} m³/s"
    calendar.pcolormesh(
        np.arange(0, 49, 4),
        np.arange(5),
        cells.reshape(12, 4).T,
        cmap=ListedColormap(colors),
        vmin=0,
        vmax=len(colors) - 1,
        edgecolors="white",
        linewidth=1,
    )
    calendar.set_ylim(4, 0)
    calendar.set_yticks(np.arange(4) + 0.5, ["1", "2", "3", "4"])
    calendar.tick_params(axis="y", labelleft=True)
    calendar.set_xticks(np.arange(2, 48, 4), months)
    calendar.set_title(calendar_title, loc="left", size=11, weight="bold", color=INK, pad=6)
    calendar.set_xlabel(calendar_note, color=INK, size=10.5, labelpad=8)
    for axis in axes:
        axis.set_xlim(0, 48)
        axis.spines[["top", "left", "right"]].set_visible(False)
        axis.spines["bottom"].set_color(GRID)
        axis.tick_params(length=0, pad=4, colors=CHANNEL, labelsize=9.5)
    return flow.get_legend_handles_labels()


def generate_figure(data, shoreline, path, *, compare_limits):
    """Render both annual comparisons on shared scales and save the figure to disk."""
    figure = Figure(figsize=(14.2, 9), facecolor="white")
    axes = figure.subplots(
        3, 2, sharex="col", sharey="row", gridspec_kw={"height_ratios": [3.0, 0.85, 1.05]}
    )
    figure.subplots_adjust(
        left=0.084, right=0.979, bottom=0.156, top=0.796, hspace=0.47, wspace=0.109
    )
    (cap,) = data.combined_ceiling_m3_s.unique()
    (background,) = data.background_m3_s.unique()
    if compare_limits:
        title = "What sets Lake Ontario’s maximum outflow?"
        subtitle = (
            f"The orange line follows the tighter limit. The downstream allowance is "
            f"{cap:,.0f} minus arriving Ottawa flow and {background:,.0f} m³/s of background inflow."
        )
        calendar_key = (
            "Blue cells mark the simulator’s Plan 2014 limit, magenta the downstream allowance, and grey a tie within 0.01 m³/s. "
            "Lines overlap when limits agree."
        )
    else:
        title = "When did Lake Ontario receive more water than it could release?"
        subtitle = "Compare historical net total supply with the maximum outflow allowed at each decision in the two MPC replays."
        calendar_key = (
            f"Purple cells mark inflow above the orange line. This limit combines the simulator’s Plan 2014 rules "
            f"with the study’s {cap:,.0f} m³/s Lake St. Louis flow ceiling."
        )
    figure.text(0.084, 0.947, title, fontsize=23, weight="bold", color=INK)
    figure.text(0.084, 0.907, subtitle, fontsize=12, color=CHANNEL)
    for column, year in enumerate(YEARS):
        handles, labels = plot_year(
            axes[:, column], data.loc[data.year == year], shoreline, compare_limits=compare_limits
        )
    figure.legend(
        handles,
        labels,
        loc="upper left",
        bbox_to_anchor=(0.083, 0.881),
        ncols=len(labels),
        frameon=False,
        borderaxespad=0,
        columnspacing=1.65,
        fontsize=9.6 if compare_limits else 11,
    )
    axes[0, 0].set_ylabel("Flow (m³/s)", labelpad=12)
    axes[1, 0].set_ylabel("Unused outflow\n(m³/s)", labelpad=12)
    axes[2, 0].set_ylabel("Quarter\nof month", labelpad=17)
    figure.text(0.084, 0.068, calendar_key, color=CHANNEL, fontsize=10.2)
    figure.text(
        0.084,
        0.041,
        f"Grey shading marks periods starting above {shoreline:.2f} m on Lake Ontario. The grey dashed curve shows channel capacity at the starting level (Plan 2014, Annex B2.2).",
        color=CHANNEL,
        fontsize=10.2,
    )
    path.parent.mkdir(exist_ok=True, parents=True)
    figure.savefig(path, dpi=160)


def main():
    """Replay both policies, verify their shared trajectory and save the comparison."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=DEFAULT_FIGURE, help="Inflow comparison figure"
    )
    parser.add_argument(
        "--limits-output", type=Path, default=LIMITS_FIGURE, help="Release limits figure"
    )
    parser.add_argument("--csv", type=Path, help="Optional quarter-month comparison table")
    args = parser.parse_args()
    # These two original diagnostics compare the joint 12,000 m³/s ceiling with Bv7.
    design = {
        **load_settings(COUPLED_CONFIG, "annual"),
        "annual_downstream_capacity_m3_s": 12_000.0,
        "lake_ontario_limit_mode": "Bv7",
    }
    protocol = load_protocol()
    costs = {**protocol, "incomplete_penalty": design["incomplete_penalty"]}
    reference = native_reference()
    model, frame = OntarioModel(reference), load_inputs(reference)
    cases = annual_cases(
        frame, start_states(model, frame, YEARS), YEARS, load_follower_config(), design
    )
    data = replay_policy(model, cases, costs, "external_mpc")
    comparison = replay_policy(model, cases, costs, "stackelberg_mpc")
    pd.testing.assert_frame_equal(data, comparison, rtol=0, atol=1e-6)
    generate_figure(data, protocol["ontario_flood_cap_m"], args.output, compare_limits=False)
    generate_figure(data, protocol["ontario_flood_cap_m"], args.limits_output, compare_limits=True)
    if args.csv:
        args.csv.parent.mkdir(exist_ok=True, parents=True)
        data.to_csv(args.csv, index=False)


if __name__ == "__main__":
    main()

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import PercentFormatter
from plot_style import BG, GRID, INK, MUTED

METRICS = {
    "upstream_coastal": "Upstream coastal impacts",
    "downstream_coastal": "Downstream coastal impacts",
    "hydropower_value_usd": "Hydropower value",
    "recreational_boating": "Recreational boating cost",
    "cost": "Operating cost score",
    "upstream_exposure_m_periods": "Ontario flood exposure",
    "downstream_exposure_m_periods": "Lake St. Louis flood exposure",
}


def plot(scopes, output):
    colors = ("#AF5E39", "#51648C", "#087E83")
    fig, ax = plt.subplots(figsize=(11.8, 5.8))
    fig.subplots_adjust(left=0.26, right=0.92, top=0.73, bottom=0.20)
    fig.text(
        0.06,
        0.932,
        "Stackelberg MPC versus filtered Plan 2014",
        fontsize=23,
        weight="bold",
        color=INK,
    )
    fig.text(
        0.06, 0.873, "Full-year replays with peak-protected recovery", fontsize=11.5, color=MUTED
    )
    keys = tuple(METRICS)[:5]
    points = [record["percent_change"][key] for record in scopes.values() for key in keys]
    ax.set_xlim(min(points) - 0.67, max(points) + 0.67)
    ax.axvline(0, color="#8196A2", lw=1.25)
    ax.set_ylim(len(keys) - 0.6, -0.57)
    ax.set_yticks(range(len(keys)), [METRICS[key] for key in keys], fontsize=11)
    ax.xaxis.set_major_formatter(PercentFormatter(xmax=100, decimals=0))
    ax.tick_params(length=0, pad=7)
    ax.set_xlabel("Change in summed indicator", labelpad=8)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    markers = ("o", "s", "D")
    handles = []
    for index, (label, record) in enumerate(scopes.items()):
        color, marker = colors[index], markers[index]
        handles.append(
            Line2D([0], [0], color=color, marker=marker, lw=0, label=label, markersize=6)
        )
        for row, key in enumerate(keys):
            value = record["percent_change"][key]
            y = row + (index - 1) * 0.24
            ax.hlines(y, min(0, value), max(0, value), color=color, lw=1.5, alpha=0.68)
            ax.scatter(value, y, marker=marker, color=color, s=31, zorder=3)
            precision = 3 if abs(value) < 0.1 else 2
            ax.annotate(
                f"{value:+.{precision}f}%",
                (value, y),
                xytext=(6 if value >= 0 else -6, 0),
                textcoords="offset points",
                va="center",
                ha="left" if value >= 0 else "right",
                fontsize=8.5,
                color=INK,
            )
    fig.legend(
        handles=handles,
        ncol=3,
        loc="upper left",
        bbox_to_anchor=(0.053, 0.838),
        frameon=False,
        labelcolor=INK,
    )
    fig.text(
        0.06,
        0.073,
        "Higher hydropower value is favorable. Lower values are favorable for the other four indicators.",
        color=MUTED,
        fontsize=9.5,
    )
    fig.text(
        0.06,
        0.038,
        "External-ranked MPC matched Stackelberg in these replays. Ottawa inflows, storage and routing are synthetic.",
        color=MUTED,
        fontsize=9.5,
    )
    fig.savefig(output / "ontario_stackelberg_aggregate_performance.png", facecolor=BG)
    plt.close(fig)

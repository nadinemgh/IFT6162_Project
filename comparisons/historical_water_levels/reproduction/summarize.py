"""Verify the matched benchmark, then export common annual scores, shoreline exposure and provenance."""

import json
import logging

import numpy as np
import pandas as pd
from physical_data import (
    COHORTS,
    FLOODS,
    KEY,
    LEVELS,
    MARGINS,
    METRICS,
    PARTS,
    RELEASES,
    read_historical,
    read_replays,
    score,
)
from physical_data import HISTORY as GAUGES
from prepare_engine import CARILLON, ENGINE, HISTORY, ORIGINAL, REVISION, RUN
from replay_real import BOUNDED, EXACT, TOLERANCE

from reservoir_control.evaluation.provenance import digest
from reservoir_control.study_config import COUPLED_CONFIG, load_follower_config, load_settings
from reservoir_control.systems.loslr.coupled import load_protocol


def exposure_table(traces, target):
    """Summarize comparable water levels and exposure for the full year and April–June."""
    records = []
    for (year, arm, seed), year_trace in traces.groupby(KEY):
        for window, rows in [
            ("Full year", year_trace),
            ("April–June", year_trace.query("13 <= period <= 24")),
        ]:
            result = dict(
                year=year,
                arm=arm,
                seed=seed,
                window=window,
                periods=len(rows),
                lake_ontario_threshold_m=target,
                pc_target_min_m=rows.downstream_target_m.min(),
                pc_target_max_m=rows.downstream_target_m.max(),
                cost=rows.cost.sum(),
            )
            for location, level, margin in zip(
                ("lake_ontario", "pointe_claire"), LEVELS, MARGINS, strict=True
            ):
                excess = (-rows[margin]).clip(lower=0)
                result.update(
                    {
                        location + "_peak_m": rows[level].max(),
                        location + "_above_target_periods": int((excess > 1e-9).sum()),
                        location + "_max_excess_m": excess.max(),
                        location + "_exposure_m_periods": excess.sum(),
                    }
                )
            records.append(result)
    return pd.DataFrame(records)


def main():
    """Require complete data, matching reference policies and closed balances before plotting."""
    costs = load_protocol()
    runs, simulated, hashes = read_replays(RUN / "evaluation", costs)
    measures = list(METRICS) + list(PARTS)
    published = json.loads((ENGINE / "final_plots/physical_limits_manifest.json").read_bytes())
    for cohort in ("events", "reserved"):
        archived = ORIGINAL / "evaluation" / cohort / "trajectories.csv"
        fresh = RUN / "evaluation" / cohort / "trajectories.csv"
        if (
            digest(fresh) != digest(archived)
            or digest(fresh) != published["inputs_sha256"][cohort + "/trajectories.csv"]
        ):
            raise ValueError(
                f"Fresh benchmark trajectory differs from published inputs in {cohort}"
            )
    if len(runs) != 160 or not runs.status.eq("completed").all():
        raise ValueError("Expected 160 complete benchmark runs")
    observed = read_historical(HISTORY, costs)
    real = pd.read_csv(RUN / "real/trajectories.csv")
    score(real, costs)
    if set(real.arm) != {BOUNDED, EXACT} or not real.status.eq("executed").all():
        raise ValueError("Both prospective-limit and exact-flow replays must finish")
    if (
        real.ontario_level_balance_residual_m.abs().max() > 0.500001e-6
        or real.ottawa_system_balance_residual_m3.abs().max() > 0.01
    ):
        raise ValueError("A historical replay lost water")
    np.testing.assert_allclose(
        real.st_louis_flow_m3_s,
        real.ontario_applied_m3_s + real.background_m3_s + real.ottawa_lake_arrival_m3_s,
        atol=1e-5,
        rtol=0,
    )
    bounded = real[real.arm == BOUNDED].set_index(["year", "period"]).sort_index()
    kkt = bounded[["follower_stationarity", "follower_complementarity"]]
    kkt_bound = load_follower_config()["acceptance"]["normalized_kkt"]
    if not np.isfinite(kkt).all().all() or (kkt > kkt_bound).any().any():
        raise ValueError("Ottawa follower optimality check failed")
    measured = observed.set_index(["year", "period"]).sort_index()
    np.testing.assert_allclose(
        bounded.recorded_release_m3_s, measured.ontario_applied_m3_s, atol=1e-10, rtol=0
    )
    # For an uncapped confluence, keeping the Ottawa operator fixed produces the same path.
    for (_, _), policy in simulated.groupby(["arm", "seed"]):
        matched = policy.set_index(["year", "period"]).sort_index()
        np.testing.assert_allclose(
            matched.ottawa_executed_release_m3_s,
            bounded.ottawa_executed_release_m3_s,
            atol=1e-5,
            rtol=0,
        )
        np.testing.assert_allclose(
            matched.ottawa_end_storage_m3, bounded.ottawa_end_storage_m3, atol=0.01, rtol=0
        )
        np.testing.assert_allclose(
            matched.background_m3_s, bounded.background_m3_s, atol=1e-8, rtol=0
        )
    jan = [
        "ontario_start_m",
        "ontario_previous_release_m3_s",
        "ottawa_start_storage_m3",
        "ottawa_start_transit_m3",
    ]
    baseline = simulated.query("arm == 'rule_curve' and period == 1").set_index("year").sort_index()
    for arm, group in real.query("period == 1").groupby("arm"):
        np.testing.assert_allclose(
            group.set_index("year").sort_index()[jan], baseline[jan], rtol=0, atol=1e-7
        )
    cuts = bounded.loc[bounded.cut_m3_s > TOLERANCE].reset_index()
    cut_cols = [
        "start",
        "year",
        "period",
        "cut_regime",
        "recorded_release_m3_s",
        "ontario_announced_m3_s",
        "ontario_applied_m3_s",
        "issue_cut_m3_s",
        "execution_cut_m3_s",
        "cut_m3_s",
    ]
    cuts[cut_cols].to_csv(RUN / "release_adjustments.csv", index=False)
    traced = pd.concat([simulated, real, observed], ignore_index=True)
    groups = traced.groupby(KEY)
    if not groups.size().eq(48).all() or not groups.period.nunique().eq(48).all():
        raise ValueError("Incomplete annual scores or duplicate dates")
    annual = (
        groups[measures]
        .sum(min_count=1)
        .join(groups[MARGINS].min())
        .groupby(["year", "arm"])
        .mean()
    )
    columns = (
        measures
        + RELEASES
        + LEVELS
        + MARGINS
        + ["downstream_target_m", "ontario_start_m", "ottawa_end_storage_m3"]
    )
    periods = traced.groupby(["year", "arm", "period"])[columns].mean()
    annual.to_csv(RUN / "annual.csv")
    periods.to_csv(RUN / "quarter_months.csv")
    exposure_table(traced, costs["ontario_flood_cap_m"]).to_csv(
        RUN / "shoreline_exposure.csv", index=False
    )
    cohort_means = pd.concat(
        {
            name: annual.loc[list(years)].groupby("arm")[measures].mean()
            for name, years in COHORTS.items()
        },
        names=["cohort"],
    )
    cohort_means.to_csv(RUN / "cohort_means.csv")
    # This is Ottawa's own realized tracking objective, kept separate from the Lake Ontario score.
    follower = load_follower_config()
    weights = follower["weights"]
    stored_error = (bounded.ottawa_end_storage_m3 - bounded.ottawa_storage_target_m3) / follower[
        "storage_scale_m3"
    ]
    release_error = (
        bounded.ottawa_executed_release_m3_s - bounded.ottawa_release_target_m3_s
    ) / follower["flow_scale_m3_s"]
    # January's initial queue holds the prior December release. Thereafter the one-step
    # transit queue delivers the previous executed outlet flow on the model's equal clock.
    previous_outlet = bounded.ottawa_executed_release_m3_s.groupby(level="year").shift()
    previous_outlet = previous_outlet.fillna(bounded.ottawa_arrival_m3_s)
    np.testing.assert_allclose(previous_outlet, bounded.ottawa_arrival_m3_s, rtol=0, atol=1e-5)
    change = (bounded.ottawa_executed_release_m3_s - previous_outlet) / follower["flow_scale_m3_s"]
    ottawa = bounded[
        [
            "ottawa_start_storage_m3",
            "ottawa_end_storage_m3",
            "ottawa_storage_target_m3",
            "ottawa_executed_release_m3_s",
        ]
    ].copy()
    ottawa["realized_stage_cost"] = (
        weights["storage"] * stored_error**2
        + weights["release"] * release_error**2
        + weights["change"] * change**2
    )
    ottawa["year_end_cost"] = np.where(
        ottawa.index.get_level_values("period") == 48, weights["terminal"] * stored_error**2, 0
    )
    ottawa.to_csv(RUN / "ottawa_tracking.csv")
    for arm in [BOUNDED, EXACT]:
        np.testing.assert_allclose(
            annual.xs(arm, level="arm").cost,
            annual.xs(arm, level="arm")[list(PARTS)].sum(axis=1),
            rtol=1e-9,
            atol=1e-10,
        )
    if annual.xs(GAUGES, level="arm")[list(METRICS)[1:]].notna().any().any():
        raise ValueError("Measured economic or coastal impacts must stay blank")
    dates = observed.set_index(["year", "period"]).start
    gauge_start = measured.xs(1, level="period")[
        ["ontario_start_m", "ontario_previous_release_m3_s"]
    ]
    baseline[jan].join(gauge_start, rsuffix="_gauges").to_csv(RUN / "january_starts.csv")
    design = load_settings(COUPLED_CONFIG, "annual")
    hashes.update(
        {
            "recorded_quarter_months": digest(HISTORY),
            "gauge_source_checks": digest(HISTORY.parent / "source_checks.json"),
            "carillon_monthly": digest(CARILLON),
            "coupled_config": digest(COUPLED_CONFIG),
            "published_gallery_manifest": digest(
                ENGINE / "final_plots/physical_limits_manifest.json"
            ),
            "board_weekly": digest(ENGINE / "final_plots/plot_inputs/board_weekly_outflows.csv"),
        }
    )
    hashes.update(
        {
            f"ppo_seed_{seed}": digest(ORIGINAL / f"training/seed_{seed}/agent/final.pt")
            for seed in costs["seeds"]
        }
    )
    bits = dict(
        main=REVISION,
        upstream=published["native_commit"],
        design=design,
        inputs_sha256=hashes,
        run_counts={
            "fresh_benchmark": len(runs),
            "real_releases_model_limits": 20,
            "exact_real_releases": 20,
        },
        quarter_months=len(bounded),
        physically_clipped=len(cuts),
        by_regime=cuts.cut_regime.value_counts().to_dict(),
        worst_cut=cuts.loc[cuts.cut_m3_s.idxmax(), cut_cols].to_dict() if len(cuts) else None,
        flood_year_clipped={str(y): int((cuts.year == y).sum()) for y in FLOODS},
        gauge_partial_pointe_claire_days=int((observed.days - observed.pointe_claire_days).sum()),
        model_balance_max_m=float(real.ontario_level_balance_residual_m.abs().max()),
        ottawa_balance_max_m3=float(real.ottawa_system_balance_residual_m3.abs().max()),
        fresh_reference_trajectory_hashes_equal_published=True,
        release_tolerance_m3_s=TOLERANCE,
        first_quarter_month=str(dates.iloc[0]),
        last_quarter_month=str(dates.iloc[-1]),
    )
    (RUN / "verification.json").write_text(
        json.dumps(bits, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    logging.info("\n%s\n%s", annual.cost.unstack().loc[list(FLOODS)], cohort_means.cost.unstack())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()

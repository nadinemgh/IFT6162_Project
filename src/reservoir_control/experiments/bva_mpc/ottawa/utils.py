"""Independent Ottawa gauge inputs and coupled follower problem preparation."""

from dataclasses import replace

import numpy as np

from reservoir_control.experiments.coupled_cases import annual_cases
from reservoir_control.systems.loslr.physics import FLOW_SCALE


def independent_gauge_inputs(gauges, predictions, year, method="direct_ar", horizon=5):
    """Use the same Britannia observations and causal bank as the follower ablation.

    Forecast CSV contains observed targets too; only predicted_m3_s is read.
    The first observation comes from the last completed QM of the previous year.
    """
    if method not in ("direct_ar", "persistence"):
        raise ValueError("Only causal direct_ar or persistence is supported")
    if horizon != 5:
        raise ValueError("The coupled experiment requires the existing five-QM bank")
    g = gauges.loc[gauges.gauge.eq("britannia")].set_index(["year", "qm"]).flow.sort_index()
    q = g.loc[year].reindex(range(1, 49)).to_numpy(float)
    prior = float(g.loc[(year - 1, 48)])
    if not np.isfinite(np.r_[prior, q]).all() or np.any(np.r_[prior, q] < 0):
        raise ValueError(f"Incomplete/negative Britannia data: {year}")
    p = predictions.loc[(predictions.year == year) & (predictions.method == method)]
    bank = (
        p.pivot(index="qm", columns="lead", values="predicted_m3_s")
        .reindex(index=range(1, 49), columns=range(1, horizon + 1))
        .to_numpy(float, copy=True)
    )
    for k in range(48):
        h = min(horizon, 48 - k)
        if not np.isfinite(bank[k, :h]).all():
            raise ValueError(f"Missing forecast: {year} QM{k + 1}, {method}")
        # Unused leads at year end are never passed to the native QP.
        bank[k, h:] = bank[k, h - 1]
    bank = np.maximum(bank, 0.0)
    if method == "persistence" and not np.allclose(bank, np.r_[prior, q[:-1]][:, None]):
        raise ValueError("Persistence bank does not match last completed gauge observation")
    return q, prior, bank


def independent_annual_cases(
    frame,
    states,
    years,
    base,
    design,
    *,
    gauges,
    predictions,
    alpha=0.40,
    method="direct_ar",
    study_cap=None,
    tail_target=8500.0,
    tail_reserve=250.0,
):
    """Replace only Ottawa's inputs. Preserve Ontario's annual initialization.

    Observed discharge is a proxy for aggregate source water, not measured net
    reservoir inflow. Both shares use the one-period routing assumption.
    """
    if not 0 < alpha <= 1 or not np.isfinite(alpha):
        raise ValueError("alpha must be in (0, 1]")
    capacity = float(design["annual_downstream_capacity_m3_s"] if study_cap is None else study_cap)
    if (
        not np.isfinite([capacity, tail_target, tail_reserve]).all()
        or min(capacity, tail_target, tail_reserve) < 0
        or capacity == 0
    ):
        raise ValueError("Invalid study capacity or tail settings")
    cases = annual_cases(frame, states, years, base, design)
    for case in cases:
        y = case["year"]
        q, prior, qf = independent_gauge_inputs(gauges, predictions, y, method)
        lagged = np.r_[prior, q[:-1]]
        inflow_bank = alpha * qf
        bg_bank = (1 - alpha) * np.column_stack((lagged, qf[:, :-1]))
        bg_real = (1 - alpha) * lagged
        cfg = case["config"]
        prev = float(
            np.clip(alpha * prior, cfg["release_minimum_m3_s"], cfg["release_maximum_m3_s"])
        )
        scenario = {
            **case["scenario"],
            "realized_net_inflow_m3_s": (alpha * q).tolist(),
            "downstream_capacity_m3_s": [capacity] * 48,
            "routing_delay_periods": 1,
            "initial_transit_volumes_m3": [prev * cfg["clock"]["duration_seconds"]],
            "realized_background_m3_s": bg_real.tolist(),
            "background_forecast_bank_m3_s": bg_bank.tolist(),
            "tail_target_m3_s": float(tail_target),
            "tail_reserve_m3_s": float(tail_reserve),
        }
        # Placeholder for legacy configuration validation ONLY. In independent
        # mode the replay replaces this slice with the current forecast vintage.
        cfg = {
            **cfg,
            "scenarios": [scenario],
            "known_other_downstream_forecast_m3_s": [float(bg_real[0])] * 48,
            "previous_executed_release_m3_s": prev,
            "forecast_noise": {
                **cfg["forecast_noise"],
                "initial_observed_inflow_estimate_m3_s": float(alpha * prior),
                "standard_deviation_m3_s": 0.0,
            },
        }
        # No historical Ontario releases are read for future commitments. The
        # first four are set by the existing planner; the fifth is set in replay.
        trajectory = case["trajectory"].copy()
        trajectory["ontFlow"] = float(case["start"].previous_release_m3_s) / FLOW_SCALE
        # Eliminate historical SLON from every decision row. These provisional
        # causal leads are replaced by the actual Ottawa response by the planner.
        provisional = np.clip(inflow_bank, cfg["release_minimum_m3_s"], cfg["release_maximum_m3_s"])
        nominal = bg_bank + np.column_stack((np.full(48, prev), provisional[:, :-1]))
        for j in range(1, 5):
            trajectory[f"slonFlow_QM{j}"] = nominal[:, j - 1]
        trajectory["stlouisontOut"] = nominal[:, 0]
        case.update(
            name=f"independent_{y}",
            design=f"britannia_{method}_{alpha:g}",
            trajectory=trajectory,
            rows=trajectory.to_dict("records"),
            config=cfg,
            scenario=scenario,
            bank=inflow_bank,
            independent_inputs=dict(
                gauge=q.tolist(),
                prior=prior,
                inflow=(alpha * q).tolist(),
                background=bg_real.tolist(),
                gauge_forecast_bank=qf.tolist(),
                background_forecast_bank=bg_bank.tolist(),
            ),
        )
    return cases


def independent_problem(problem, scenario, k):
    h = len(problem.duration_seconds)

    bank = np.asarray(scenario["background_forecast_bank_m3_s"], dtype=float)

    if (
        bank.ndim != 2
        or bank.shape[0] != len(scenario["realized_net_inflow_m3_s"])
        or bank.shape[1] < h
    ):
        raise ValueError("Invalid independent background forecast bank shape")

    bg = bank[k, :h].copy()
    known = float(scenario["realized_background_m3_s"][k])

    if (
        not np.isfinite(bg).all()
        or np.any(bg < 0)
        or not np.isclose(bg[0], known, rtol=0, atol=1e-8)
    ):
        raise ValueError("Invalid background forecast")

    schedule = np.asarray(problem.ontario_executable_release_m3_s, dtype=float).copy()

    if h > 4:
        provisional = np.clip(
            problem.net_inflow_m3_s, problem.release_minimum_m3_s, problem.release_maximum_m3_s
        )

        nominal_arrival = (
            problem.routing_matrix @ provisional + problem.in_transit_contribution_m3_s
        )

        room = np.asarray(problem.downstream_capacity_m3_s) - bg - nominal_arrival

        schedule[4:] = np.maximum(
            0.0,
            np.minimum(
                float(scenario["tail_target_m3_s"]), room[4:] - float(scenario["tail_reserve_m3_s"])
            ),
        )

    # IMPORTANT: outside the if h > 4 block.
    storage_upper = np.array(problem.storage_maximum_m3, dtype=float, copy=True)

    storage_upper[1] -= 400.0 * problem.duration_seconds[0]

    return replace(
        problem,
        other_downstream_m3_s=bg,
        ontario_executable_release_m3_s=schedule,
        storage_maximum_m3=storage_upper,
    )

"""Fourth-lead SLON Galerkin MPC with selective spectral stabilization.
Train on independently simulated pre-year Plan 2014 transitions and current
supplied forecast descriptors. Compare Plan 2014 and VA-MPC from matched states.
The original ridge-regularized solve is unchanged when its condition cap is inactive.
"""

# TODO (nm) review docstring

from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd

from reservoir_control.experiments.va_mpc.controller import VAMPC
from reservoir_control.experiments.va_mpc.loslr.terminal_cost import (
    TerminalCost,
    context,
    fold,
    native_data,
)
from reservoir_control.experiments.va_mpc.loslr.utils import (
    cached_action,
    cached_state,
    information,
)

# Original code
from reservoir_control.systems.loslr.data import forcing_from_row, load_inputs
from reservoir_control.systems.loslr.model import OntarioModel
from reservoir_control.systems.loslr.native import NativeReference, sha256
from reservoir_control.systems.loslr.operator import ONTARIO_COST_COMPONENTS


# TODO clean this up
def native_row(t, st, d, realized, res, costs, cost):
    row = native_data(t, st, realized, res)
    row.update(
        year=t.year,
        quarter_month=t.period,
        decision_index=t.index,
        ontario_start_m=st.level_m,
        ontario_end_m=res.state.level_m,
        previous_release_m3_s=st.previous_release_m3_s,
        previous_ice=st.previous_ice,
        september_level_m=st.september_level_m,
        september_release_m3_s=st.september_release_m3_s,
        initial_mean_level_history=json.dumps(st.mean_level_history_m) if t.period == 1 else "",
        release_m3_s=res.metrics["executed_release_m3_s"],
        release_change_m3_s=abs(res.metrics["executed_release_m3_s"] - st.previous_release_m3_s),
        pointe_claire_m=res.metrics["pointe_claire_level_m"],
        flow_regime=res.info["flow_regime"],
        realized_weighted_cost=cost,
        **dict(zip(ONTARIO_COST_COMPONENTS, costs)),
        forecast_nts_m3_s=d.forecast.nts_m3_s[0],
        forecast_slon_m3_s=d.forecast.slon_m3_s,
        forecast_annual_nts_m3_s=d.forecast.annual_nts_m3_s,
        realized_nts_m3_s=float(realized.ontNTS),
        realized_slon_m3_s=float(realized.stlouisontOut),
        **context(d),
    )
    for i, v in enumerate(d.forecast.nts_m3_s, 1):
        row[f"forecast_nts_qm{i}_m3_s"] = v
    for i, v in enumerate(d.forecast.slon_leads_m3_s, 1):
        row[f"forecast_slon_qm{i}_m3_s"] = v
    return row


def compare(reference, baseline_frame, years):
    model = OntarioModel(reference)

    frame = load_inputs(reference)
    frame = (
        frame.set_index(["Year", "QM"])
        .loc[pd.MultiIndex.from_frame(baseline_frame[["Year", "QM"]])]
        .reset_index()
    )

    baseline_index = 48
    baseline_state = cached_state(baseline_frame, baseline_index)

    plan2014_c_T = TerminalCost()
    records = []
    years = sorted(set(years))

    while baseline_index < len(frame):
        decision, time = information(frame, baseline_index, baseline_state)

        if time.year > years[-1]:
            break

        # Branch into MPC from the current Plan 2014 state
        if time.year in years and time.period == 1:
            mpc_state, mpc_index = baseline_state, baseline_index
            if mpc_index + 48 > len(frame):
                raise ValueError("Incomplete evaluation year")
            mpc_c_T = plan2014_c_T
            controller = VAMPC(model, mpc_c_T, fallback_on_failure=True)

            # Evaluate MPC independently for one year
            for _ in range(48):
                decision, time = information(frame, mpc_index, mpc_state)
                state = mpc_state
                realized = frame.iloc[mpc_index]

                fit = mpc_c_T.fit(time.index) #TODO review this
                theta, cond, raw_cond = fit
                c = context(decision)

                started = perf_counter()
                plan = controller.plan(state, decision, time)

                if len(plan.actions) != 4 or len(plan.steps) != 4:
                    raise RuntimeError("Wrong horizon")

                row = {
                    "policy": "mpc",
                    "plan_seconds": perf_counter() - started,
                    "plan_feasible": plan.feasible,
                    "predicted_stage_cost": plan.pi_cost,
                    "predicted_pointe_claire_m": plan.steps[0].pointe_claire_m,
                    "terminal_cost": plan.terminal_cost,
                    "value_samples": mpc_c_T.count,
                    "value_condition": cond,
                    "value_raw_condition": raw_cond,
                    "value_effective_condition": min(cond, mpc_c_T.condition_cap),
                    "value_condition_cap": mpc_c_T.condition_cap,
                    "value_full_coefficients": json.dumps(theta.tolist()),
                    "value_coefficients": json.dumps(fold(theta, c).tolist()),
                    "predicted_terminal_level": plan.steps[-1].state.level_m,
                    "predicted_max_excess_m": plan.max_excess_m,
                    **mpc_c_T.coverage(state.level_m, time.period, c),
                }

                result = model.transition(state, plan.actions[0], forcing_from_row(realized), time)
                mpc_state = result.state
                mpc_index += 1
                following = (
                    information(frame, mpc_index, mpc_state) if mpc_index < len(frame) else None
                )

                mpc_c_T = TerminalCost(
                    time,
                    state,
                    decision,
                    realized,
                    result,
                    following=following,
                    previous=mpc_c_T,
                    fit=fit,
                )

                controller.learner = mpc_c_T

                costs, cost, error = mpc_c_T.observation
                row["td_error"] = error

                row.update(native_row(time, state, decision, realized, result, costs, cost))

                row["planned_release_m3_s"] = plan.steps[0].release_m3_s
                row["execution_correction_m3_s"] = row["release_m3_s"] - plan.steps[0].release_m3_s

                row.update(
                    {
                        k: json.dumps(v) if isinstance(v, (dict, list)) else v
                        for k, v in controller.last_audit.items()
                    }
                )

                row["fallback_used"] = bool(controller.last_audit.get("fallback_used", False))

                # Terminal value diagnostics
                theta = fold(theta, c)
                tqm = (time.period - 1 + 4) % 48 + 1
                a = 2 * np.pi * (tqm - 1) / 48.0
                end_h = plan.steps[-1].state.level_m
                linear = theta[1] + theta[5] * np.sin(a) + theta[6] * np.cos(a)

                row.update(
                    value_slope=float(linear + 2 * theta[2] * (end_h - 75.0)),
                    value_curvature=float(2 * theta[2]),
                    preferred_terminal_level_m=(
                        75.0 - linear / (2 * theta[2]) if theta[2] > 0 else np.nan
                    ),
                )

                records.append(row)

        # Replay cached Plan 2014 decisions
        decision, time = information(frame, baseline_index, baseline_state)
        state = baseline_state
        realized = frame.iloc[baseline_index]

        fit = plan2014_c_T.fit(time.index) if time.year in years else None

        result = model.transition(
            state,
            cached_action(reference, state, baseline_frame.iloc[baseline_index], time),
            forcing_from_row(realized),
            time,
        )

        baseline_state = result.state
        baseline_index += 1
        following = (
            information(frame, baseline_index, baseline_state)
            if baseline_index < len(frame)
            else None
        )

        plan2014_c_T = TerminalCost(
            time,
            state,
            decision,
            realized,
            result,
            following=following,
            previous=plan2014_c_T,
            fit=fit,
        )

        # Record only evaluation years
        if time.year in years:
            costs, cost, error = plan2014_c_T.observation

            row = {"policy": "rule_curve", "td_error": error}
            row.update(native_row(time, state, decision, realized, result, costs, cost))
            records.append(row)

    return pd.DataFrame(records)


def summarize(frame):
    result = {}
    for (year, policy), rows in frame.groupby(["year", "policy"]):
        metrics = {"periods": len(rows)}
        for name, cap in (("ontario_end_m", 75.5), ("pointe_claire_m", 22.1)):
            excess = (rows[name] - cap).clip(lower=0)
            metrics[name] = {
                "peak_m": float(rows[name].max()),
                "periods_above": int((excess > 1e-9).sum()),
                "excess_m_periods": float(excess.sum()),
            }
        metrics["mean_release_m3_s"] = float(rows.release_m3_s.mean())
        metrics["mean_abs_release_change_m3_s"] = float(rows.release_change_m3_s.mean())
        metrics["ontario_end_of_year_m"] = float(rows.ontario_end_m.iloc[-1])
        metrics["nts_forecast_mae_m3_s"] = float(
            (rows.forecast_nts_m3_s - rows.realized_nts_m3_s).abs().mean()
        )
        metrics["slon_forecast_mae_m3_s"] = float(
            (rows.forecast_slon_m3_s - rows.realized_slon_m3_s).abs().mean()
        )
        if policy == "mpc":
            metrics["mean_terminal_cost"] = float(rows.terminal_cost.mean())
            metrics["plans_without_feasible_candidate"] = int(
                (~rows.plan_feasible.astype(bool)).sum()
            )
            metrics["median_plan_seconds"] = float(rows.plan_seconds.median())
            metrics["max_predicted_excess_m"] = float(rows.predicted_max_excess_m.max())
            metrics["pointe_claire_forecast_mae_m"] = float(
                (rows.predicted_pointe_claire_m - rows.pointe_claire_m).abs().mean()
            )
        if "realized_weighted_cost" in rows:
            metrics["realized_weighted_cost"] = float(rows.realized_weighted_cost.sum())
        result.setdefault(str(year), {})[policy] = metrics
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkout", type=Path)
    parser.add_argument("--years", type=int, nargs="+", default=[2017, 2019])
    args = parser.parse_args()
    years = sorted(set(args.years))
    if any(not 1902 <= year <= 2020 for year in years):
        parser.error("Years must be in 1902–2020 (requires historical training)")
    if args.output.exists() and any(args.output.iterdir()):
        raise FileExistsError(args.output)

    reference = NativeReference(args.checkout)
    frame = pd.read_pickle(Path(__file__).resolve().parent / "loslr" / "output.pkl")
    rows = compare(reference, frame, years)

    args.output.mkdir(parents=True, exist_ok=True)
    trace = args.output / "comparison.csv"
    rows.to_csv(trace, index=False)
    summary = {
        "horizon_quarter_months": 4,
        "initialization": "Both controllers start each year from the continuous causal rule-curve state",
        "terminal_value": "online_galerkin_lstd",
        "terminal_covariates": "Annual NTS and fourth-lead SLON forecast",
        "upstream": reference.provenance(),
        "trace_sha256": sha256(trace),
        "implementation_sha256": {
            str(path): sha256(path)
            for path in (
                Path(__file__).resolve(),
                Path(inspect.getfile(VAMPC)).resolve(),
                Path(inspect.getfile(TerminalCost)).resolve(),
                Path(inspect.getfile(OntarioModel)).resolve(),
                Path(inspect.getfile(information)).resolve(),
            )
        },
        "results": summarize(rows),
    }

    (args.output / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")

    sys.stdout.write(json.dumps(summary["results"], indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()

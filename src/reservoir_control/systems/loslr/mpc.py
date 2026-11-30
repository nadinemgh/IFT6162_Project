import argparse
import json
import sys
from copy import copy
from pathlib import Path
from time import perf_counter

import pandas as pd
import numpy as np

from reservoir_control.controllers.mpc.receding_horizon import RecedingHorizonShooting
from reservoir_control.systems.loslr.causal import CausalOntarioSession
from reservoir_control.systems.loslr.data import load_inputs
from reservoir_control.systems.loslr.model import OntarioModel, Plan2014
from reservoir_control.systems.loslr.native import NativeReference, sha256
from reservoir_control.systems.loslr.planning import MPCSettings, OntarioPlanningAdapter, PI_WEIGHTS
from reservoir_control.systems.loslr.operator import ontario_stage_costs
from reservoir_control.systems.loslr.terminal_value import OnlineGalerkinValue


def summarize(frame, settings):
    result = {}
    for (year, policy), rows in frame.groupby(["year", "policy"]):
        metrics = {"periods": len(rows)}
        for name, cap in (
            ("ontario_end_m", settings.ontario_max_m),
            ("pointe_claire_m", settings.pointe_claire_max_m),
        ):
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
            metrics["mean_tracking_cost"] = float(rows.tracking_cost.mean())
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


def observe_value(learner, time, level, realized, result):
    # Use actual executed flow and native routing, never forecast PI values.
    data = {
        **realized.to_dict(),
        **result.info["native_routing"],
        "Year": time.year,
        "QM": time.period,
        "Month": (time.period - 1) // 4 + 1,
        "ontLevelBOQ": level,
        "ontLevelEOQ": result.metrics["ontario_level_end_m"],
        "ontLevelMOQ": result.state.mean_level_history_m[-1],
        "ontLevel": result.metrics["ontario_level_mean_m"],
        "ontFlow": result.metrics["executed_release_m3_s"] / 10,
        "flowRegime": result.info["flow_regime"],
    }
    costs = ontario_stage_costs({k: np.asarray([v]) for k, v in data.items()})
    cost = float(costs[0] @ PI_WEIGHTS)
    learner.observe(time, level, cost, result.state.level_m)
    return cost


def compare(reference, frame, years, settings, *, adaptive_terminal=False, gamma=0.98):
    model = OntarioModel(reference)
    baseline = CausalOntarioSession(model, frame)
    rule = Plan2014(reference)
    adapter = OntarioPlanningAdapter(model, settings)
    controller = RecedingHorizonShooting(adapter)
    baseline_value = OnlineGalerkinValue(gamma) if adaptive_terminal else None
    records = []

    for year in years:
        while baseline.information()[1].year < year:
            decision, time = baseline.information()
            level = baseline.state.level_m
            realized = frame.iloc[baseline.index]
            result = baseline.step(rule.action(baseline.state, decision.forecast, time))
            if baseline_value is not None:
                observe_value(baseline_value, time, level, realized, result)

        # The input frame is read-only. Each branch advances its own state and index.
        mpc = copy(baseline)
        # Clone BEFORE advancing either branch: no future baseline leakage.
        mpc_value = baseline_value.clone() if baseline_value is not None else None
        adapter.value_learner = mpc_value
        print(year, list(baseline.state.mean_level_history_m))
        print(
            year,
            baseline.state.level_m,
            baseline.state.previous_release_m3_s,
            baseline.state.previous_ice,
        )
        for policy, session in (("rule_curve", baseline), ("mpc", mpc)):
            for _ in range(
                48
            ):  # TODO : why hardcode the simulation length ? what if I want to simulate for 2 years ?
                decision, time = session.information()
                previous_release = session.state.previous_release_m3_s
                row = {
                    "year": time.year,
                    "quarter_month": time.period,
                    "policy": policy,
                    "ontario_start_m": session.state.level_m,
                    "previous_release_m3_s": previous_release,
                    "previous_ice": session.state.previous_ice,
                    "initial_mean_level_history": (
                        json.dumps(session.state.mean_level_history_m) if time.period == 1 else ""
                    ),
                }
                if policy == "mpc":
                    if mpc_value is not None:
                        snapshot = mpc_value.snapshot(time)
                        row.update(
                            value_samples=snapshot.count,
                            value_condition=snapshot.condition,
                            value_last_index=snapshot.last_index,
                            value_coefficients=json.dumps(snapshot.coefficients.tolist()),
                        )
                    started = perf_counter()
                    plan = controller.plan(session.state, decision, time)
                    row.update(
                        plan_seconds=perf_counter() - started,
                        plan_feasible=plan.feasible,
                        predicted_max_excess_m=plan.max_excess_m,
                        predicted_pointe_claire_m=plan.steps[0].pointe_claire_m,
                    )
                    row.update(tracking_cost=plan.tracking_cost, terminal_cost=plan.terminal_cost)
                    excesses = []
                    for lead, step in enumerate(plan.steps, start=1):
                        upstream_margin = settings.ontario_max_m - step.state.level_m
                        downstream_margin = settings.pointe_claire_max_m - step.pointe_claire_m
                        row[f"ontario_margin_qm{lead}_m"] = upstream_margin
                        row[f"pointe_claire_margin_qm{lead}_m"] = downstream_margin
                        excesses.extend((max(0.0, -upstream_margin), max(0.0, -downstream_margin)))
                    if plan.feasible != (max(excesses) <= 1e-9):
                        raise RuntimeError("Plan feasibility disagrees with forecast stage margins")
                    action = plan.actions[0]
                    adjustments = tuple(a.adjustment_native for a in plan.actions)

                    row["adjustment_requested"] = adjustments[0]
                else:
                    action = rule.action(session.state, decision.forecast, time)
                # realized = frame.iloc[session.index]
                # result = session.step(action)
                # release = result.metrics["executed_release_m3_s"]
                realized = frame.iloc[session.index]
                planned_release = (
                    float(
                        model.release_limits(session.state, action, time, decision=decision)[
                            "ontFlow"
                        ]
                    )
                    * 10
                )
                result = session.step(action)
                learner = mpc_value if policy == "mpc" else baseline_value
                if learner is not None:
                    row["realized_weighted_cost"] = observe_value(
                        learner, time, row["ontario_start_m"], realized, result
                    )
                release = result.metrics["executed_release_m3_s"]
                row["planned_release_m3_s"] = planned_release
                row["execution_correction_m3_s"] = release - planned_release

                if policy == "mpc":
                    row["planned_release_m3_s"] = plan.steps[0].release_m3_s
                    row["execution_correction_m3_s"] = release - plan.steps[0].release_m3_s
                row.update(
                    ontario_end_m=result.state.level_m,
                    pointe_claire_m=result.metrics["pointe_claire_level_m"],
                    request_m3_s=action.m3_s,
                    release_m3_s=release,
                    release_change_m3_s=abs(release - previous_release),
                    flow_regime=result.info["flow_regime"],
                    forecast_nts_m3_s=decision.forecast.nts_m3_s[0],
                    forecast_slon_m3_s=decision.forecast.slon_m3_s,
                    realized_nts_m3_s=float(realized.ontNTS),
                    realized_slon_m3_s=float(realized.stlouisontOut),
                )
                row.update(
                    {
                        **realized.to_dict(),
                        **result.info["native_routing"],
                        "ontLevelBOQ": row["ontario_start_m"],
                        "ontLevelEOQ": result.metrics["ontario_level_end_m"],
                        "ontLevelMOQ": result.state.mean_level_history_m[-1],
                        "ontLevel": result.metrics["ontario_level_mean_m"],
                        "ontFlow": release / 10,
                        "flowRegime": result.info["flow_regime"],
                    }
                )
                records.append(row)
    return pd.DataFrame(records)


def main():
    parser = argparse.ArgumentParser(
        description="Compare Ontario MPC and the causal rule curve on matched historical years."
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkout", type=Path)
    parser.add_argument("--years", type=int, nargs="+", default=[1995, 2017, 2019])
    parser.add_argument("--adaptive-terminal", action="store_true")
    parser.add_argument("--value-gamma", type=float, default=0.98)
    args = parser.parse_args()
    years = sorted(set(args.years))
    if any(not 1901 <= year <= 2020 for year in years):
        parser.error("Years must be in 1901–2020")
    if args.output.exists() and any(args.output.iterdir()):
        raise FileExistsError(args.output)
    reference = NativeReference(args.checkout)
    settings = MPCSettings()
    rows = compare(
        reference,
        load_inputs(reference),
        years,
        settings,
        adaptive_terminal=args.adaptive_terminal,
        gamma=args.value_gamma,
    )
    args.output.mkdir(parents=True, exist_ok=True)
    trace = args.output / "comparison.csv"
    rows.to_csv(trace, index=False)
    summary = {
        "study_settings": vars(settings),
        "horizon_quarter_months": 4,
        "terminal_value": "online_galerkin_lstd"
        if args.adaptive_terminal
        else "rule_curve_tracking",
        "value_gamma": args.value_gamma if args.adaptive_terminal else None,
        "forecast": "Shared past-only persistence and trailing annual mean",
        "initialization": "Both controllers start each year from the continuous causal rule-curve state",
        "upstream": reference.provenance(),
        "trace_sha256": sha256(trace),
        "implementation_sha256": {
            name: sha256(Path(__file__).with_name(name))
            for name in (
                "mpc.py",
                "terminal_value.py",
                "differentiable_objective.py",
                "planning.py",
                "model.py",
                "causal.py",
                "adapter.py",
                "data.py",
                "native.py",
            )
        }
        | {
            "controllers/mpc/receding_horizon.py": sha256(
                Path(__file__).parents[2] / "controllers/mpc/receding_horizon.py"
            )
        },
        "results": summarize(rows, settings),
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
    sys.stdout.write(json.dumps(summary["results"], indent=2, allow_nan=False) + "\n")


# if __name__ == "__main__":
#     main()

main()

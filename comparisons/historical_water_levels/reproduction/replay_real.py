"""Replay recorded quarter-month releases with matched physics and an exact-release sensitivity."""

import argparse
import logging

import numpy as np
import pandas as pd
from core.mechanism.base import MDPState
from physical_data import YEARS, read_historical, score
from prepare_engine import CARILLON, HISTORY, ORIGINAL, RUN

from reservoir_control.experiments.coupled_cases import annual_cases
from reservoir_control.experiments.coupled_forecast import forecast_forcing, native_step
from reservoir_control.experiments.coupled_planning import CoupledPlanner
from reservoir_control.experiments.coupled_transition import advance_ontario, score_ontario
from reservoir_control.experiments.final_coupled_env import HardCoupledEnv
from reservoir_control.study_config import COUPLED_CONFIG, load_follower_config, load_settings
from reservoir_control.systems.loslr.coupled import (
    f_limit_target,
    load_protocol,
    operating_cost,
    start_states,
)
from reservoir_control.systems.loslr.data import load_inputs
from reservoir_control.systems.loslr.model import OntarioModel
from reservoir_control.systems.loslr.native import native_reference
from reservoir_control.systems.loslr.physics import FLOW_SCALE
from reservoir_control.systems.loslr.simulator import LoslrEnv
from reservoir_control.systems.ottawa.carillon import monthly_record

TOLERANCE = 1e-5
BOUNDED = "real_model"
EXACT = "real_exact"


class OneRequestPlanner(CoupledPlanner):
    """Offer exactly today's real request to the normal physical projection and Ottawa solver."""

    def _schedules(
        self, context, problem, neutral, profiles=False, wider=False, *, first_offsets=()
    ):
        """Hold today's request over the four leads and preserve the production fifth-lead anchor."""
        return super()._schedules(context, problem, neutral, first_offsets=(0.0,))


class RecordedReleaseEnv(HardCoupledEnv):
    """Keep the benchmark's transitions, Ottawa recovery, spill handling and costs."""

    def neutral_request(self):
        """Read only the current recorded release when replacing Lake Ontario's decision."""
        return float(self.case["recorded_release"][self.context[0]])

    def plan(self, arm, requested, neutral, candidate_audit=None, rejections=None):
        """Use the same Ottawa problem and acceptance checks with a single Lake Ontario request."""
        planner = OneRequestPlanner(self.case, self.costs, self.tolerance, self.recovery_mode)
        return planner.plan(self.context, arm, requested, neutral, guard_next=self.guard_next)


def bounded_trace(case, model, costs):
    """Apply recorded requests through the complete planning and execution physical checks."""
    env = RecordedReleaseEnv(
        model, [case], costs, native_costs=True, recovery_mode="peak_protected"
    )
    env.reset(options={"case": 0})
    for k, requested in enumerate(case["recorded_release"]):
        _, problem, level, previous, ice, mechanism = env.context
        non_ontario = (
            problem.other_downstream_m3_s[0]
            + problem.lake_share * problem.in_transit_contribution_m3_s[0]
        )
        issued = forecast_forcing([case["rows"][k]], 0, non_ontario)
        _, _, forecast_regime = native_step(
            issued, issued["ontNTS_QM1"], requested / FLOW_SCALE, (level, previous, ice), mechanism
        )
        _, _, done, _, row = env.apply("rule_curve")
        if row["status"] != "executed" or done != (k == 47):
            raise ValueError(f"{case['year']} quarter-month {k + 1}: {row['status']}")
        announced, applied = row["ontario_announced_m3_s"], row["ontario_applied_m3_s"]
        issue_clipped = requested - announced > TOLERANCE
        execution_clipped = announced - applied > TOLERANCE
        if min(requested - announced, announced - applied) < -TOLERANCE:
            raise ArithmeticError("The upper physical limit increased a release")
        reasons = ([forecast_regime] if issue_clipped else []) + (
            [row["ontario_limit_regime"]] if execution_clipped else []
        )
        if any(reason not in ("I", "MH") for reason in reasons):
            raise ArithmeticError(
                f"Unexplained intervention in {case['year']} quarter-month {k + 1}"
            )
        plan = env.plans[-1]
        row.update(
            arm=BOUNDED,
            seed=-1,
            recorded_release_m3_s=requested,
            issue_cut_m3_s=max(0, requested - announced),
            execution_cut_m3_s=max(0, announced - applied),
            cut_m3_s=max(0, requested - applied),
            cut_regime="+".join(dict.fromkeys(reasons)) or "none",
            follower_stationarity=plan["residuals"]["normalized_stationarity"],
            follower_complementarity=plan["residuals"]["normalized_complementarity"],
        )
    return pd.DataFrame(env.records)


def prescribed_trace(case, costs, ottawa, releases):
    """Force specified releases through the native lake balance, reach routing and impact models."""
    initial = case["start"]
    env = LoslrEnv(
        world=None,
        mechanism_id=None,
        agents_cfg_dict={},
        horizon=48,
        stage_init=initial.level_m,
        action_mode="flow",
    )
    mdp = env.reset(MDPState())
    previous = initial.previous_release_m3_s
    records = []
    for k, (requested, follower) in enumerate(
        zip(releases, ottawa.itertuples(index=False), strict=True)
    ):
        # The native transition tests float equality after converting to and from tens of m³/s.
        delivered = (float(requested) / FLOW_SCALE) * FLOW_SCALE
        start = float(mdp.state["ontLevelBOQ"][k])
        other = follower.background_m3_s + follower.ottawa_lake_arrival_m3_s
        forcing = dict(
            case["rows"][k],
            stlouisontOut=other,
            slonFlow_QM1=follower.forecast_background_m3_s + follower.ottawa_lake_arrival_m3_s,
        )
        mdp, applied, routed, end, residual = advance_ontario(
            env, mdp, forcing, delivered, delivered + other, TOLERANCE
        )
        pc = float(mdp.state["ptclaireLevel"][k + 1])
        cost, parts = operating_cost(start, end, pc, applied, previous, costs, terminal=k == 47)
        record = dict(
            arm=EXACT,
            seed=-1,
            year=case["year"],
            period=k + 1,
            status="executed",
            recorded_release_m3_s=requested,
            ontario_applied_m3_s=applied,
            ontario_start_m=start,
            ontario_end_m=end,
            pointe_claire_m=pc,
            downstream_target_m=f_limit_target(start),
            ontario_previous_release_m3_s=previous,
            ontario_level_balance_residual_m=residual,
            st_louis_flow_m3_s=routed,
            background_m3_s=follower.background_m3_s,
            ottawa_lake_arrival_m3_s=follower.ottawa_lake_arrival_m3_s,
            cost=cost,
            **parts,
        )
        for name in (
            "ottawa_executed_release_m3_s",
            "ottawa_start_storage_m3",
            "ottawa_end_storage_m3",
            "ottawa_start_transit_m3",
            "ottawa_end_transit_m3",
            "ottawa_system_balance_residual_m3",
        ):
            record[name] = getattr(follower, name)
        record.update(score_ontario(mdp, forcing, applied / FLOW_SCALE, start, end))
        records.append(record)
        previous = applied
    np.testing.assert_allclose(
        [row["ontario_applied_m3_s"] for row in records], releases, rtol=0, atol=1e-10
    )
    return pd.DataFrame(records)


def main():
    """Run all requested calendar years and save the trajectories with a baseline positive control."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--years", nargs="+", type=int, default=list(YEARS))
    parser.add_argument("--folder", default="real")
    args = parser.parse_args()
    destination = RUN / args.folder
    destination.mkdir(exist_ok=True)
    protocol = load_protocol()
    design = load_settings(COUPLED_CONFIG, "annual")
    costs = {**protocol, "incomplete_penalty": design["incomplete_penalty"]}
    if (
        design["annual_downstream_capacity_m3_s"] is not None
        or design["lake_ontario_limit_mode"] != "onlyPhysicalLimits"
    ):
        raise ValueError(
            "This matched replay requires the production uncapped Carillon configuration"
        )
    history = read_historical(HISTORY, protocol)
    reference = native_reference()
    model, frame = OntarioModel(reference), load_inputs(reference)
    states = start_states(model, frame, args.years)
    cases = annual_cases(
        frame, states, args.years, load_follower_config(), design, monthly_record(CARILLON)
    )
    baseline = pd.concat(
        [
            pd.read_csv(ORIGINAL / "evaluation" / cohort / "trajectories.csv")
            for cohort in ("events", "reserved")
        ]
    ).query("arm == 'rule_curve'")
    check = [
        "ontario_start_m",
        "ontario_end_m",
        "pointe_claire_m",
        "cost",
        "upstream_coastal",
        "downstream_coastal",
        "negative_energy_value",
        "recreational_boating",
    ]
    output, controls = [], []
    for case in cases:
        year = case["year"]
        source = history.loc[history.year == year].sort_values("period")
        case["recorded_release"] = source.ontario_applied_m3_s.to_numpy()
        limited = bounded_trace(case, model, costs)
        original = baseline.loc[baseline.year == year].sort_values("period").reset_index(drop=True)
        for column in [
            "ottawa_executed_release_m3_s",
            "ottawa_lake_arrival_m3_s",
            "background_m3_s",
            "ottawa_forecast_inflow_m3_s",
            "ottawa_end_storage_m3",
            "ottawa_end_transit_m3",
        ]:
            np.testing.assert_allclose(
                limited[column],
                original[column],
                rtol=0,
                atol=0.01 if column.endswith("_m3") else 1e-5,
            )
        exact = prescribed_trace(case, costs, limited, case["recorded_release"])
        control = prescribed_trace(case, costs, limited, original.ontario_applied_m3_s)
        np.testing.assert_allclose(control[check], original[check], rtol=1e-12, atol=1e-7)
        controls.append({"year": year, **(control[check] - original[check]).abs().max().to_dict()})
        result = pd.concat([limited, exact], ignore_index=True)
        result["hydropower_value"] = -result.negative_energy_value
        result = score(result, costs).merge(
            source[["period", "start"]], on="period", validate="many_to_one"
        )
        output.append(result)
        logging.info(
            "%d completed, %d clipped, bounded %.5f, exact %.5f",
            year,
            (limited.cut_m3_s > TOLERANCE).sum(),
            limited.cost.sum(),
            exact.cost.sum(),
        )
    pd.concat(output, ignore_index=True).to_csv(destination / "trajectories.csv", index=False)
    pd.DataFrame(controls).to_csv(destination / "positive_control_errors.csv", index=False)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()

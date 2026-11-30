import argparse
from copy import copy
from pathlib import Path

import pandas as pd

from reservoir_control.controllers.mpc.receding_horizon import RecedingHorizonShooting
from reservoir_control.systems.loslr.causal import CausalOntarioSession
from reservoir_control.systems.loslr.data import load_inputs
from reservoir_control.systems.loslr.model import OntarioModel, Plan2014
from reservoir_control.systems.loslr.native import NativeReference
from reservoir_control.systems.loslr.planning import MPCSettings, OntarioPlanningAdapter


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--years", nargs="+", type=int, required=True)
    parser.add_argument("--mode", choices=["baseline", "closed-loop"], default="baseline")
    args = parser.parse_args()

    reference = NativeReference(None)
    frame = load_inputs(reference)

    model = OntarioModel(reference)
    rule = Plan2014(reference)
    settings = MPCSettings()

    baseline = CausalOntarioSession(model, frame)
    controller = RecedingHorizonShooting(OntarioPlanningAdapter(model, settings))

    output = Path("results/debug")
    output.mkdir(parents=True, exist_ok=True)

    for year in sorted(set(args.years)):
        while baseline.information()[1].year < year:
            decision, time = baseline.information()
            baseline.step(rule.action(baseline.state, decision.forecast, time))

        session = copy(baseline)
        records = []

        for _ in range(48):
            decision, time = session.information()

            rule_action = rule.action(session.state, decision.forecast, time)

            try:
                plan = controller.plan(session.state, decision, time)

                success = True
                error = ""

                action = plan.actions[0] if args.mode == "closed-loop" else rule_action

            except (RuntimeError, AssertionError) as exc:
                success = False
                error = str(exc)
                action = rule_action

            records.append(
                {
                    "year": time.year,
                    "qm": time.period,
                    "success": success,
                    "error": error,
                    "level": session.state.level_m,
                    "previous_release": session.state.previous_release_m3_s,
                    "mode": args.mode,
                }
            )

            print(
                f"{time.year} QM{time.period:02d} {'PASS' if success else 'FAIL'} {error}",
                flush=True,
            )

            session.step(action)

            pd.DataFrame(records).to_csv(output / f"{args.mode}_{year}.csv", index=False)


if __name__ == "__main__":
    main()

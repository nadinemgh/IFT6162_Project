"""Isolate the non–Lake Ontario inflow in the exact-release Pointe-Claire gauge comparison."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from core.mechanism.base import MDPState
from prepare_engine import CARILLON, HISTORY, RUN
from replay_real import EXACT, TOLERANCE

from reservoir_control.evaluation.provenance import digest
from reservoir_control.experiments.coupled_cases import annual_cases
from reservoir_control.experiments.coupled_transition import advance_ontario
from reservoir_control.study_config import COUPLED_CONFIG, load_follower_config, load_settings
from reservoir_control.systems.loslr.coupled import start_states
from reservoir_control.systems.loslr.data import load_inputs
from reservoir_control.systems.loslr.model import OntarioModel
from reservoir_control.systems.loslr.native import INPUT_FILE, native_reference
from reservoir_control.systems.loslr.physics import FLOW_SCALE
from reservoir_control.systems.loslr.simulator import LoslrEnv
from reservoir_control.systems.ottawa.carillon import monthly_record


def replay_levels(case, releases, non_ontario):
    """Run the native flow transition with specified outflows and non-Ontario inflows in m³/s."""
    env = LoslrEnv(
        world=None,
        mechanism_id=None,
        agents_cfg_dict={},
        horizon=48,
        stage_init=case["start"].level_m,
        action_mode="flow",
    )
    state = env.reset(MDPState())
    levels = []
    for forcing, release, other in zip(case["rows"], releases, non_ontario, strict=True):
        # Use the exact-release path's conversion to and from the simulator's tens of m³/s.
        delivered = (float(release) / FLOW_SCALE) * FLOW_SCALE
        state, _, _, lake_end, _ = advance_ontario(
            env, state, {**forcing, "stlouisontOut": other}, delivered, delivered + other, TOLERANCE
        )
        levels.append((lake_end, float(state.state["ptclaireLevel"][state.t])))
    return np.asarray(levels)


def main():
    """Reproduce the chart, change one inflow per period and save paired results and their hashes."""
    years = (2017, 2019)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RUN)
    output_dir = parser.parse_args().output.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    evidence = Path(__file__).resolve().parents[1] / "figures/figure_manifest.json"
    manifest = json.loads(evidence.read_bytes())
    traces = RUN / "shared_limits_check/trajectories.csv"
    assert digest(HISTORY) == manifest["inputs_sha256"]["recorded_quarter_months"]
    assert digest(traces) == manifest["inputs_sha256"]["real_replay"]
    calendar = ["year", "period"]
    gauge = (
        pd.read_csv(HISTORY)
        .rename(
            columns={
                "quarter_month": "period",
                "lake_ontario_release_m3_s": "recorded_release_m3_s",
                "pointe_claire_m": "real_pointe_claire_m",
            }
        )
        .loc[lambda data: data.year.isin(years)]
        .set_index(calendar)
        .sort_index()
    )
    pd.testing.assert_index_equal(
        gauge.index, pd.MultiIndex.from_product([years, range(1, 49)], names=calendar)
    )
    recorded = pd.read_csv(traces)
    exact = recorded.loc[recorded.arm == EXACT].set_index(calendar).loc[gauge.index]
    assert exact.status.eq("executed").all() and exact.start.equals(gauge.start)
    np.testing.assert_allclose(
        exact.ontario_applied_m3_s, gauge.recorded_release_m3_s, rtol=0, atol=1e-9
    )

    native = native_reference()
    frame = load_inputs(native)
    states = start_states(OntarioModel(native), frame, years)
    design = load_settings(COUPLED_CONFIG, "annual")
    cases = annual_cases(
        frame, states, years, load_follower_config(), design, monthly_record(CARILLON)
    )
    results = []
    for case in cases:
        year = case["year"]
        rows = exact.loc[year]
        paired = gauge.loc[
            year, ["start", "days", "recorded_release_m3_s", "real_pointe_claire_m"]
        ].copy()
        archive = case["trajectory"].stlouisontOut.to_numpy()
        np.testing.assert_array_equal(case["trajectory"].QM, paired.index)
        background = rows.background_m3_s.to_numpy()
        arrival = rows.ottawa_lake_arrival_m3_s.to_numpy()
        np.testing.assert_allclose(background, design["background_inflow_share"] * archive)
        np.testing.assert_allclose(
            arrival[1:],
            design["ottawa_lake_share"] * rows.ottawa_executed_release_m3_s.to_numpy()[:-1],
        )
        modeled = background + arrival
        releases = paired.recorded_release_m3_s.to_numpy()
        current = replay_levels(case, releases, modeled)
        restored = replay_levels(case, releases, archive)
        np.testing.assert_allclose(current[:, 1], rows.pointe_claire_m, rtol=0, atol=1e-10)
        np.testing.assert_allclose(current[:, 0], rows.ontario_end_m, rtol=0, atol=1e-9)
        np.testing.assert_array_equal(current[:, 0], restored[:, 0])
        np.testing.assert_allclose(releases + modeled, rows.st_louis_flow_m3_s, rtol=0, atol=1e-8)
        results.append(
            paired.assign(
                year=year,
                ottawa_arrival_m3_s=arrival,
                background_m3_s=background,
                modeled_non_ontario_m3_s=modeled,
                archived_non_ontario_m3_s=archive,
                modeled_pointe_claire_m=current[:, 1],
                archive_pointe_claire_m=restored[:, 1],
            ).reset_index()
        )
    paired = pd.concat(results, ignore_index=True).set_index(calendar)
    errors = pd.DataFrame(
        {
            name: 100 * (paired[column] - paired.real_pointe_claire_m)
            for name, column in (
                ("coupled_model", "modeled_pointe_claire_m"),
                ("historical_inflow", "archive_pointe_claire_m"),
            )
        }
    )
    spring = paired.index.get_level_values("period").isin(range(13, 25))
    output = output_dir / "pointe_claire_inflow_comparison.csv"
    paired.to_csv(output)
    report = {
        "team_revision": manifest["team_revision"],
        "simulator_revision": manifest["simulator_revision"],
        "only_input_changed": "stlouisontOut (m3/s). The archived value replaces the entire modeled Ottawa plus background contribution.",
        "periods_per_year": paired.groupby(level="year").size().to_dict(),
        "mean_absolute_difference_cm": {
            window: subset.abs().groupby(level="year").mean().to_dict("index")
            for window, subset in (("annual", errors), ("april_june", errors[spring]))
        },
        "inputs_sha256": {
            p.name: digest(p)
            for p in [HISTORY, traces, native.root / INPUT_FILE, COUPLED_CONFIG, CARILLON]
        },
        "script_sha256": digest(Path(__file__)),
        "paired_csv_sha256": digest(output),
    }
    (output_dir / "pointe_claire_inflow_check.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()

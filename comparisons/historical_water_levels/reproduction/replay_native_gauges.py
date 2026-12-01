"""Reconstruct the two gauge years with the original simulator and the recorded lake releases."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
from prepare_engine import HISTORY, RUN

from reservoir_control.systems.loslr.data import load_inputs
from reservoir_control.systems.loslr.native import (
    INPUT_FILE,
    UPSTREAM_COMMIT,
    native_reference,
    sha256,
)

YEARS = (2017, 2019)


def release_input(data, t):
    """Read the recorded release for this period in the simulator’s units of ten m³/s."""
    return data["recorded_release_m3_s"][t] / 10


def prescribed_release(flow, _parameters):
    """Supply recorded outflow through the upstream release-function interface."""
    return {"rfFlow": flow, "rfRegime": "real", "pprFlow": np.nan, "rfOutput": np.nan}


def preserve_release(_quarter, _level, flow, _regime, _inputs, _september_rule):
    """Pass the already executed real release through the upstream policy-limit interface."""
    return {"ontFlow": flow, "ontRegime": "real"}


def replay_year(reference, archive, year, gauges):
    """Run native hydraulics, align the lake’s initial level and verify the recorded controls."""
    # The upstream entry point reserves the first 48 rows for initialization.
    inputs = archive.loc[archive.Year.isin([year - 1, year])].reset_index(drop=True).copy()
    active = inputs.Year.eq(year)
    np.testing.assert_array_equal(inputs.loc[active, "QM"], gauges.index)
    inputs["recorded_release_m3_s"] = np.nan
    inputs.loc[active, "recorded_release_m3_s"] = gauges.lake_ontario_release_m3_s.to_numpy()
    upstream = reference.simulation.simulation(
        inputs,
        {},
        release_input,
        prescribed_release,
        "off",
        reference.limits.getPlanLimitsInputs,
        preserve_release,
        reference.routing.getStLawrenceRoutingInputs,
        reference.routing.stLawrenceRouting,
        {},
    )
    simulation = upstream.loc[upstream.Year.eq(year)].set_index("QM")
    release = simulation.ontFlow * 10
    np.testing.assert_allclose(release, gauges.lake_ontario_release_m3_s, rtol=0, atol=1e-9)
    original = archive.loc[archive.Year.eq(year)].set_index("QM")
    for column in ("stlouisontOut", "ptclaireR", "ontNTS"):
        np.testing.assert_array_equal(simulation[column], original[column])
    np.testing.assert_allclose(
        simulation.stlouisFlow * 10, release + original.stlouisontOut, rtol=0, atol=1e-8
    )

    # With prescribed outflow the lake balance is additive. Anchor its native changes once
    # at the measured January level instead of the upstream entry point's fixed 74.55 m.
    january = float(gauges.lake_ontario_start_m.iloc[0])
    offset = january - simulation.ontLevelBOQ.iloc[0]
    end_level = 2 * simulation.ontLevel - simulation.ontLevelBOQ + offset
    changes = (original.ontNTS / 10 - simulation.ontFlow) / 2970
    round_native = reference.utils.round_d
    from_balance = january + np.cumsum([round_native(change, 6) for change in changes])
    np.testing.assert_allclose(end_level, from_balance, rtol=0, atol=1e-10)
    # Pointe-Claire's native stage calculation uses combined flow and same-period roughness.
    from_rating = 16.57 + (original.ptclaireR * (release + original.stlouisontOut) / 604) ** 0.58
    np.testing.assert_array_equal(
        simulation.ptclaireLevel, [round_native(h, 2) for h in from_rating]
    )

    return pd.DataFrame(
        {
            "year": year,
            "period": simulation.index,
            "start": gauges.start.to_numpy(),
            "recorded_release_m3_s": release,
            "lake_ontario_supply_m3_s": original.ontNTS,
            "archived_non_ontario_m3_s": original.stlouisontOut,
            "lake_st_louis_flow_m3_s": simulation.stlouisFlow * 10,
            "pointe_claire_roughness": original.ptclaireR,
            "simulated_lake_ontario_m": [round_native(h, 2) for h in end_level],
            "simulated_pointe_claire_m": simulation.ptclaireLevel,
        }
    ).reset_index(drop=True)


def main():
    """Save native-replay levels, historical inputs and provenance for the local figure."""
    reference = native_reference()
    archive = load_inputs(reference)
    gauges = pd.read_csv(HISTORY).set_index(["year", "quarter_month"]).sort_index()
    results = [replay_year(reference, archive, year, gauges.loc[year]) for year in YEARS]
    levels = pd.concat(results, ignore_index=True)
    target = RUN / "native_gauge_replay"
    target.mkdir(exist_ok=True)
    table = target / "quarter_months.csv"
    levels.to_csv(table, index=False)
    sources = [
        HISTORY,
        reference.root / INPUT_FILE,
        reference.root / "optimizationSimulation.py",
        reference.root / "functions/routing/stlaw.py",
        reference.root / "functions/utils.py",
    ]
    manifest = {
        "simulator_commit": UPSTREAM_COMMIT,
        "entry_point": "optimizationSimulation.simulation",
        "controls": "Recorded quarter-month Lake Ontario outflow delivered exactly.",
        "lake_st_louis_inflow": "Recorded Lake Ontario release plus the complete native stlouisontOut input.",
        "pointe_claire_roughness": "Native ptclaireR from the same quarter-month.",
        "lake_ontario_initialization": "Native lake-level changes anchored once at each measured January 1 level, before centimetre rounding.",
        "january_lake_ontario_m": {
            year: float(gauges.loc[(year, 1), "lake_ontario_start_m"]) for year in YEARS
        },
        "periods_per_year": levels.groupby("year").size().to_dict(),
        "pandas_version": pd.__version__,
        "inputs_sha256": {path.name: sha256(path) for path in sources},
        "script_sha256": sha256(Path(__file__)),
        "quarter_months_sha256": sha256(table),
    }
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

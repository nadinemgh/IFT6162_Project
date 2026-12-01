"""Verify closed-loop peak experiments and export the two public JSON files."""

# ruff: noqa: PLC0415
# Simulator imports must resolve to the checkout selected on the command line.
import argparse
import gzip
import json
import logging
import math
import sys
import tempfile
from pathlib import Path

from export_replay import POLICIES, SERIES, START, YEARS, checked_case, read_csv, replay_inputs
from simulate_peaks import WEBSITE, digest, verify_source
from spring_profiles import LEVELS, QUARTERS, QUARTERS_PER_INPUT, annual_change, profiles


def reference_curves(baselines):
    """Publish the synthetic Ottawa reference for the absolute inflow chart."""
    return {
        year: {
            "ottawa_m3_s": [float(r["ottawa_net_inflow_m3_s"]) for r in records["plan2014"][12:24]]
        }
        for year, records in baselines.items()
    }


def flow_ceiling(row):
    """Return the tighter of the case capacity and the selected plan's downstream cap."""
    case = float(row["capacity_m3_s"])
    follower = float(row["follower_capacity_m3_s"])
    if not (math.isfinite(case) and math.isfinite(follower)):
        raise ValueError("Nonfinite downstream ceiling")
    return min(case, follower)


def check_period(row, previous, original, changes, i, config, roughness, round_d, tier):
    """Check the issued information, executed decision, water balances and applicable limits."""

    def value(key):
        """Read one finite number from the saved decision."""
        number = float(row[key])
        if not math.isfinite(number):
            raise ValueError(f"Nonfinite {key}")
        return number

    def near(actual, expected, tolerance):
        """Check an equality in physical units with an absolute tolerance."""
        if not math.isclose(actual, expected, rel_tol=0, abs_tol=tolerance):
            raise ValueError(f"{row['arm']} QM {i + 1}: {actual} differs from {expected}")

    flow_tolerance = config["acceptance"]["flow_m3_s"]
    storage_tolerance = config["acceptance"]["storage_m3"]
    duration = config["clock"]["duration_seconds"]
    lake, ottawa = changes
    for key, delta in (
        ("ontario_realized_supply_m3_s", lake[i]),
        ("ottawa_net_inflow_m3_s", ottawa[i]),
        ("ontario_forecast_supply_m3_s", lake[i - 1] if i else 0),
        ("ottawa_original_forecast_inflow_m3_s", ottawa[i - 1] if i else 0),
        ("background_m3_s", 0),
        ("capacity_m3_s", 0),
    ):
        near(value(key), float(original[key]) + delta, 1e-8)
    if (
        int(row["quarter_month"]) != i + 1
        or int(row["period"]) != i + 1
        or row["ottawa_status"] != "optimal"
    ):
        raise ValueError("Unexpected decision index or follower status")
    if previous is None:
        if any(row[k] != original[k] for k in START):
            raise ValueError("Different starting conditions")
    else:
        for start, end in (
            ("ontario_start_m", "ontario_end_m"),
            ("ottawa_start_storage_m3", "ottawa_end_storage_m3"),
            ("ontario_previous_release_m3_s", "ontario_applied_m3_s"),
        ):
            near(value(start), float(previous[end]), 1e-8)
        if json.loads(row["ottawa_start_queue_m3"]) != json.loads(previous["ottawa_end_queue_m3"]):
            raise ValueError("Discontinuous routing queue")

    release = value("ontario_applied_m3_s")
    outlet = value("ottawa_executed_release_m3_s")
    near(release, value("ontario_committed_m3_s"), 0)
    near(release, value("ontario_allowed_m3_s"), flow_tolerance)
    near(outlet, value("ottawa_proposed_release_m3_s"), flow_tolerance)
    start = value("ontario_start_m")
    increment = round_d((value("ontario_realized_supply_m3_s") / 10 - release / 10) / 2970, 6)
    near(value("ontario_end_m"), start + increment, 1e-10)
    storage = value("ottawa_end_storage_m3")
    near(
        storage,
        value("ottawa_start_storage_m3") + duration * (value("ottawa_net_inflow_m3_s") - outlet),
        storage_tolerance,
    )
    near(value("ottawa_system_balance_residual_m3"), 0, storage_tolerance)
    arrival = value("ottawa_arrival_m3_s")
    near(arrival, value("ottawa_start_transit_m3") / duration, flow_tolerance)
    near(value("ottawa_end_transit_m3"), outlet * duration, storage_tolerance)
    near(
        sum(json.loads(row["ottawa_end_queue_m3"])),
        value("ottawa_end_transit_m3"),
        storage_tolerance,
    )
    combined = value("st_louis_flow_m3_s")
    near(combined, release + arrival + value("background_m3_s"), flow_tolerance)
    near(value("pointe_claire_m"), round_d(16.57 + (roughness * combined / 604) ** 0.58, 2), 1e-9)
    near(value("downstream_target_m"), tier(start), 0)
    excess = max(0, combined - flow_ceiling(row))
    if excess > flow_tolerance:
        raise ValueError("Downstream flow exceeds the configured tolerance")
    violation = max(
        config["storage_minimum_m3"] - storage, storage - config["storage_maximum_m3"], 0
    )
    near(value("ottawa_storage_violation_m3"), violation, storage_tolerance)
    if (violation > storage_tolerance) != (row["status"] == "realized_storage_violation"):
        raise ValueError("Recorded stop and realized Ottawa storage disagree")
    if (
        not config["release_minimum_m3_s"] - flow_tolerance
        <= outlet
        <= config["release_maximum_m3_s"] + flow_tolerance
    ):
        raise ValueError("Ottawa outlet outside bounds")
    return excess


def checked_trace(rows, summary, original, changes, lake_limit, config, roughness, round_d, tier):
    """Return only checked executed periods, retaining the reason for a stopped run."""
    status = summary["status"]
    if status == "completed":
        checked_case(rows, summary, lake_limit)
        valid = rows
    else:
        if not rows or rows[-1]["status"] != status or len(rows) != int(rows[-1]["period"]):
            raise ValueError("Missing terminal decision in a stopped trace")
        valid = rows[:-1]
    if any(r["status"] != "executed" for r in valid):
        raise ValueError("Gap before the last valid decision")
    first_change = next((i for i in range(48) if changes[0][i] or changes[1][i]), 48)
    largest_excess = 0
    executed = rows if status == "realized_storage_violation" else valid
    if len(executed) != int(summary["executed_periods"]):
        raise ValueError("Executed period count differs from the run summary")
    for i, row in enumerate(executed):
        if i <= first_change:
            for key in ("ontario_committed_m3_s", "ottawa_proposed_release_m3_s"):
                if float(row[key]) != float(original[i][key]):
                    raise ValueError("A decision changed before the edited inflow was observed")
        excess = check_period(
            row,
            executed[i - 1] if i else None,
            original[i],
            changes,
            i,
            config,
            roughness[i],
            round_d,
            tier,
        )
        largest_excess = max(excess, largest_excess)
    trace = {"status": status}
    if status != "completed":
        trace["stop"] = {"quarter": int(rows[-1]["period"])}
    if status == "realized_storage_violation":
        storage = float(rows[-1]["ottawa_end_storage_m3"])
        below = storage < config["storage_minimum_m3"]
        trace["stop"].update(
            side="lower" if below else "upper",
            storage_million_m3=round(storage / 1e6, 4),
            bound_million_m3=config["storage_minimum_m3" if below else "storage_maximum_m3"] / 1e6,
        )
    spring = valid[QUARTERS[0] - 1 : QUARTERS[-1]]
    for field, column in SERIES.items():
        if field == "ottawa_storage_m3":
            trace["ottawa_storage_million_m3"] = [round(float(r[column]) / 1e6, 4) for r in spring]
        else:
            digits = 6 if field == "lake_ontario_level_m" else 2
            trace[field] = [round(float(r[column]), digits) for r in spring]
    trace["lake_st_louis_flow_m3_s"] = [round(float(r["st_louis_flow_m3_s"]), 2) for r in spring]
    trace["combined_ceiling_m3_s"] = [round(flow_ceiling(r), 2) for r in spring]
    trace["lake_ontario_allowance_m3_s"] = [
        round(flow_ceiling(r) - float(r["ottawa_arrival_m3_s"]) - float(r["background_m3_s"]), 2)
        for r in spring
    ]
    return trace, [float(r["ontario_applied_m3_s"]) for r in valid], largest_excess


def policy_runs(path, year, seeds):
    """Read each expected arm once, with its original seed and checksum."""
    hashes = json.loads((path / "checksums.json").read_bytes())
    if any(digest(path / f) != hashes[f] for f in ("runs.csv", "trajectories.csv")):
        raise ValueError(f"Input checksum mismatch in {path}")
    rows = read_csv(path / "trajectories.csv")
    runs = read_csv(path / "runs.csv")
    summaries = {r["arm"]: r for r in runs}
    if (
        len(runs) != len(seeds)
        or summaries.keys() != seeds.keys()
        or any(int(r["year"]) != year or int(r["seed"]) != seeds[r["arm"]] for r in rows + runs)
    ):
        raise ValueError(f"Unexpected policies, seed or year in {path}")
    return rows, summaries, hashes["trajectories.csv"]


def export_year(
    year, source, metadata, original, replay, config, roughness, round_d, tier, ppo_source
):
    """Index the actual run for each peak pair and store duplicate visible traces once."""
    dataset = {**metadata, "year": year, "scenarios": [], "traces": []}
    trace_ids = {}
    audit = []
    lake_profiles = metadata["profiles"]["lake_ontario"]
    ottawa_profiles = metadata["profiles"]["ottawa"]
    for li, lake in enumerate(lake_profiles):
        for oi, ottawa in enumerate(ottawa_profiles):
            path = source / str(year) / f"{li}-{oi}"
            rows, summaries, source_hash = policy_runs(
                path, year, dict.fromkeys(POLICIES.values(), -1)
            )
            scenario = {"profile_ids": [li, oi], "policies": {}, "source_sha256": source_hash}
            policies = POLICIES
            if ppo_source:
                ppo_path = ppo_source / str(year) / f"{li}-{oi}"
                records, summary, ppo_hash = policy_runs(
                    ppo_path, year, {"ppo": metadata["ppo"]["seed"]}
                )
                scenario["ppo_source_sha256"] = ppo_hash
                rows.extend(records)
                summaries.update(summary)
                policies = {**POLICIES, "ppo": "ppo"}
            decisions = {}
            for policy, arm in policies.items():
                selected = [r for r in rows if r["arm"] == arm]
                trace, decisions[policy], excess = checked_trace(
                    selected,
                    summaries[arm],
                    original[policy],
                    (annual_change(lake), annual_change(ottawa)),
                    replay["lake_ontario_limit_m"],
                    config,
                    roughness,
                    round_d,
                    tier,
                )
                if li == oi == 0:
                    reset = checked_case(selected, summaries[arm], replay["lake_ontario_limit_m"])
                    annual = replay["years"][str(year)]["policies"][policy]
                    if any(annual[field] != value for field, value in reset.items()):
                        raise ValueError("Reset differs from the website reference")
                key = json.dumps(trace, allow_nan=False)
                if key not in trace_ids:
                    trace_ids[key] = len(dataset["traces"])
                    dataset["traces"].append(trace)
                scenario["policies"][policy] = trace_ids[key]
                audit.append(
                    {
                        "year": year,
                        "lake_profile": li,
                        "ottawa_profile": oi,
                        "arm": arm,
                        "status": trace["status"],
                        "valid_steps": len(decisions[policy]),
                        "max_cap_excess_m3_s": excess,
                    }
                )
            common = min(map(len, decisions.values()))
            same = [
                a == b
                for a, b in zip(
                    decisions["ordinary"][:common], decisions["anticipating"][:common], strict=True
                )
            ]
            spring = same[QUARTERS[0] - 1 : QUARTERS[-1]]
            scenario.update(spring_steps=len(spring), equal_releases=sum(spring))
            dataset["scenarios"].append(scenario)
    return dataset, audit


def json_bytes(data):
    """Serialize finite numbers with a consistent newline across platforms."""
    return (json.dumps(data, allow_nan=False, separators=(",", ":")) + "\n").encode("utf8")


def write_bytes(path, payload):
    """Replace an output only after the complete payload has been written."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_bytes(payload)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def add_ppo_references(folder, manifest, replay, baselines):
    """Match the PPO training provenance, annual starts, forcing and forecasts to the grid."""
    run = json.loads((folder / "manifest.json").read_bytes())
    for key in manifest:
        if key != "driver_sha256" and run[key] != manifest[key]:
            raise ValueError(f"PPO and the reference grid have different {key}")
    agent = run["ppo"]
    replay["ppo"] = {**agent, "reference_sha256": {}}
    for year in YEARS:
        rows, summaries, checksum = policy_runs(
            folder / str(year) / "0-0", year, {"ppo": agent["seed"]}
        )
        baseline = baselines[year]["plan2014"]
        if replay_inputs(rows) != replay_inputs(baseline):
            raise ValueError(f"Unmatched reference forcing for PPO in {year}")
        result = checked_case(rows, summaries["ppo"], replay["lake_ontario_limit_m"])
        result["releases_different_from_baseline"] = sum(
            float(a["ontario_applied_m3_s"]) != float(b["ontario_applied_m3_s"])
            for a, b in zip(rows, baseline, strict=True)
        )
        replay["years"][str(year)]["policies"]["ppo"] = result
        replay["ppo"]["reference_sha256"][str(year)] = checksum
        baselines[year]["ppo"] = rows
    return agent


def main():
    """Keep raw runs private and export only the checked series plotted in the widget."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("simulator", type=Path)
    parser.add_argument("reference_runs", type=Path)
    parser.add_argument("grid_runs", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--ppo-runs", type=Path, help="Matched PPO runs from simulate_peaks.py")
    parser.add_argument("--replay-output", type=Path, help="Four-policy annual replay JSON")
    args = parser.parse_args()
    if bool(args.ppo_runs) != bool(args.replay_output):
        parser.error("Supply --ppo-runs and --replay-output together")
    simulator = args.simulator.resolve()
    manifest = json.loads((args.grid_runs / "manifest.json").read_bytes())
    replay = json.loads((WEBSITE / "static/replay.json").read_bytes())
    if (
        manifest["revision"] != replay["revision"]
        or manifest["reference_sha256"] != replay["trace_sha256"]
        or manifest["heights_m3_s"] != LEVELS
        or manifest["quarters"] != list(QUARTERS)
        or manifest["quarters_per_input"] != QUARTERS_PER_INPUT
        or manifest["profiles_module_sha256"]
        != digest(Path(__file__).with_name("spring_profiles.py"))
        or manifest["profiles"] != {river: profiles(river) for river in LEVELS}
    ):
        raise ValueError("Wrong simulator or grid definition")
    verify_source(simulator, replay["revision"])
    sys.path.insert(0, str(simulator / "src"))
    from reservoir_control.experiments.final_coupled_study import (
        NativeReference,
        load_follower_config,
        load_inputs,
    )
    from reservoir_control.systems.loslr.coupled import f_limit_target

    native = NativeReference()
    if native.provenance()["files"] != manifest["native_input_sha256"]:
        raise ValueError("Native simulator or inputs differ from grid generation")
    config = load_follower_config()
    frame = load_inputs(native)
    baselines = {year: {} for year in YEARS}
    for policy, arm in POLICIES.items():
        path = args.reference_runs / f"{arm}_events/trajectories.csv"
        if digest(path) != replay["trace_sha256"][policy]:
            raise ValueError(f"Wrong reference for {arm}")
        records = read_csv(path)
        for year in YEARS:
            baselines[year][policy] = [r for r in records if int(r["year"]) == year]
    metadata = {
        "schema": 5 if args.ppo_runs else 4,
        "revision": replay["revision"],
        "native_revision": replay["native_revision"],
        "limits": {
            "shoreline_threshold_m": replay["lake_ontario_limit_m"],
            "ottawa_outlet_min_m3_s": config["release_minimum_m3_s"],
            "ottawa_outlet_max_m3_s": config["release_maximum_m3_s"],
            "ottawa_storage_min_million_m3": config["storage_minimum_m3"] / 1e6,
            "ottawa_storage_max_million_m3": config["storage_maximum_m3"] / 1e6,
        },
        "quarters": list(QUARTERS),
        "quarters_per_input": QUARTERS_PER_INPUT,
        "heights_m3_s": LEVELS,
        "reference_inflows": reference_curves(baselines),
        "profiles": manifest["profiles"],
    }
    if args.ppo_runs:
        metadata["ppo"] = add_ppo_references(args.ppo_runs, manifest, replay, baselines)
    outputs = {}
    audit = []
    for year in YEARS:
        roughness = frame["ptclaireR"].shift()[frame["Year"] == year].tolist()
        dataset, checks = export_year(
            year,
            args.grid_runs,
            metadata,
            baselines[year],
            replay,
            config,
            roughness,
            native.utils.round_d,
            f_limit_target,
            args.ppo_runs,
        )
        outputs[year] = dataset
        audit.extend(checks)
    args.destination.mkdir(parents=True, exist_ok=True)
    verification_dir = args.ppo_runs or args.grid_runs
    readable = verification_dir / "spring-json"
    readable.mkdir(exist_ok=True)
    for year, dataset in outputs.items():
        raw = json_bytes(dataset)
        write_bytes(readable / f"peaks-{year}.json", raw)
        write_bytes(args.destination / f"peaks-{year}.json.gz", gzip.compress(raw, mtime=0))
    receipt = {
        "exporter_sha256": digest(Path(__file__)),
        "profiles_module_sha256": digest(Path(__file__).with_name("spring_profiles.py")),
        "outputs_sha256": {str(y): digest(args.destination / f"peaks-{y}.json.gz") for y in YEARS},
        "json_sha256": {str(y): digest(readable / f"peaks-{y}.json") for y in YEARS},
        "checks": audit,
    }
    if args.replay_output:
        write_bytes(args.replay_output, json_bytes(replay))
        receipt["replay_sha256"] = digest(args.replay_output)
        receipt["ppo"] = metadata["ppo"]
    write_bytes(verification_dir / "spring-verification.json", json_bytes(receipt))
    logging.info(
        "Verified %d trajectories. Largest combined-flow excess: %.3g m3/s.",
        len(audit),
        max(r["max_cap_excess_m3_s"] for r in audit),
    )


if __name__ == "__main__":
    main()

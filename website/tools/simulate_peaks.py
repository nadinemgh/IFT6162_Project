"""Run the two spring inflow controls against the website's pinned simulator."""

# ruff: noqa: PLC0415
# The CLI selects and verifies the simulator checkout before importing its modules.
import argparse
import hashlib
import io
import json
import logging
import os
import pickle
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path

from export_replay import POLICIES, YEARS, check_sources, checked_case, read_csv, replay_inputs
from spring_profiles import LEVELS, QUARTERS, QUARTERS_PER_INPUT, annual_change, profiles

WEBSITE = Path(__file__).resolve().parents[1]
LOG = logging.getLogger(__name__)


def digest(path):
    """Hash the bytes of a stored input or result."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_source(simulator, revision):
    """Check the running Python modules and configs against the named team commit."""
    archive = subprocess.check_output(
        ["git", "-C", WEBSITE.parent, "archive", "--format=zip", revision, "src", "configs"]
    )
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        for item in files.infolist():
            if item.is_dir():
                continue
            actual = (simulator / item.filename).read_bytes().replace(b"\r\n", b"\n")
            if actual != files.read(item).replace(b"\r\n", b"\n"):
                raise ValueError(f"Simulator differs from {revision} at {item.filename}")


def cache_follower_solves():
    """Reuse the pinned pure solver's result for byte-identical inputs within one worker."""
    from reservoir_control.experiments import coupled_planning, fixed_schedule_replay
    from reservoir_control.systems.ottawa.hard_follower import solve_hard_follower

    @lru_cache(maxsize=8192)
    def solve_serialized(key):
        """Run the original feasibility and optimality checks on a new problem."""
        return solve_hard_follower(*pickle.loads(key))

    def solve(problem, tolerance):
        """Key all solver inputs, including tolerances, without rounding any values."""
        return solve_serialized(pickle.dumps((problem, tolerance), protocol=5))

    # These are the two simulator call sites. Both only read the returned decision.
    coupled_planning.solve_hard_follower = solve
    fixed_schedule_replay.solve_hard_follower = solve


@lru_cache(maxsize=1)
def worker_model():
    """Load the verified native simulator once per worker."""
    from reservoir_control.experiments.final_coupled_study import NativeReference, OntarioModel

    return OntarioModel(NativeReference())


@lru_cache(maxsize=1)
def trained_agent(checkpoint):
    """Keep one frozen CPU agent per worker for deterministic evaluation."""
    import torch

    from reservoir_control.controllers.ppo.agent import PPOAgent

    torch.set_num_threads(1)
    return PPOAgent.load(checkpoint)


def run_batch(output, case, base, costs, lake_id, selected_ids, checkpoint=None):
    """Run the requested policies on each exact input pair and keep the private CSVs."""
    from reservoir_control.experiments.coupled_cases import prepared_case
    from reservoir_control.experiments.final_coupled_study import evaluate

    model = worker_model()
    agents = [trained_agent(checkpoint)] if checkpoint else []
    controllers = ["ppo"] if checkpoint else list(POLICIES.values())
    year = case["year"]
    directory = output / str(year)
    directory.mkdir(exist_ok=True)
    ottawa = profiles("ottawa")
    for ottawa_id in selected_ids:
        dest = directory / f"{lake_id}-{ottawa_id}"
        if dest.is_dir():
            hashes = json.loads((dest / "checksums.json").read_bytes())
            if not all(
                digest(dest / file) == hashes[file] for file in ("runs.csv", "trajectories.csv")
            ):
                raise ValueError(f"Saved run has changed in {dest}")
            continue
        change = annual_change(ottawa[ottawa_id])
        inflow = [
            a + b for a, b in zip(case["scenario"]["realized_net_inflow_m3_s"], change, strict=True)
        ]
        if min(inflow) < 0:
            raise ValueError("Ottawa inflow fell below zero")
        edited = prepared_case(
            case["name"],
            year,
            case["trajectory"],
            case["start"],
            base,
            inflow,
            case["scenario"]["downstream_capacity_m3_s"],
            case["design"],
        )
        with tempfile.TemporaryDirectory(dir=directory) as scratch:
            ready = Path(scratch) / "finished"
            ready.mkdir()
            evaluate(
                model,
                [edited],
                costs,
                agents,
                ready,
                recovery_mode="peak_protected",
                controllers=controllers,
            )
            hashes = {file: digest(ready / file) for file in ("runs.csv", "trajectories.csv")}
            (ready / "checksums.json").write_text(json.dumps(hashes), encoding="utf-8")
            ready.rename(dest)
    return year, lake_id


def main():
    """Reproduce both references before dispatching the independent scenario batches."""
    logging.basicConfig(format="%(message)s")
    LOG.setLevel(logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("simulator", type=Path, help="Checkout of the website simulator revision")
    parser.add_argument("reference_runs", type=Path, help="Original three event-run directories")
    parser.add_argument("output", type=Path, help="Private directory for CSVs and the manifest")
    parser.add_argument("--workers", type=int, default=1, help="Number of simultaneous batches")
    parser.add_argument(
        "--ppo-training",
        type=Path,
        help="Run PPO alone using this seed's completed training directory",
    )
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    for name in (
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        os.environ[name] = "1"
    simulator = args.simulator.resolve()
    sys.path.insert(0, str(simulator / "src"))
    from reservoir_control.experiments.final_coupled_study import (
        CONFIG,
        NativeReference,
        OntarioModel,
        annual_cases,
        load_follower_config,
        load_inputs,
        load_protocol,
        load_settings,
        start_states,
    )

    replay = json.loads((WEBSITE / "static/replay.json").read_bytes())
    verify_source(simulator, replay["revision"])
    native = NativeReference()
    plan = json.loads((args.reference_runs / "rule_curve_events/plan.json").read_bytes())
    if native.provenance()["files"] != plan["upstream"]["files"]:
        raise ValueError("Native simulator or historical inputs differ from the reference")
    for policy, arm in POLICIES.items():
        if (
            digest(args.reference_runs / f"{arm}_events/trajectories.csv")
            != replay["trace_sha256"][policy]
        ):
            raise ValueError(f"Wrong reference trajectories for {arm}")
    output = args.output.resolve()
    manifest = {
        "revision": replay["revision"],
        "native_revision": replay["native_revision"],
        "reference_sha256": replay["trace_sha256"],
        "driver_sha256": digest(Path(__file__)),
        "profiles_module_sha256": digest(Path(__file__).with_name("spring_profiles.py")),
        "native_input_sha256": plan["upstream"]["files"],
        "recovery": replay["recovery"],
        "quarters": list(QUARTERS),
        "quarters_per_input": QUARTERS_PER_INPUT,
        "heights_m3_s": LEVELS,
        "profiles": {river: profiles(river) for river in LEVELS},
    }
    checkpoint = None
    if args.ppo_training:
        training = json.loads((args.ppo_training / "plan.json").read_bytes())
        checkpoint = (args.ppo_training / "agent/final.pt").resolve()
        agent = trained_agent(checkpoint)
        check_sources(WEBSITE.parent, replay["revision"], training["sources_sha256"])
        if (
            training["upstream"] != plan["upstream"]
            or training["costs"] != plan["costs"]
            or training["mode"] != "train"
            or training["recovery"] != "original"
            or agent.seed not in training["seeds"]
            or agent.steps != plan["design"]["training_decisions_per_seed"]
        ):
            raise ValueError("PPO checkpoint does not match the reference training protocol")
        manifest["ppo"] = {
            "seed": agent.seed,
            "training_decisions": agent.steps,
            "training_years": training["costs"]["training_years"],
            "checkpoint_sha256": digest(checkpoint),
        }
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "manifest.json"
    if manifest_path.exists() and json.loads(manifest_path.read_bytes()) != manifest:
        raise ValueError("Use a new output directory for a changed experiment")
    if not manifest_path.exists() and any(output.iterdir()):
        raise ValueError("Choose an empty or matching output directory")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    frame = load_inputs(native)
    starts = start_states(OntarioModel(native), frame, YEARS)
    design = load_settings(CONFIG, "annual")
    base = load_follower_config()
    costs = {**load_protocol(), "incomplete_penalty": design["incomplete_penalty"]}
    if costs != plan["costs"]:
        raise ValueError("Controller costs differ from the reference")
    for case in annual_cases(frame, starts, YEARS, base, design):
        year = case["year"]
        run_batch(output, case, base, costs, 0, [0], checkpoint)
        directory = output / str(year) / "0-0"
        rows = read_csv(directory / "trajectories.csv")
        summaries = {r["arm"]: r for r in read_csv(directory / "runs.csv")}
        if checkpoint:
            baseline = read_csv(args.reference_runs / "rule_curve_events/trajectories.csv")
            baseline = [row for row in baseline if int(row["year"]) == year]
            checked_case(rows, summaries["ppo"], replay["lake_ontario_limit_m"])
            if replay_inputs(rows) != replay_inputs(baseline):
                raise ValueError(f"Unmatched PPO reference inputs for {year}")
            LOG.info("Checked PPO against the %s reference forcing.", year)
            continue
        for policy, arm in POLICIES.items():
            reference = replay["years"][str(year)]["policies"][policy]
            result = checked_case(
                [r for r in rows if r["arm"] == arm], summaries[arm], replay["lake_ontario_limit_m"]
            )
            if result != reference:
                raise ValueError(f"Reference replay mismatch for {year} {arm}")
        LOG.info("Reproduced all three %s reference trajectories.", year)
    with ProcessPoolExecutor(max_workers=args.workers, initializer=cache_follower_solves) as pool:
        jobs = []
        lake_profiles = profiles("lake_ontario")
        ottawa_profiles = profiles("ottawa")
        for year in YEARS:
            for lake_id, profile in enumerate(lake_profiles):
                edited = frame.copy()
                mask = edited["Year"] == year
                edited.loc[mask, "ontNTS"] = edited.loc[mask, "ontNTS"].astype(
                    float
                ) + annual_change(profile)
                case = annual_cases(edited, starts, [year], base, design)[0]
                selected = range(len(ottawa_profiles))
                for start in range(0, len(selected), 8):
                    jobs.append(
                        pool.submit(
                            run_batch,
                            output,
                            case,
                            base,
                            costs,
                            lake_id,
                            selected[start : start + 8],
                            checkpoint,
                        )
                    )
        for finished, job in enumerate(as_completed(jobs), start=1):
            year, lake_id = job.result()
            if finished % 50 == 0 or finished == len(jobs):
                LOG.info(
                    "Finished %d/%d batches (latest: %s, profile %s).",
                    finished,
                    len(jobs),
                    year,
                    lake_id,
                )


if __name__ == "__main__":
    main()

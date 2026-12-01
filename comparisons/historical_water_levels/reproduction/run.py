"""Run a historical-release comparison against the study inputs kept outside the checkout."""

import argparse
import importlib
import os
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

SCRIPTS = {
    "native-gauges": "replay_native_gauges.py",
    "real-releases": "replay_real.py",
    "summarize": "summarize.py",
    "figures": "plot_shared_limits.py",
    "check-inflows": "check_pointe_claire_inflows.py",
    "exact-flow-figures": "plot_exact.py",
    "sensitivity-figures": "plot_comparison.py",
}


def main():
    """Select the input archive, pinned simulator checkout and comparison entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-dir", type=Path, required=True, help="Local study or output directory"
    )
    parser.add_argument("--history", type=Path, help="Quarter-month gauge and discharge CSV")
    parser.add_argument("--carillon", type=Path, help="Ottawa River Board monthly HTML table")
    parser.add_argument("--reference-run", type=Path, help="Original benchmark and PPO checkpoints")
    parser.add_argument("--simulator", type=Path, help="Existing checkout of the pinned simulator")
    parser.add_argument("task", choices=(*SCRIPTS, "study"))
    parser.add_argument("task_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    run_dir = args.run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    os.environ.update(
        HISTORICAL_REPLAY_DIR=str(run_dir),
        MPLCONFIGDIR=str(run_dir / "mpl-cache"),
        MPLBACKEND="Agg",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
    )
    for name, path in (
        ("HISTORICAL_GAUGES_CSV", args.history),
        ("CARILLON_MONTHLY_HTML", args.carillon),
        ("HISTORICAL_REFERENCE_RUN", args.reference_run),
    ):
        if path is not None:
            os.environ[name] = str(path.resolve())

    code = Path(__file__).resolve().parent
    team = code.parents[2]
    sys.path[:0] = [str(team / "src"), str(team / "final_plots/reproduction")]
    native = importlib.import_module("reservoir_control.systems.loslr.native")
    simulator = args.simulator.resolve() if args.simulator else native.default_checkout()
    sys.argv = [args.task, *args.task_args]
    with patch.object(native, "default_checkout", return_value=simulator):
        if args.task == "study":
            runpy.run_module(
                "reservoir_control.experiments.final_coupled_study", run_name="__main__"
            )
        else:
            runpy.run_path(str(code / SCRIPTS[args.task]), run_name="__main__")


if __name__ == "__main__":
    main()

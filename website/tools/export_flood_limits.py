"""Export both hard-limit MPC replays, recorded rejected forecasts and verified stop bounds."""

import argparse
import ast
import json
import math
import subprocess
from pathlib import Path

from export_replay import (
    FORCING,
    POLICIES,
    START,
    YEARS,
    check_sources,
    export,
    period_metrics,
    read_csv,
)
from flood_stop_evidence import read_archive, sha256, stop_evidence


def check_decisions(rows, summary, baseline, lake_limit):
    """Verify one stopped MPC against its run summary and matched reference forcing."""
    count = int(summary["executed_periods"])
    status = summary["status"]
    if status != "no_admissible_candidate":
        raise ValueError(f"Review the run status before displaying it: {status}")
    if not 1 <= count < len(baseline):
        raise ValueError("The completion status does not match the number of executed releases")
    if [row["status"] for row in rows] != ["executed"] * count + [status]:
        raise ValueError("Executed decisions disagree with the reported stop")
    if any(rows[0][key] != baseline[0][key] for key in START):
        raise ValueError("The MPC and baseline start from different states")
    numerical_forcing = [key for key in FORCING if key != "design"]
    for i, row in enumerate(rows[:count]):
        same_forcing = all(float(row[key]) == float(baseline[i][key]) for key in numerical_forcing)
        if (
            int(row["period"]) != i + 1
            or row["design"] != baseline[i]["design"]
            or not same_forcing
        ):
            raise ValueError("Mismatched decision dates, inflows or forecasts")
    last = rows[-1]
    if int(last["period"]) != count + 1 or any(
        last[key]
        for key in (
            "ontario_applied_m3_s",
            "ottawa_executed_release_m3_s",
            "ontario_end_m",
            "pointe_claire_m",
        )
    ):
        raise ValueError("A stopped decision must have no executed release or level")
    reasons = ast.literal_eval(last["candidate_rejections"])
    if not reasons or not all(
        key.startswith("ontario_shoreline_lead_") and n > 0 for key, n in reasons.items()
    ):
        raise ValueError("The saved stop is not explained by the Lake Ontario forecast limit")
    exposure = period_metrics(rows[:count], lake_limit)
    for site, field in (
        ("lake_ontario", "upstream_exposure_m_periods"),
        ("lake_st_louis", "downstream_exposure_m_periods"),
    ):
        if not math.isclose(exposure[f"{site}_exposure_m_qm"], float(summary[field]), abs_tol=1e-8):
            raise ValueError(f"{site} exposure differs from the run summary")
    return {
        key: [round(float(row[column]), 6) for row in rows[:count]]
        for key, column in (
            ("lake_ontario_m", "ontario_end_m"),
            ("pointe_claire_m", "pointe_claire_m"),
            ("target_m", "downstream_target_m"),
        )
    }


def build(runs, repository, revision, diagnostics):
    """Match hard-limit trajectories to the two diagnostic archives and export derived curves."""
    reference = export(runs, repository, revision)
    hard = runs / "hard"
    plan = json.loads((hard / "plan.json").read_bytes())
    baseline_plan = json.loads((runs / "rule_curve_events/plan.json").read_bytes())
    shared = ("costs", "design", "mode", "years", "recovery", "upstream", "candidate_offsets_m3_s")
    if (
        any(plan[key] != baseline_plan[key] for key in shared)
        or plan["recovery"] != "peak_protected"
    ):
        raise ValueError("The hard comparison and reference use different study settings")
    if (
        plan["hard_flood_checks"] is not True
        or baseline_plan["hard_flood_checks"] is not False
        or set(plan["controllers"]) != {"external_mpc", "stackelberg_mpc"}
        or plan["wider_candidate_offsets_m3_s"] is not None
        or plan["early_release_buffer_m"] is not None
    ):
        raise ValueError("Expected the shared hard checks with the standard release search")
    check_sources(repository, revision, plan["sources_sha256"])
    strict = read_csv(hard / "trajectories.csv")
    summaries = read_csv(hard / "runs.csv")
    baseline = read_csv(runs / "rule_curve_events/trajectories.csv")
    lake_limit = reference["lake_ontario_limit_m"]
    manifest = json.loads((diagnostics / "manifest.json").read_bytes())
    if manifest["native_pin"] != reference["native_revision"]:
        raise ValueError("The rejected forecasts use a different native simulator")
    config = subprocess.check_output(
        ["git", "-C", str(repository), "show", f"{revision}:configs/coupled.json"]
    )
    follower = json.loads(config)["study_settings"]["follower"]
    years = {str(year): {"policies": {}} for year in YEARS}
    forecast_hashes = {}
    for policy in ("ordinary", "anticipating"):
        arm = POLICIES[policy]
        hashes = manifest["outputs_sha256"][arm]["events"]
        archived, stops = read_archive(diagnostics, arm, hashes)
        forecast_hashes[policy] = hashes["flood_checks.jsonl"]
        for year, case in years.items():
            base = [row for row in baseline if row["year"] == year]
            rows = [row for row in strict if row["year"] == year and row["arm"] == arm]
            (summary,) = [s for s in summaries if s["year"] == year and s["arm"] == arm]
            case["policies"][policy] = check_decisions(rows, summary, base, lake_limit)
            evidence = stop_evidence(
                rows,
                [row for row in archived if row["year"] == year],
                stops[year],
                manifest["stops"][f"{year}/{arm}"],
                lake_limit,
                follower,
            )
            if any(key in case and case[key] != value for key, value in evidence.items()):
                raise ValueError("The two MPCs need separate stop dates, forecasts or bounds")
            case.update(evidence)
    for case in years.values():
        if case["policies"]["ordinary"]["target_m"] != case["policies"]["anticipating"]["target_m"]:
            raise ValueError("Different Pointe-Claire targets require separate target lines")
    return {
        "revision": revision,
        "native_revision": reference["native_revision"],
        "reference_sha256": reference["trace_sha256"],
        "hard_trace_sha256": sha256(hard / "trajectories.csv"),
        "forecast_archive_sha256": forecast_hashes,
        "bound_manifest_sha256": sha256(diagnostics / "manifest.json"),
        "lake_ontario_limit_m": lake_limit,
        "years": years,
    }


def main():
    """Write the verified figure data for Hugo."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repository", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument(
        "--diagnostics",
        required=True,
        type=Path,
        help="Archive with manifest.json and events/<arm>/flood_checks.jsonl",
    )
    args = parser.parse_args()
    revision = subprocess.check_output(
        ["git", "-C", str(args.repository), "rev-parse", "--verify", f"{args.revision}^{{commit}}"],
        text=True,
    ).strip()
    data = build(args.runs, args.repository, revision, args.diagnostics)
    args.output.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

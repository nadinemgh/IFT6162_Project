"""Export the hard-limit completion figure and exposure over matched decision dates."""

import argparse
import ast
import hashlib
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


def check_decisions(rows, summary, baseline, lake_limit):
    """Verify one MPC trace against its summary and the baseline's forcing."""
    count = int(summary["executed_periods"])
    status = summary["status"]
    if status not in {"completed", "no_admissible_candidate"}:
        raise ValueError(f"Review the run status before displaying it: {status}")
    stopped = status == "no_admissible_candidate"
    expected = ["executed"] * count + (["no_admissible_candidate"] if stopped else [])
    if not 0 <= count <= len(baseline) or stopped != (count < len(baseline)):
        raise ValueError("The completion status does not match the number of executed releases")
    if [row["status"] for row in rows] != expected:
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
    reasons = {}
    if stopped:
        last = rows[-1]
        if (
            int(last["period"]) != count + 1
            or last["ontario_applied_m3_s"]
            or last["ottawa_executed_release_m3_s"]
        ):
            raise ValueError("A stopped decision must have no executed release")
        reasons = ast.literal_eval(last["candidate_rejections"])
    exposure = period_metrics(rows[:count], lake_limit) if count else {}
    for site, field in (
        ("lake_ontario", "upstream_exposure_m_periods"),
        ("lake_st_louis", "downstream_exposure_m_periods"),
    ):
        if not math.isclose(
            exposure.get(f"{site}_exposure_m_qm", 0), float(summary[field]), abs_tol=1e-8
        ):
            raise ValueError(f"{site} exposure differs from the run summary")
    return {"executed": count, "stop": count + 1 if stopped else None, "rejections": reasons}


def build(runs, repository, revision):
    """Match the current three reference runs and summarize the two hard-limit MPCs."""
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
    years = {}
    for year in map(str, YEARS):
        base = [row for row in baseline if row["year"] == year]
        traces = {"plan2014": base}
        policies = {"plan2014": {"executed": len(base), "stop": None, "rejections": {}}}
        for policy in ("ordinary", "anticipating"):
            arm = POLICIES[policy]
            rows = [row for row in strict if row["year"] == year and row["arm"] == arm]
            (summary,) = [s for s in summaries if s["year"] == year and s["arm"] == arm]
            policies[policy] = check_decisions(rows, summary, base, lake_limit)
            traces[policy] = rows
        common = min(record["executed"] for record in policies.values())
        for policy, rows in traces.items():
            metrics = period_metrics(rows[:common], lake_limit) if common else {}
            policies[policy]["exposure_m_qm"] = {
                site: metrics.get(f"{site}_exposure_m_qm")
                for site in ("lake_ontario", "lake_st_louis")
            }
        years[year] = {"common_periods": common, "policies": policies}
    return {
        "revision": revision,
        "native_revision": reference["native_revision"],
        "reference_sha256": reference["trace_sha256"],
        "hard_trace_sha256": hashlib.sha256((hard / "trajectories.csv").read_bytes()).hexdigest(),
        "years": years,
    }


def main():
    """Write only verified aggregate values to the Hugo data file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repository", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    revision = subprocess.check_output(
        ["git", "-C", str(args.repository), "rev-parse", "--verify", f"{args.revision}^{{commit}}"],
        text=True,
    ).strip()
    data = build(args.runs, args.repository, revision)
    args.output.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

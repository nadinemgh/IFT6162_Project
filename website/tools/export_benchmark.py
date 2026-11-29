"""Summarize matched reference runs for the website's historical comparison."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from statistics import mean

from export_replay import FORCING, POLICIES, START, YEARS, check_sources, checked_case, read_csv


def summarize(runs, repository, revision):
    """Validate each year's records and average annual outcomes over the stated cohorts."""
    reserved = [year for year in range(2001, 2021) if year not in YEARS]
    groups = {"reserved": reserved, "flood": list(YEARS), "combined": sorted([*reserved, *YEARS])}
    results = {name: {} for name in groups}
    hashes = {}
    conditions = {}
    releases = {}
    shared_settings = {}
    for policy, arm in POLICIES.items():
        annual = {}
        hashes[policy] = {}
        for name, folder in (("reserved", f"reserved_{arm}"), ("flood", f"{arm}_events")):
            directory = runs / folder
            plan = json.loads((directory / "plan.json").read_bytes())
            if (
                plan["years"] != groups[name]
                or plan["mode"] != ("reserved" if name == "reserved" else "development")
                or plan["controllers"] != [arm]
                or plan["hard_flood_checks"]
                or plan["recovery"] != "peak_protected"
                or plan["early_release_buffer_m"] is not None
                or plan["wider_candidate_offsets_m3_s"] is not None
            ):
                raise ValueError(f"Unexpected benchmark settings in {folder}")
            check_sources(repository, revision, plan["sources_sha256"])
            for key in ("design", "upstream", "costs", "candidate_offsets_m3_s"):
                if shared_settings.setdefault(key, plan[key]) != plan[key]:
                    raise ValueError(f"Unmatched {key} in {folder}")
            file = directory / "trajectories.csv"
            hashes[policy][name] = hashlib.sha256(file.read_bytes()).hexdigest()
            trace = read_csv(file)
            summaries = read_csv(directory / "runs.csv")
            for year in groups[name]:
                (summary,) = [s for s in summaries if int(s["year"]) == year and s["arm"] == arm]
                rows = [r for r in trace if int(r["year"]) == year and r["arm"] == arm]
                checked_case(rows, summary, plan["costs"]["ontario_flood_cap_m"])
                inputs = ([rows[0][k] for k in START], [[r[k] for k in FORCING] for r in rows])
                if conditions.setdefault(year, inputs) != inputs:
                    raise ValueError(f"Unmatched inputs for {year} in {folder}")
                if policy != "plan2014":
                    executed = [
                        (float(r["ontario_applied_m3_s"]), float(r["ottawa_executed_release_m3_s"]))
                        for r in rows
                    ]
                    if releases.setdefault(year, executed) != executed:
                        raise ValueError(f"Review the reported MPC release agreement for {year}")
                annual[year] = summary
        for group, years in groups.items():
            results[group][policy] = {
                "cost": mean(float(annual[y]["full_cost"]) for y in years),
                "exposure": mean(float(annual[y]["upstream_exposure_m_periods"]) for y in years),
            }
    return {"revision": revision, "years": groups, "annual_means": results, "trace_sha256": hashes}


def main():
    """Write the checked means and source trajectory hashes for Hugo."""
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
    result = summarize(args.runs, args.repository, revision)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

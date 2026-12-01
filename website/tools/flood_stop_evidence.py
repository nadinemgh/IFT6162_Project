"""Match the April stop forecasts and water-balance bounds to the executed hard-limit runs."""

import hashlib
import json
import math
from statistics import mean

from export_replay import read_csv


def sha256(path):
    """Hash one saved model output without changing its line endings."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_archive(directory, arm, hashes):
    """Load the attested event file and its matching trajectory from the diagnostic run."""
    folder = directory / "events" / arm
    for name in ("trajectories.csv", "flood_checks.jsonl"):
        if sha256(folder / name) != hashes[name]:
            raise ValueError(f"Archived {arm}/{name} differs from the diagnostic manifest")
    with (folder / "flood_checks.jsonl").open(encoding="utf-8") as stream:
        stops = {
            str(row["year"]): row
            for row in map(json.loads, stream)
            if row["status"] == "no_admissible_candidate"
        }
    return read_csv(folder / "trajectories.csv"), stops


def check_bound(decision, saved, ceiling, follower):
    """Recalculate the optimistic level bound from the issued supply and physical limits."""
    lead = saved["lead"]
    supply = decision["lake_ontario_supply_forecast_m3_s"][:lead]
    start = decision["lake_ontario_start_m"]
    tolerance = follower["acceptance"]["flow_m3_s"]
    if decision["year"] == 2017:
        if decision["ice_indicator"] != 2 or lead != 2:
            raise ValueError("The two-step Bv7 ice bound needs persistent ice code 2")
        upper = [6230 + tolerance] * lead
    else:
        if decision["year"] != 2019 or lead != 4:
            raise ValueError("Expected the four-step downstream capacity bound for 2019")
        arrivals = [decision["first_ottawa_arrival_m3_s"]] + [
            follower["release_minimum_m3_s"] - tolerance
        ] * (lead - 1)
        upper = [
            cap + 2 * tolerance - background - arrival
            for cap, background, arrival in zip(
                decision["study_capacity_m3_s"][:lead],
                decision["background_m3_s"][:lead],
                arrivals,
                strict=True,
            )
        ]
    # The original certificate favours the planner at each rounded lake-balance update.
    floor = start + (sum(supply) - sum(upper)) / 29700 - lead * 0.500001e-6
    needed = mean(supply) + (start - ceiling) * 29700 / lead
    calculated = [start, floor, mean(upper), needed, *upper, *supply]
    recorded = [
        saved["start_m"],
        saved["lower_bound_on_lake_ontario_end_m"],
        saved["upper_bound_on_mean_release_m3_s"],
        saved["required_mean_release_m3_s_before_rounding"],
        *saved["optimistic_release_upper_bounds_m3_s"],
        *saved["issued_supply_m3_s"],
    ]
    if floor <= ceiling or not all(
        math.isclose(a, b, rel_tol=0, abs_tol=1e-8)
        for a, b in zip(calculated, recorded, strict=True)
    ):
        raise ValueError("The issued forecast and physical limits do not reproduce the stop bound")
    return {
        "lead": lead,
        "minimum_level_m": round(floor, 9),
        "maximum_mean_release_m3_s": mean(upper),
        "required_mean_release_m3_s": needed,
    }


def stop_evidence(rows, archived, decision, stop, ceiling, follower):
    """Verify both runs reached the same state and select an actual rejected forecast."""
    # The diagnostic revision recorded every candidate. Match its physical prefix to this newer replay.
    fields = (
        "arm",
        "year",
        "period",
        "status",
        "ontario_start_m",
        "ottawa_start_queue_m3",
        "ontario_previous_ice",
        "ontario_forecast_supply_m3_s",
        "ontario_applied_m3_s",
        "ottawa_executed_release_m3_s",
        "ontario_end_m",
        "pointe_claire_m",
        "downstream_target_m",
    )
    for current, original in zip(rows, archived, strict=True):
        if any(current[key] != original[key] for key in fields):
            raise ValueError("The archived forecast belongs to a different hard-limit trajectory")
    last = rows[-1]
    if (
        decision["arm"] != last["arm"]
        or str(decision["year"]) != last["year"]
        or int(last["period"]) != decision["period"]
        or decision["period"] != stop["quarter_month"]
        or decision["selected_schedule_m3_s"] is not None
        or decision["lake_ontario_start_m"] != float(rows[-2]["ontario_end_m"])
        or decision["lake_ontario_start_m"] != float(last["ontario_start_m"])
    ):
        raise ValueError("The rejected decision does not start at the last executed lake level")
    example = stop["least_upstream_excess_schedule"]
    if example["status"] != "stage_limit_exceeded" or not any(
        example in attempt for attempt in decision["attempts"].values()
    ):
        raise ValueError("The example schedule is absent from the archived rejection records")
    levels = example["lake_ontario_end_m"]
    supply = decision["lake_ontario_supply_forecast_m3_s"]
    releases = example["schedule_m3_s"][: len(supply)]
    start = decision["lake_ontario_start_m"]
    for end, net, release in zip(levels, supply, releases, strict=True):
        if abs((end - start) - (net - release) / 29700) > 0.500001e-6:
            raise ValueError("The rejected forecast violates the rounded lake water balance")
        start = end
    first = next(i for i, level in enumerate(levels, 1) if level > ceiling + 1e-9)
    if first != stop["first_breached_lead_on_that_schedule"]:
        raise ValueError("The archived crossing lead differs from the plotted path")
    return {
        "stop": decision["period"],
        "stop_target_m": example["pointe_claire_target_m"][0],
        "forecast": {
            "lake_ontario_m": [round(value, 6) for value in levels],
            "release_m3_s": releases,
            "first_breach_lead": first,
        },
        "bound": check_bound(decision, stop["model_infeasibility_bound"], ceiling, follower),
    }

from calendar import monthrange
from dataclasses import replace
from math import ceil

import numpy as np

from reservoir_control.systems.loslr.coupled import f_limit_target
from reservoir_control.systems.loslr.physics import CONVERSION, FLOW_SCALE
from reservoir_control.systems.loslr.simulator import LoslrEnv, round_d

ONTARIO_HORIZON = 4
STAGE_FLOW_MARGIN_M3_S = 1e-4

# IJC 2016 Supplementary Order, criterion H4, monthly mean elevations (m IGLD 1985).
H4_MONTHLY_MAX_M = (
    75.26,
    75.37,
    75.33,
    75.60,
    75.73,
    75.69,
    75.63,
    75.49,
    75.24,
    75.25,
    75.18,
    75.23,
)

# Beginning-of-period level tiers from the pinned native Bv7 F limit.
F_LIMIT_TIERS = (
    (75.30, 22.10, 11523.848),
    (75.37, 22.20, 11885.486),
    (75.50, 22.33, 12362.610),
    (75.60, 22.40, 12622.784),
    (float("inf"), 22.48, 12922.906),
)


def native_step(forcing, supply, flow, state, limits):
    """Use the same forecast-level and native-limit check as fixed execution."""
    level, previous_flow, previous_ice = state
    end = level + round_d((supply / FLOW_SCALE - flow) / CONVERSION, 6)
    allowed, regime = limits.constrain(
        forcing, level, end, flow, "RF", previous_flow=previous_flow, previous_ice=previous_ice
    )
    return end, allowed, regime


def forecast_forcing(rows, lead, non_ontario, future_roughness=None):
    issued = rows[0]
    supply = issued[f"ontNTS_QM{lead + 1}"]
    return {
        **issued,
        **{name: rows[lead][name] for name in ("Sim", "Year", "Month", "QM")},
        "ontNTS": supply,
        "ontNTS_QM1": supply,
        "ptclaireR": future_roughness
        if lead > 0 and future_roughness is not None
        else issued["ptclaireR"],
        "stlouisontOut": non_ontario,
        "slonFlow_QM1": non_ontario,
    }


def stage_flow_boundary(stage, roughness):
    """Invert the Pointe-Claire rating curve at the next rounding boundary."""
    return 604.0 / roughness * (stage + 0.005 - 16.57) ** (1 / 0.58)


def forecast_f_ceiling(level, roughness, commitment):
    """Total St. Louis flow before F would lower an otherwise admissible release."""
    _, action_level, coefficient = next(tier for tier in F_LIMIT_TIERS if level < tier[0])
    # Bv7 lowers the commitment only when both the rounded stage and the
    # rounded allowed release cross their thresholds.
    stage_ceiling = stage_flow_boundary(action_level, roughness)
    rounded_release_ceiling = (
        coefficient / roughness + commitment - FLOW_SCALE * (ceil(commitment / FLOW_SCALE) - 0.5)
    )
    # Stay inside the boundary regardless of the native half-tie rule and LP tolerance.
    return max(stage_ceiling, rounded_release_ceiling) - STAGE_FLOW_MARGIN_M3_S


def capped_follower(
    problem, rows, schedule, level, future_roughness=None, hard_stage=False, apply_f_limit=True
):
    """Apply the selected downstream operating and stage checks to the Ottawa problem."""
    if not apply_f_limit and not hard_stage:
        return replace(problem, ontario_executable_release_m3_s=schedule)
    caps = np.array(problem.downstream_capacity_m3_s, dtype=float)
    for lead, commitment in enumerate(schedule[:ONTARIO_HORIZON]):
        forcing = forecast_forcing(rows, lead, 0.0, future_roughness)
        roughness = forcing["ptclaireR"]
        if apply_f_limit:
            caps[lead] = min(caps[lead], forecast_f_ceiling(level, roughness, commitment))
        if hard_stage:
            stage_cap = stage_flow_boundary(f_limit_target(level), roughness)
            caps[lead] = min(caps[lead], stage_cap - STAGE_FLOW_MARGIN_M3_S)
        level += round_d(
            (forcing["ontNTS_QM1"] / FLOW_SCALE - commitment / FLOW_SCALE) / CONVERSION, 6
        )
    return replace(problem, ontario_executable_release_m3_s=schedule, downstream_capacity_m3_s=caps)


def forecast_trajectory(
    rows,
    schedule,
    arrivals,
    background,
    caps,
    state,
    limits,
    tolerance,
    future_roughness=None,
    shoreline_cap_m=None,
    hard_stage=False,
    lake_ontario_history_m=None,
):
    """Check issued leads and, when given prior lake levels, each complete H4 calendar month."""
    level, previous_flow, previous_ice = state
    predicted = []
    combined = np.asarray(schedule) + np.asarray(background) + arrivals
    breaches = np.flatnonzero(combined > np.asarray(caps) + tolerance.flow_m3_s)
    if len(breaches):
        lead = int(breaches[0])
        return (
            None,
            f"study_cap_lead_{lead + 1}",
            {"rejected_combined_m3_s": float(combined[lead]), "rejected_cap_m3_s": caps[lead]},
        )
    for lead in range(min(len(rows), ONTARIO_HORIZON)):
        flow = schedule[lead] / FLOW_SCALE
        non_ontario = background[lead] + arrivals[lead]
        forcing = forecast_forcing(rows, lead, non_ontario, future_roughness)
        supply = forcing["ontNTS_QM1"]
        end, allowed, regime = native_step(
            forcing, supply, flow, (level, previous_flow, previous_ice), limits
        )
        if shoreline_cap_m is not None and end - shoreline_cap_m > 1e-9:
            return (
                None,
                f"ontario_shoreline_lead_{lead + 1}",
                {"forecast_end_m": end, "shoreline_cap_m": shoreline_cap_m},
            )
        if abs(allowed - flow) * FLOW_SCALE > tolerance.flow_m3_s:
            return (
                None,
                f"native_{regime}_lead_{lead + 1}",
                {
                    "rejected_commitment_m3_s": schedule[lead],
                    "native_allowed_m3_s": allowed * FLOW_SCALE,
                    "rejected_forecast_non_ontario_m3_s": non_ontario,
                    "rejected_forecast_ontario_supply_m3_s": supply,
                },
            )
        routed = LoslrEnv.lrstep(
            level, end, flow, {**forcing, "slonFlow": non_ontario, "jetty1R": forcing["varennesR"]}
        )
        if hard_stage and routed["ptclaireLevel"] > f_limit_target(level):
            return (
                None,
                f"pointe_claire_stage_lead_{lead + 1}",
                {"forecast_stage_m": routed["ptclaireLevel"], "stage_cap_m": f_limit_target(level)},
            )
        predicted.append({**forcing, **routed, "ontLevel": (level + end) / 2, "ontFlow": flow})
        if lake_ontario_history_m is not None and int(forcing["QM"]) % 4 == 0:
            month = int(forcing["Month"])
            days = monthrange(int(forcing["Year"]), month)[1]
            weights = (7, 7, 7, days - 21) if days <= 29 else (8, 7, 8, days - 23)
            levels = [*lake_ontario_history_m, *(row["ontLevel"] for row in predicted)][-4:]
            mean = sum(w * h for w, h in zip(weights, levels, strict=True)) / days
            cap = H4_MONTHLY_MAX_M[month - 1]
            if mean > cap + 1e-9:
                return None, f"ontario_H4_month_{month:02}", {"monthly_mean_m": mean, "H4_m": cap}
        level, previous_flow, previous_ice = end, flow, forcing["iceInd"]
    return predicted, "admissible", {}

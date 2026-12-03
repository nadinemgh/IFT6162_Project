"""Decision-time inputs and cached Plan 2014 replay.

Reference: https://github.com/ksemmendinger/loslr_regulation_optimization
"""

from dataclasses import dataclass

import jax
import jax.numpy as jnp
import numpy as np

from reservoir_control.experiments.va_mpc.loslr.interpolation import load_pi_tables
from reservoir_control.experiments.va_mpc.loslr.routing import ROUTING_KEYS
from reservoir_control.experiments.va_mpc.loslr.terminal_cost import PI_WEIGHTS
from reservoir_control.systems.loslr.adapter import decision_time
from reservoir_control.systems.loslr.data import BALANCE_CONVERSION
from reservoir_control.systems.loslr.model import DecisionInputs, OntarioState, ReleaseRequest
from reservoir_control.systems.loslr.physics import FLOW_SCALE


@dataclass(frozen=True)
class SupplyForecast:
    nts_m3_s: tuple[float, float, float, float]
    annual_nts_m3_s: float
    slon_m3_s: float
    source: str = "Original supplied forecasts"
    slon_leads_m3_s: tuple[float, ...] | None = None


def information(frame, index, state):
    """Read the supplied forecasts for the current decision only."""
    if not 0 <= index < len(frame):
        raise RuntimeError("Replay is complete")

    row = frame.iloc[index]
    nts = tuple(float(row[f"ontNTS_QM{k}"]) for k in range(1, 5))
    slon = tuple(float(row[f"slonFlow_QM{k}"]) for k in range(1, 5))
    forecast = SupplyForecast(nts, float(row.forNTS), slon[0], slon_leads_m3_s=slon)
    metadata = row.to_dict()
    metadata["iceIndPrev"] = state.previous_ice

    return DecisionInputs(
        forecast,
        int(row.iceInd),
        float(row.longsaultR),
        float(row.ptclaireR),
        routing_metadata=metadata,
    ), decision_time(row, index)


def physics_inputs(problem):
    """Fixed input tuple shared by dynamics and constraints."""
    state, stages = problem.initial_state, problem.stages
    with jax.experimental.enable_x64():
        return (
            jnp.asarray(state.level_m, dtype=jnp.float64),
            jnp.asarray(state.previous_release_m3_s / FLOW_SCALE, dtype=jnp.float64),
            jnp.asarray(state.previous_ice, dtype=jnp.int32),
            jnp.asarray([d.forecast.nts_m3_s[0] for d, _ in stages], dtype=jnp.float64),
            jnp.asarray([d.forecast.slon_m3_s for d, _ in stages], dtype=jnp.float64),
            jnp.asarray([d.ice for d, _ in stages], dtype=jnp.int32),
            jnp.asarray([t.period for _, t in stages], dtype=jnp.int32),
            jnp.asarray([d.longsault_roughness for d, _ in stages], dtype=jnp.float64),
            jnp.asarray([d.pointe_claire_roughness for d, _ in stages], dtype=jnp.float64),
            jnp.asarray(state.september_level_m, dtype=jnp.float64),
            jnp.asarray(state.september_release_m3_s / FLOW_SCALE, dtype=jnp.float64),
        )


def routing_inputs(problem):
    """Collect fixed routing data for each forecast step."""
    stages = problem.stages
    data = {
        key: np.asarray([d.routing_metadata[key] for d, _ in stages], dtype=np.float64)
        for key in ROUTING_KEYS
    }
    data.update(
        longsaultR=np.asarray([d.longsault_roughness for d, _ in stages]),
        ptclaireR=np.asarray([d.pointe_claire_roughness for d, _ in stages]),
        slonFlow=np.asarray([d.forecast.slon_m3_s for d, _ in stages]),
        iceInd=np.asarray([d.ice for d, _ in stages], dtype=np.int32),
    )
    erie = np.asarray([d.routing_metadata["erieOut"] for d, _ in stages], dtype=np.float64)
    return data, erie


def objective_inputs(model, settings, problem, physics_inputs):
    """Fixed data for the stage cost and terminal value."""
    routing, erie = routing_inputs(problem)
    return (
        physics_inputs,
        routing,
        erie,
        load_pi_tables(str(model.reference.root)),
        PI_WEIGHTS,
        problem.initial_state.level_m,
        settings.terminal_weight,
        problem.value_snapshot.coefficients,
    )


def cached_state(frame, index):
    """Recover the native initial state and its preceding 48 periods."""
    if not 48 <= index < len(frame):
        raise ValueError("Insufficient history for cached state")
    history = frame.iloc[index - 48 : index]
    previous = history.iloc[-1]
    september = history.loc[history.QM == 32].iloc[-1]

    return OntarioState(
        level_m=float(frame.iloc[index].ontLevelBOQ),
        previous_release_m3_s=float(previous.ontFlow) * FLOW_SCALE,
        previous_ice=int(previous.iceInd),
        mean_level_history_m=tuple(history.ontLevelMOQ.astype(float)),
        september_level_m=float(september.ontLevelBOQ),
        september_release_m3_s=float(september.ontFlow) * FLOW_SCALE,
    )


def cached_action(reference, state, row, time):
    """Recover the complete original Plan 2014 request, not just its release."""
    flow, regime = reference.september.septemberRule(
        time.period,
        state.level_m,
        float(row.rfFlow),
        "RF",
        state.september_level_m,
        state.september_release_m3_s / FLOW_SCALE,
        conv=BALANCE_CONVERSION,
    )
    return ReleaseRequest(
        m3_s=float(flow * FLOW_SCALE),
        regime=str(regime),
        round_preliminary_level=regime != "RF",
        rulecurve_flow_m3_s=float(row.rfFlow * FLOW_SCALE),
        preproject_flow_m3_s=float(row.pprFlow * FLOW_SCALE),
        rulecurve_adjustment_native=float(row.rfOutput),
        rulecurve_regime=str(row.rfRegime),
    )

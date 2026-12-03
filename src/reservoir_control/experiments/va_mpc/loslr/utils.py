from dataclasses import dataclass

import jax
import jax.numpy as jnp

from reservoir_control.experiments.va_mpc.loslr.interpolation import load_pi_tables
from reservoir_control.experiments.va_mpc.loslr.objectives import routing_inputs
from reservoir_control.experiments.va_mpc.loslr.terminal_cost import PI_WEIGHTS
from reservoir_control.systems.loslr.adapter import decision_time
from reservoir_control.systems.loslr.model import DecisionInputs, OntarioState, ReleaseRequest


@dataclass(frozen=True)
class SupplyForecast:
    nts_m3_s: tuple[float, float, float, float]
    annual_nts_m3_s: float
    slon_m3_s: float
    source: str = "Original supplied forecasts"
    slon_leads_m3_s: tuple[float, ...] | None = None


def information(frame, index, state):
    """Construct decision inputs from the original supplied forecasts."""
    if not 0 <= index < len(frame):
        raise RuntimeError("Replay is complete")

    current = frame.iloc[index]

    forecast = SupplyForecast(
        nts_m3_s=tuple(float(current[f"ontNTS_QM{k}"]) for k in range(1, 5)),
        annual_nts_m3_s=float(current.forNTS),
        slon_m3_s=float(current.slonFlow_QM1),
        source="Original supplied forecasts",
        slon_leads_m3_s=tuple(float(current[f"slonFlow_QM{k}"]) for k in range(1, 5)),
    )

    routing_metadata = current.to_dict()
    routing_metadata["iceIndPrev"] = state.previous_ice

    decision = DecisionInputs(
        forecast,
        int(current.iceInd),
        float(current.longsaultR),
        float(current.ptclaireR),
        routing_metadata=routing_metadata,
    )

    return decision, decision_time(current, index)


def physics_inputs(problem):
    """Inputs for the existing kkt.rollout, in its documented order."""
    state, stages = problem.initial_state, problem.stages

    with jax.experimental.enable_x64():
        return (
            jnp.asarray(state.level_m, dtype=jnp.float64),
            jnp.asarray(state.previous_release_m3_s / 10, dtype=jnp.float64),
            jnp.asarray(state.previous_ice, dtype=jnp.int32),
            jnp.asarray([d.forecast.nts_m3_s[0] for d, _ in stages], dtype=jnp.float64),
            jnp.asarray([d.forecast.slon_m3_s for d, _ in stages], dtype=jnp.float64),
            jnp.asarray([d.ice for d, _ in stages], dtype=jnp.int32),
            jnp.asarray([t.period for _, t in stages], dtype=jnp.int32),
            jnp.asarray([d.longsault_roughness for d, _ in stages], dtype=jnp.float64),
            jnp.asarray([d.pointe_claire_roughness for d, _ in stages], dtype=jnp.float64),
            jnp.asarray(state.september_level_m, dtype=jnp.float64),
            jnp.asarray(state.september_release_m3_s / 10, dtype=jnp.float64),
        )


def objective_inputs(model, settings, problem, physics_inputs):
    """Prepare fixed data for the analytical PI objective once per plan."""
    routing_data, erie = routing_inputs(problem)
    tables = load_pi_tables(str(model.reference.root))

    return (
        physics_inputs,
        routing_data,
        erie,
        tables,
        PI_WEIGHTS,
        # Legacy target argument; ignored when value coefficients are supplied.
        problem.initial_state.level_m,
        settings.terminal_weight,
        problem.value_snapshot.coefficients,
    )


def cached_state(frame, index):
    """Reconstruct a Plan 2014 state from the cached trajectory."""
    if not 48 <= index < len(frame):
        raise ValueError("Insufficient history for cached state")

    history = frame.iloc[index - 48 : index]
    previous = history.iloc[-1]
    current = frame.iloc[index]

    september = history.loc[history.QM == 32].iloc[-1]

    return OntarioState(
        level_m=float(current.ontLevelBOQ),
        previous_release_m3_s=float(previous.ontFlow) * 10,
        previous_ice=int(previous.iceInd),
        mean_level_history_m=tuple(history.ontLevelMOQ.astype(float)),
        september_level_m=float(september.ontLevelBOQ),
        september_release_m3_s=float(september.ontFlow) * 10,
    )


def cached_action(reference, state, row, time):
    """Reconstruct the original Plan 2014 release request."""
    release, regime = reference.september.septemberRule(
        time.period,
        state.level_m,
        float(row.rfFlow),
        "RF",
        state.september_level_m,
        state.september_release_m3_s / 10,
        conv=2970.0,
    )

    return ReleaseRequest(
        m3_s=float(release * 10),
        regime=str(regime),
        round_preliminary_level=regime != "RF",
        rulecurve_flow_m3_s=float(row.rfFlow * 10),
        preproject_flow_m3_s=float(row.pprFlow * 10),
        rulecurve_adjustment_native=float(row.rfOutput),
        rulecurve_regime=str(row.rfRegime),
    )

"""One shared analytical trajectory for the objective and Bv7 constraints."""

import jax
import jax.numpy as jnp
import numpy as np

from reservoir_control.controllers.mpc.kkt import rollout
from reservoir_control.systems.loslr.differentiable_pi import stage_indicators
from reservoir_control.systems.loslr.routing import ROUTING_KEYS, st_lawrence_routing
from reservoir_control.systems.loslr.terminal_value import terminal_cost


def routing_inputs(problem):
    """Prepare numeric data outside autodiff; retain current metadata policy."""
    stages = problem.stages
    data = {
        k: np.asarray([d.routing_metadata[k] for d, _ in stages], dtype=np.float64)
        for k in ROUTING_KEYS
    }
    data["longsaultR"] = np.asarray([d.longsault_roughness for d, _ in stages])
    data["ptclaireR"] = np.asarray([d.pointe_claire_roughness for d, _ in stages])
    data["slonFlow"] = np.asarray([d.forecast.slon_m3_s for d, _ in stages])
    data["iceInd"] = np.asarray([d.ice for d, _ in stages], dtype=np.int32)
    # Match the existing stage_cost() metadata convention for this experiment.
    # Switching to erieOut_QM1..4 is a separate forecast-policy change.
    erie = np.asarray([d.routing_metadata["erieOut"] for d, _ in stages], dtype=np.float64)
    return data, erie


def objective_components(
    u,
    physics_inputs,
    routing_data,
    erie,
    tables,
    weights,
    target_level,
    terminal_weight,
    terminal_coefficients=None,
):
    h_next, releases, _ = rollout(u, *physics_inputs)
    h_start = jnp.concatenate((jnp.reshape(physics_inputs[0], (1,)), h_next[:-1]))
    h_mean = (h_start + h_next) / 2.0
    qm = physics_inputs[6]

    def stage(h, q, period, erie_out, x):
        routing = st_lawrence_routing(h, q, x)
        return stage_indicators(h, q, period, erie_out, routing, tables)

    pi = jax.vmap(stage)(h_mean, releases, qm, erie, routing_data)
    terminal = terminal_cost(
        h_next[-1], qm[-1] % 48 + 1, target_level, terminal_weight, terminal_coefficients, xp=jnp
    )
    return pi, terminal


def objective(
    u,
    physics_inputs,
    routing_data,
    erie,
    tables,
    weights,
    target_level,
    terminal_weight,
    terminal_coefficients=None,
):
    pi, terminal = objective_components(
        u,
        physics_inputs,
        routing_data,
        erie,
        tables,
        weights,
        target_level,
        terminal_weight,
        terminal_coefficients,
    )
    return jnp.sum(pi @ weights) + terminal


objective_value_and_grad = jax.jit(jax.value_and_grad(objective, argnums=0))

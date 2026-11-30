import jax
import jax.numpy as jnp
from jax import lax

from reservoir_control.systems.loslr.physics import (
    CONVERSION,
    DATUM,
    FLOW_SCALE,
    PREPROJECT_SLOPE,
    lake_step,
)

# Bv7 limits are handled procedurally, not as simultaneous inequalities.
BV7_LIMIT_NAMES = ("I", "L", "M", "J-", "J+", "F")
CONSTRAINT_NAMES = ("Q",)
N_CONSTRAINTS = len(CONSTRAINT_NAMES)


def engineering_round(x, digits=0):
    """JAX equivalent of native round_d, including its tie bias."""
    scale = 10**digits
    temp = jnp.abs(x * scale)
    even = jnp.mod(jnp.floor(temp), 2.0) == 0.0
    bias = jnp.where(even, 0.4999999, 0.5000001)
    rounded = jnp.floor(temp + bias) / scale
    return jnp.where(x >= 0, rounded, -rounded)


def i_limit(h, ice, ice_prev, qm, longsault_r):
    """Native rounded maximum discharge for ice stability."""
    kingston = h - 0.03
    q = engineering_round(
        (22.9896 * (kingston - 62.40) ** 2.2381 * ((kingston - 71.80) / longsault_r) ** 0.387)
        * 0.10
    )
    q = jnp.where(ice == 1, jnp.minimum(q, 943.0), q)
    q = jnp.where((ice == 0) & (ice_prev == 1), jnp.minimum(q, 991.0), q)
    unstable = (ice == 2) | (ice_prev == 2)
    active = unstable | (ice == 1) | (qm < 13) | (qm > 47)
    q = jnp.where(unstable, 623.0, q)
    q = jnp.where(active, q, 0.0)
    return q, q != 0.0


def l_limit(h_next, qm, longsault_r):
    """Native rounded maximum discharge for navigation and channel capacity."""
    h = h_next
    navigation = jnp.select(
        [
            h <= 74.22,
            h <= 74.34,
            h <= 74.54,
            h <= 74.70,
            h <= 75.13,
            h <= 75.44,
            h <= 75.70,
            h <= 76.00,
        ],
        [
            595.0,
            595.0 + 133.3 * (h - 74.22),
            611.0 + 910.0 * (h - 74.34),
            793.0 + 262.5 * (h - 74.54),
            835.0 + 100.0 * (h - 74.70),
            878.0 + 364.5 * (h - 75.13),
            991.0,
            1020.0,
        ],
        default=1070.0,
    )
    longsault_min = 72.60 - jnp.maximum(74.20 - h, 0.0)
    kingston = h - 0.03
    longsault = engineering_round(
        2.29896
        * (kingston - 62.40) ** 2.2381
        * ((kingston - longsault_min) / engineering_round(longsault_r, 3)) ** 0.387
    )
    capacity = 747.2 * (h - 69.10) ** 1.47 / FLOW_SCALE
    seasonal = jnp.where((qm >= 13) & (qm <= 47), jnp.minimum(navigation, longsault), 1150.0)
    return engineering_round(jnp.minimum(seasonal, capacity))


def m_limit(h_next, slon):
    """Native rounded minimum discharge for downstream low-level balance."""
    h = h_next
    slon_native = slon * 0.1
    q = jnp.select(
        [h > 74.20, h > 74.10, h > 74.00, h > 73.60],
        [680.0 - slon_native, 650.0 - slon_native, 620.0 - slon_native, 610.0 - slon_native],
        default=PREPROJECT_SLOPE * jnp.maximum(h - DATUM, 0.0) ** 1.5,
    )
    return engineering_round(q)


def j_limit(h_next, q_prev, ice, ice_prev):
    """Lower and upper discharge stability limits."""
    delta_up = jnp.where((h_next > 75.20) & (ice == 0) & (ice_prev < 2), 142.0, 70.0)
    return q_prev - 70.0, q_prev + delta_up


def f_limit(h, slon, ptclaire_r):
    """Native rounded F-limit; application is conditional on action level."""
    c1 = jnp.select(
        [h < 75.30, h < 75.37, h < 75.50, h < 75.60],
        [11523.848, 11885.486, 12362.610, 12622.784],
        default=12922.906,
    )
    return engineering_round((c1 / ptclaire_r - slon) / FLOW_SCALE)


def september_flow(h, q, qm, qm32_level, qm32_flow):
    """Native September request projection, with raw S/P margins for audit only.

    Match adjustment_request: clamp the preliminary discharge to zero before
    applying September regulation. The September cap and rounding are part of
    the request, not hard constraints on the optimizer's adjustment.
    """
    q_pre = jnp.maximum(q, 0.0)
    active = (qm > 32) & (qm <= 48) & (qm32_level > 74.80) & (h > 74.80)

    def adjusted(q_pre):
        remaining = jnp.where(qm <= 46, 47 - qm, 49 - qm)
        bonus = (h - 74.80) * CONVERSION / remaining
        unregulated = q_pre + bonus
        seasonal_cap = jnp.select(
            [h <= 75.13, h <= 75.44, h <= 75.70, h <= 76.00],
            [835.0 + 100.0 * (h - 74.70), 878.0 + 364.5 * (h - 75.13), 991.0, 1070.0],
            default=1150.0,
        )
        cap = jnp.where(qm == 33, jnp.minimum(seasonal_cap, qm32_flow), seasonal_cap)
        return engineering_round(jnp.minimum(unregulated, cap)), cap - unregulated, q

    def inactive(q_pre):
        return q_pre, jnp.ones_like(q_pre), q

    return lax.cond(active, adjusted, inactive, q_pre)


def physics_step(h, u, nts):
    """Unprojected analytical transition and discharge."""
    h_next = lake_step(h, u, nts)
    h_mean = (h + h_next) / 2
    q = PREPROJECT_SLOPE * (h_mean - DATUM) ** 1.5 + u
    return h_next, q


def bv7_regulate(q, q_i, i_active, q_l, q_m, q_j_lower, q_j_upper):
    """Native Bv7 J/I/L/M comparison, including conditional overrides and ties."""
    j_lower = jnp.where(q < q_j_lower, q_j_lower, -9999.0)
    j_upper = jnp.where(q > q_j_upper, q_j_upper, 9999.0)
    lim = jnp.clip(q, q_j_lower, q_j_upper)
    lim = jnp.where(i_active, jnp.minimum(lim, q_i), lim)
    lim = jnp.minimum(lim, q_l)

    candidate = jnp.minimum(jnp.minimum(jnp.maximum(q_m, j_lower), q_i), jnp.minimum(j_upper, q_l))
    # These are independent native if-statements, not an if/elif chain.
    resolved = jnp.where(candidate == q_i, q_i, lim)
    resolved = jnp.where(candidate == q_m, q_m, resolved)
    resolved = jnp.where(candidate == q_l, q_m, resolved)
    resolved = jnp.where(i_active, resolved, q_m)
    return jnp.where(lim < q_m, resolved, lim)


def bv7_step(h, h_next, q, q_prev, slon, ice, ice_prev, qm, longsault_r, ptclaire_r):
    """Return regulated discharge and raw request-limit margins (audit only).

    h_next is the preliminary level, before Bv7 changes the request.
    The F-limit uses the beginning-of-period level and the post-M discharge.
    """
    q_i, i_active = i_limit(h, ice, ice_prev, qm, longsault_r)
    q_l = l_limit(h_next, qm, longsault_r)
    q_m = m_limit(h_next, slon)
    q_j_lower, q_j_upper = j_limit(h_next, q_prev, ice, ice_prev)
    q_f = f_limit(h, slon, ptclaire_r)
    raw = jnp.stack(
        [jnp.where(i_active, q_i - q, 1.0), q_l - q, q - q_m, q - q_j_lower, q_j_upper - q, q_f - q]
    )
    regulated = bv7_regulate(q, q_i, i_active, q_l, q_m, q_j_lower, q_j_upper)
    action_level = jnp.select(
        [h < 75.30, h < 75.37, h < 75.50, h < 75.60], [22.10, 22.20, 22.33, 22.40], default=22.48
    )
    pc = engineering_round(
        16.57 + (ptclaire_r * (regulated * FLOW_SCALE + slon) / 604.0) ** 0.58, 2
    )
    regulated = jnp.where((pc > action_level) & (regulated > q_f), q_f, regulated)
    return regulated, raw


def constraint_margins(h, h_next, q, q_prev, slon, ice, ice_prev, qm, longsault_r, ptclaire_r):
    """Legacy raw Bv7 request margins for diagnostics only, not constraints."""
    _, raw = bv7_step(h, h_next, q, q_prev, slon, ice, ice_prev, qm, longsault_r, ptclaire_r)
    return jnp.concatenate((raw, jnp.reshape(q, (1,))))


def rollout_diagnostics(
    u, h0, q_prev, ice_prev, nts, slon, ice, qm, longsault_r, ptclaire_r, qm32_level, qm32_flow
):
    def step(carry, inputs):
        h, q_previous, ice_previous, september_level, september_release = carry
        adjustment, inflow, tributary, ice_current, period, ls_r, pc_r = inputs

        _, q_preliminary = physics_step(h, adjustment, inflow)
        requested, _, _ = september_flow(
            h, q_preliminary, period, september_level, september_release
        )

        # Match release_limits(): use the post-September request to compute
        # the preliminary level on which native L/M/J evaluate their limits.
        h_pre = h + engineering_round((inflow / FLOW_SCALE - requested) / CONVERSION, 6)
        q, raw = bv7_step(
            h,
            h_pre,
            requested,
            q_previous,
            tributary,
            ice_current,
            ice_previous,
            period,
            ls_r,
            pc_r,
        )

        # Propagate the REGULATED flow. Keep storage continuous for autodiff.
        h_next = h + (inflow / FLOW_SCALE - q) / CONVERSION
        g = jnp.reshape(q, (1,))  # Q: nonnegative regulated release

        september_level = jnp.where(
            period <= 31, jnp.nan, jnp.where(period == 32, h, september_level)
        )
        september_release = jnp.where(
            period <= 31, jnp.nan, jnp.where(period == 32, q, september_release)
        )

        next_carry = (h_next, q, ice_current, september_level, september_release)
        return next_carry, (h_next, q, g, requested, raw)

    _, outputs = lax.scan(
        step,
        (h0, q_prev, ice_prev, qm32_level, qm32_flow),
        (u, nts, slon, ice, qm, longsault_r, ptclaire_r),
    )
    return outputs


def rollout(u, *physics_inputs):
    levels, releases, margins, _, _ = rollout_diagnostics(u, *physics_inputs)
    return levels, releases, margins


def constraints(u, *physics_inputs):
    _, _, margins = rollout(u, *physics_inputs)
    return margins.ravel()


constraint_jacobian = jax.jit(jax.jacfwd(constraints, argnums=0))


def lagrangian(J, u, multipliers, *physics_inputs):
    g = constraints(u, *physics_inputs)
    return J - multipliers @ g


def kkt_conditions(u, multipliers, grad_J, *physics_inputs):
    g = constraints(u, *physics_inputs)
    jac_g = constraint_jacobian(u, *physics_inputs)
    return {
        "stationarity": grad_J - jac_g.T @ multipliers,
        "primal": jnp.minimum(g, 0.0),
        "dual": jnp.minimum(multipliers, 0.0),
        "complementarity": multipliers * g,
    }


def kkt_residual(u, multipliers, grad_J, *physics_inputs):
    g = constraints(u, *physics_inputs)
    jac_g = constraint_jacobian(u, *physics_inputs)
    stationarity = grad_J - jac_g.T @ multipliers
    complementarity = jnp.hypot(multipliers, g) - multipliers - g
    return jnp.concatenate([stationarity, complementarity])

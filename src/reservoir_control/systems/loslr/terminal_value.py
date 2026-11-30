"""Online Galerkin/LSTD terminal value; consumes completed transitions only."""

from dataclasses import dataclass

import numpy as np

N_FEATURES = 7
N_FORECAST_FEATURES = 10
N_SLON_FEATURES = 13
N_OBJECTIVES = 4


def normalized_supply(annual_nts_m3_s):
    z = (float(annual_nts_m3_s) - 7000.0) / 1000.0
    if not np.isfinite(z):
        raise ValueError("Annual NTS must be finite")
    return z


def normalized_slon(slon_terminal_m3_s):
    if slon_terminal_m3_s is None:
        raise ValueError("Fourth-lead SLON forecast is required")
    s = (float(slon_terminal_m3_s) - 2000.0) / 1000.0
    if not np.isfinite(s):
        raise ValueError("SLON must be finite")
    return s


def forecast_features(level, qm, annual_nts_m3_s, slon_terminal_m3_s=None):
    z = normalized_supply(annual_nts_m3_s)
    x = level - 75.0
    phi = np.r_[features(level, qm), z, x * z, z * z]
    if slon_terminal_m3_s is not None:
        s = normalized_slon(slon_terminal_m3_s)
        phi = np.r_[phi, s, x * s, s * s]
    return phi


def condition_coefficients(theta, annual_nts_m3_s, slon_terminal_m3_s=None):
    theta = np.asarray(theta, dtype=np.float64)
    if theta.shape not in ((N_FORECAST_FEATURES,), (N_SLON_FEATURES,)):
        raise ValueError("Expected 10 or 13 forecast coefficients")
    z = normalized_supply(annual_nts_m3_s)
    effective = theta[:7].copy()
    effective[0] += theta[7] * z + theta[9] * z * z
    effective[1] += theta[8] * z
    if len(theta) == N_SLON_FEATURES:
        s = normalized_slon(slon_terminal_m3_s)
        effective[0] += theta[10] * s + theta[12] * s * s
        effective[1] += theta[11] * s
    return effective


def features(level, qm, xp=np):
    """Shared NumPy/JAX basis; qm is the season at the beginning of a step."""
    x = level - 75.0
    angle = 2.0 * xp.pi * (qm - 1) / 48.0
    s, c = xp.sin(angle), xp.cos(angle)
    return xp.stack((xp.ones_like(x), x, x * x, s, c, x * s, x * c))


def terminal_cost(level, qm, target, weight, coefficients=None, xp=np):
    if coefficients is None:
        return weight * ((level - target) / 0.10) ** 2
    # Subtract a decision-independent seasonal constant for numerical conditioning.
    phi = features(level, qm, xp) - features(xp.asarray(75.0), qm, xp)
    return weight * (xp.asarray(coefficients) @ phi)


def stable_fit(A, b, cap):
    """Floor singular values of the already ridge-regularized LSTD matrix."""
    if cap is None:
        if np.linalg.matrix_rank(A) != A.shape[0]:
            raise ValueError("Insufficient independent spin-up transitions for Galerkin fit")
        return np.linalg.solve(A, b), float(np.linalg.cond(A)), 0
    U, s, Vt = np.linalg.svd(A, full_matrices=False)
    if s[0] <= 0 or not np.isfinite(s).all():
        raise ValueError("Invalid LSTD spectrum")
    condition = s[0] / s[-1] if s[-1] else np.inf
    floor = s[0] / cap
    clipped = int(np.sum(s < floor))
    theta = np.linalg.solve(A, b) if not clipped else Vt.T @ ((U.T @ b) / np.maximum(s, floor))
    return theta, float(condition), clipped


@dataclass(frozen=True)
class ValueSnapshot:
    coefficients: np.ndarray
    count: int
    condition: float
    last_index: int
    full_coefficients: np.ndarray | None = None
    annual_nts_m3_s: float | None = None
    raw_condition: float | None = None
    slon_terminal_m3_s: float | None = None
    effective_condition: float | None = None
    clipped_directions: int = 0
    component_coefficients: np.ndarray | None = None  # (13, 4), weighted


class OnlineGalerkinValue:
    def __init__(
        self,
        gamma=0.98,
        *,
        forecast_conditioned=False,
        ridge=1e-6,
        slon_conditioned=False,
        objective_hybrid=False,
        condition_cap=None,
    ):
        if not 0.0 < gamma < 1.0:
            raise ValueError("gamma must be in (0, 1)")
        self.gamma = float(gamma)
        self.objective_hybrid = bool(objective_hybrid)
        self.slon_conditioned = bool(slon_conditioned or objective_hybrid)
        self.forecast_conditioned = bool(forecast_conditioned or self.slon_conditioned)
        self.ridge = float(ridge) if self.forecast_conditioned else 0.0
        if not np.isfinite(self.ridge) or self.ridge < 0:
            raise ValueError("ridge must be finite and nonnegative")
        # Preserve legacy 7/10-feature behaviour; default to spectral cap in SLON mode.
        self.condition_cap = (
            3000.0 if self.slon_conditioned and condition_cap is None else condition_cap
        )
        if self.condition_cap is not None:
            self.condition_cap = float(self.condition_cap)
            if not np.isfinite(self.condition_cap) or self.condition_cap <= 1.0:
                raise ValueError("condition_cap must be finite and greater than 1")
        self.n_features = (
            N_SLON_FEATURES
            if self.slon_conditioned
            else N_FORECAST_FEATURES
            if self.forecast_conditioned
            else N_FEATURES
        )
        self.A = np.zeros((self.n_features, self.n_features), dtype=np.float64)
        self.b = np.zeros(self.n_features, dtype=np.float64)
        self.B = (
            np.zeros((self.n_features, N_OBJECTIVES), dtype=np.float64)
            if self.objective_hybrid
            else None
        )
        self.count = 0
        self.last_index = None

    def clone(self):
        result = OnlineGalerkinValue(
            self.gamma,
            forecast_conditioned=self.forecast_conditioned,
            ridge=self.ridge,
            slon_conditioned=self.slon_conditioned,
            objective_hybrid=self.objective_hybrid,
            condition_cap=self.condition_cap,
        )
        result.A = self.A.copy()
        result.b = self.b.copy()
        if self.B is not None:
            result.B = self.B.copy()
        result.count = self.count
        result.last_index = self.last_index
        return result

    def _features(self, level, qm, annual_nts_m3_s, slon_terminal_m3_s):
        if self.slon_conditioned:
            normalized_slon(slon_terminal_m3_s)  # reject missing forecasts, no fallback
            return forecast_features(level, qm, annual_nts_m3_s, slon_terminal_m3_s)
        if self.forecast_conditioned:
            return forecast_features(level, qm, annual_nts_m3_s)
        return features(level, qm)

    def observe(
        self,
        time,
        level,
        cost,
        next_level,
        *,
        annual_nts_m3_s=None,
        next_annual_nts_m3_s=None,
        slon_terminal_m3_s=None,
        next_slon_terminal_m3_s=None,
        weighted_costs=None,
    ):
        """Call only AFTER execution; weighted_costs are in ONTARIO_COST_COMPONENTS order."""
        if self.last_index is not None and time.index != self.last_index + 1:
            raise ValueError("Training transitions must be consecutive and chronological")
        if not 1 <= time.period <= 48 or not np.isfinite([level, cost, next_level]).all():
            raise ValueError("Invalid observed transition")
        phi = self._features(float(level), time.period, annual_nts_m3_s, slon_terminal_m3_s)
        following = self._features(
            float(next_level), time.period % 48 + 1, next_annual_nts_m3_s, next_slon_terminal_m3_s
        )
        if self.objective_hybrid:
            costs = np.asarray(weighted_costs, dtype=np.float64)
            if costs.shape != (N_OBJECTIVES,) or not np.isfinite(costs).all():
                raise ValueError("Expected four finite weighted PI costs")
            if not np.isclose(costs.sum(), cost, atol=1e-8, rtol=1e-9):
                raise ValueError("Weighted PI components must sum to scalar cost")
        self.A += np.outer(phi, phi - self.gamma * following)
        self.b += phi * cost
        if self.objective_hybrid:
            self.B += np.outer(phi, costs)
        self.count += 1
        self.last_index = time.index

    def snapshot(self, start, *, annual_nts_m3_s=None, slon_terminal_m3_s=None):
        """Freeze one coefficient vector before solving an MPC problem."""
        if self.last_index is None or self.last_index != start.index - 1:
            raise ValueError("Value learner must end at the last completed environment step")
        if self.count < self.n_features:
            raise ValueError("Insufficient spin-up transitions for Galerkin fit")
        A = self.A + self.count * self.ridge * np.eye(self.n_features)
        raw_condition = float(np.linalg.cond(self.A))
        theta, condition, clipped = stable_fit(A, self.b, self.condition_cap)
        effective_condition = (
            condition if self.condition_cap is None else min(condition, self.condition_cap)
        )
        components = None
        if self.objective_hybrid:
            # Reproduce the tested hybrid: refit the upstream (first PI) RHS
            # in the nested annual basis; leave all other objectives in SLON.
            components = np.column_stack(
                [stable_fit(A, self.B[:, j], self.condition_cap)[0] for j in range(N_OBJECTIVES)]
            )
            k = N_FORECAST_FEATURES
            upstream, annual_condition, annual_clipped = stable_fit(
                A[:k, :k], self.B[:k, 0], self.condition_cap
            )
            components[:, 0] = 0.0
            components[:k, 0] = upstream
            theta = components.sum(axis=1)
            condition = max(condition, annual_condition)
            raw_condition = max(raw_condition, float(np.linalg.cond(self.A[:k, :k])))
            effective_condition = max(
                effective_condition, min(annual_condition, self.condition_cap)
            )
            clipped += annual_clipped
            components.setflags(write=False)
        if not np.isfinite(theta).all() or not np.isfinite(effective_condition):
            raise ValueError("Nonfinite Galerkin projection")
        theta.setflags(write=False)
        if self.forecast_conditioned:
            slon = slon_terminal_m3_s if self.slon_conditioned else None
            if self.slon_conditioned:
                normalized_slon(slon)
            effective = condition_coefficients(theta, annual_nts_m3_s, slon)
            if not np.isfinite(effective).all():
                raise ValueError("Nonfinite conditioned coefficients")
            effective.setflags(write=False)
            return ValueSnapshot(
                effective,
                self.count,
                condition,
                self.last_index,
                theta,
                float(annual_nts_m3_s),
                raw_condition,
                slon_terminal_m3_s=float(slon) if slon is not None else None,
                effective_condition=effective_condition,
                clipped_directions=clipped,
                component_coefficients=components,
            )
        return ValueSnapshot(
            theta,
            self.count,
            condition,
            self.last_index,
            effective_condition=effective_condition,
            clipped_directions=clipped,
        )

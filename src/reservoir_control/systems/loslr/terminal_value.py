"""Online Galerkin/LSTD terminal value; consumes completed transitions only."""

from dataclasses import dataclass
import numpy as np

N_FEATURES = 7
N_FORECAST_FEATURES = 10


def normalized_supply(annual_nts_m3_s):
    z = (float(annual_nts_m3_s) - 7000.0) / 1000.0
    if not np.isfinite(z):
        raise ValueError("Annual NTS must be finite")
    return z


def forecast_features(level, qm, annual_nts_m3_s):
    z = normalized_supply(annual_nts_m3_s)
    return np.r_[features(level, qm), z, (level - 75.0) * z, z * z]


def condition_coefficients(theta, annual_nts_m3_s):
    z = normalized_supply(annual_nts_m3_s)
    effective = np.array(theta[:7], copy=True)
    effective[0] += theta[7] * z + theta[9] * z * z
    effective[1] += theta[8] * z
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


@dataclass(frozen=True)
class ValueSnapshot:
    coefficients: np.ndarray
    count: int
    condition: float
    last_index: int
    full_coefficients: np.ndarray | None = None
    annual_nts_m3_s: float | None = None
    raw_condition: float | None = None


class OnlineGalerkinValue:
    def __init__(self, gamma=0.98, *, forecast_conditioned=False, ridge=1e-6):
        if not 0.0 < gamma < 1.0:
            raise ValueError("gamma must be in (0, 1)")
        self.gamma = float(gamma)
        self.forecast_conditioned = bool(forecast_conditioned)
        self.ridge = float(ridge) if self.forecast_conditioned else 0.0
        if not np.isfinite(self.ridge) or self.ridge < 0:
            raise ValueError("ridge must be finite and nonnegative")
        self.n_features = N_FORECAST_FEATURES if self.forecast_conditioned else N_FEATURES
        self.A = np.zeros((self.n_features, self.n_features), dtype=np.float64)
        self.b = np.zeros(self.n_features, dtype=np.float64)
        self.count = 0
        self.last_index = None

    def clone(self):
        result = OnlineGalerkinValue(
            self.gamma, forecast_conditioned=self.forecast_conditioned, ridge=self.ridge
        )
        result.A = self.A.copy()
        result.b = self.b.copy()
        result.count = self.count
        result.last_index = self.last_index
        return result

    def observe(
        self, time, level, cost, next_level, *, annual_nts_m3_s=None, next_annual_nts_m3_s=None
    ):
        """Call only AFTER the real simulator has completed this transition."""
        if self.last_index is not None and time.index != self.last_index + 1:
            raise ValueError("Training transitions must be consecutive and chronological")
        if not 1 <= time.period <= 48 or not np.isfinite([level, cost, next_level]).all():
            raise ValueError("Invalid observed transition")
        if self.forecast_conditioned:
            phi = forecast_features(float(level), time.period, annual_nts_m3_s)
            following = forecast_features(
                float(next_level), time.period % 48 + 1, next_annual_nts_m3_s
            )
        else:
            phi = features(float(level), time.period)
            following = features(float(next_level), time.period % 48 + 1)
        self.A += np.outer(phi, phi - self.gamma * following)
        self.b += phi * cost
        self.count += 1
        self.last_index = time.index

    def snapshot(self, start, *, annual_nts_m3_s=None):
        """Freeze one coefficient vector before solving an MPC problem."""
        if self.last_index is None or self.last_index != start.index - 1:
            raise ValueError("Value learner must end at the last completed environment step")
        if self.count < self.n_features:
            raise ValueError("Insufficient spin-up transitions for Galerkin fit")
        # Ridge on the mean projected Bellman system, only in forecast mode.
        A = self.A + self.count * self.ridge * np.eye(self.n_features)
        if np.linalg.matrix_rank(A) != self.n_features:
            raise ValueError("Insufficient independent spin-up transitions for Galerkin fit")
        raw_condition = float(np.linalg.cond(self.A))
        condition = float(np.linalg.cond(A))
        theta = np.linalg.solve(A, self.b)
        if not np.isfinite(theta).all() or not np.isfinite(condition):
            raise ValueError("Nonfinite Galerkin projection")
        theta.setflags(write=False)
        if self.forecast_conditioned:
            effective = condition_coefficients(theta, annual_nts_m3_s)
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
            )
        return ValueSnapshot(theta, self.count, condition, self.last_index)

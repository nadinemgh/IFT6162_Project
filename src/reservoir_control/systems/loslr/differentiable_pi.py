"""Planning-only PI surrogates. Native PI evaluation remains unchanged."""

from functools import lru_cache
from pathlib import Path

import jax.numpy as jnp
import numpy as np
import pandas as pd
from scipy.interpolate import BSpline, PPoly
from scipy.optimize import LinearConstraint, lsq_linear, minimize

# (routing key, original CSV prefix)
UPSTREAM = (("ontLevel", "Ontario"), ("alexbayLevel", "AlexBay"), ("cardinalLevel", "Cardinal"))
DOWNSTREAM = (
    ("lerybeauharnoisLevel", "Beau"),
    ("ptclaireLevel", "PtClaire"),
    ("maskinongeLevel", "Maskinonge"),
    ("lacstpierreLevel", "LacStPierre"),
    ("sorelLevel", "Sorel"),
    ("troisrivieresLevel", "TroisRivieres"),
)
BOATING = (
    ("ontLevel", "Ontario"),
    ("alexbayLevel", "AlexBay"),
    ("ogdensburgLevel", "Ogdensburg"),
    ("brockvilleLevel", "Brockville"),
    ("longsaultLevel", "LongSault"),
    ("ptclaireLevel", "PtClaire"),
    ("varennesLevel", "Varennes"),
    ("sorelLevel", "Sorel"),
)


def _table(levels, values):
    """Sort the original grid; require unique finite levels and costs."""
    x = np.asarray(levels, dtype=np.float64)
    y = np.asarray(values, dtype=np.float64)
    order = np.argsort(x, kind="stable")
    x, y = x[order], y[..., order]
    if x.size < 2 or np.any(np.diff(x) <= 0):
        raise ValueError("PI interpolation needs a strictly increasing grid")
    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ValueError("PI interpolation table contains nonfinite data")
    # Cache NumPy data, not JAX arrays made under a possibly different x64 context.
    return x, y


def _load_raw_pi_tables(native_root):
    """Read the pinned native CSVs once; no native PI calls in the objective."""
    root = Path(native_root) / "objectiveFunctions/legacyPIs/data"
    tables = {}
    for key, name in UPSTREAM + DOWNSTREAM:
        df = pd.read_csv(root / f"coastal{name}StaticImpacts.csv")
        tables["coastal_" + key] = _table(df["waterLevel"], df["buildingsImpacted"])

    # Reconstruct the native dynamic lookup at each static Ontario knot.
    # Preserve the legacy string formatting (including rstrip behavior).
    static = pd.read_csv(root / "coastalOntarioStaticImpacts.csv")
    dynamic = pd.read_csv(root / "coastalOntarioDynamicImpacts.csv")
    lookup = {}
    for key, value in zip(dynamic["matchString"], dynamic["buildingsImpacted"]):
        lookup.setdefault(str(key), float(value))
    levels = static["waterLevel"].to_numpy()
    monthly = np.array(
        [[lookup[f"{str(h).rstrip('.0')}_{month}"] for h in levels] for month in range(1, 13)]
    )
    tables["dynamic_ontLevel"] = _table(levels, monthly)

    for key, name in BOATING:
        df = pd.read_csv(root / f"rb{name}Impacts.csv")
        # Only months 4..11 can have active boating (QM 15..42).
        monthly = np.stack(
            [
                df[str(m)].to_numpy(dtype=np.float64)
                if 4 <= m <= 11
                else np.zeros(len(df), dtype=np.float64)
                for m in range(1, 13)
            ]
        )
        tables["boating_" + key] = _table(df["waterLevel"], monthly)
    return tables


# Fit on z=(h-h_min)/(h_max-h_min), so regularization is dimensionless.
GALERKIN_SMOOTHNESS = 0.001
GALERKIN_CELLS_PER_SPAN = 0.5
GALERKIN_MAX_SPANS = 256


def _fit_galerkin(x, y):
    """Regularized L2 projection of a nearest-neighbor lookup onto cubic splines.

    The reference lookup is constant on the cells bounded by adjacent
    level midpoints. Native pre-rounding, if any, is not included here.
    The first/last three coefficients enforce constant C2 tails.
    Nondecreasing input curves get ordered coefficients; other nonnegative
    curves get a nonnegative coefficient constraint if needed.
    """
    origin = x[0]
    width = x[-1] - origin
    z = (x - origin) / width
    n_spans = int(np.clip(np.ceil((len(x) - 1) / GALERKIN_CELLS_PER_SPAN), 4, GALERKIN_MAX_SPANS))
    breaks = np.linspace(0.0, 1.0, n_spans + 1)
    # Open cubic knot vector; all interior knots are simple.
    knots = np.r_[np.zeros(4), breaks[1:-1], np.ones(4)]
    n_basis = len(knots) - 4
    basis = BSpline(knots, np.eye(n_basis), 3)

    # Split at BOTH spline knots and lookup discontinuities.
    midpoints = (z[:-1] + z[1:]) / 2.0
    edges = np.unique(np.r_[breaks, midpoints])
    left, right = edges[:-1], edges[1:]
    nodes, weights = np.polynomial.legendre.leggauss(4)
    half = (right - left) / 2.0
    points = ((right + left)[:, None] / 2.0 + half[:, None] * nodes).ravel()
    w = (half[:, None] * weights).ravel()
    values = np.atleast_2d(y)
    target = values[:, np.searchsorted(midpoints, points)].T

    B = basis(points)
    D2 = basis(points, nu=2)
    # Curvature penalty scaled by the fourth power of the knot spacing.
    alpha = GALERKIN_SMOOTHNESS / n_spans**4
    A = B.T @ (w[:, None] * B)
    R = D2.T @ (w[:, None] * D2)
    b = B.T @ (w[:, None] * target)
    H = A + alpha * R

    # Exact native endpoint values and zero first/second derivatives there.
    # For an open cubic spline these conditions fix the first/last 3 coefficients.
    theta = np.zeros((n_basis, len(values)), dtype=np.float64)
    theta[:3] = values[:, 0]
    theta[-3:] = values[:, -1]
    fixed = np.r_[0:3, n_basis - 3 : n_basis]
    free = np.arange(3, n_basis - 3)
    Hff = H[np.ix_(free, free)]
    Hfc = H[np.ix_(free, fixed)]
    theta[free] = np.linalg.solve(Hff, b[free] - Hfc @ theta[fixed])

    # Constrained Galerkin: monotone input curves must remain monotone.
    # Ordered cubic B-spline coefficients are sufficient for c'(z) >= 0.
    # Keep the fixed endpoint coefficients; normalize the free variables
    # and the functional for numerical conditioning of the offline QP.
    monotone = np.all(np.diff(values, axis=1) >= 0.0, axis=1)
    D = np.diff(np.eye(len(free)), axis=0)
    order_constraint = LinearConstraint(D, 0.0, np.inf) if len(D) else None
    Q = n_spans * Hff
    for m in np.flatnonzero(monotone):
        lo, hi = values[m, 0], values[m, -1]
        span = hi - lo
        if span == 0.0:
            theta[:, m] = lo
            continue
        if np.all(np.diff(theta[:, m]) >= 0.0):
            continue  # Unconstrained minimizer is already feasible.
        fixed_term = Hfc @ theta[fixed, m]
        r = n_spans * (b[free, m] - fixed_term - Hff @ np.full(len(free), lo)) / span
        initial = np.sort(np.clip((theta[free, m] - lo) / span, 0.0, 1.0))
        result = minimize(
            lambda v: 0.5 * v @ Q @ v - r @ v,
            initial,
            jac=lambda v: Q @ v - r,
            method="SLSQP",
            bounds=[(0.0, 1.0)] * len(free),
            constraints=[] if order_constraint is None else [order_constraint],
            options={"ftol": 1e-13, "maxiter": 1000},
        )
        v = result.x
        if (
            not result.success
            or not np.all(np.isfinite(v))
            or np.min(np.diff(np.r_[0.0, v, 1.0])) < -1e-9
        ):
            raise RuntimeError(f"Monotone Galerkin fit failed: {result.message}")
        # Remove only floating-point feasibility residuals after the QP.
        v = np.maximum.accumulate(np.clip(v, 0.0, 1.0))
        theta[free, m] = lo + span * v

    # Nonmonotone, nonnegative curves (e.g. boating): enforce nonnegativity
    # if necessary, without imposing an artificial monotone profile.
    negative = (~monotone) & (values.min(axis=1) >= 0.0) & (theta.min(axis=0) < 0.0)
    if np.any(negative):
        sw = np.sqrt(w)[:, None]
        design = np.vstack((sw * B, np.sqrt(alpha) * sw * D2))
        rhs = np.vstack((sw * target, np.zeros_like(target)))
        for m in np.flatnonzero(negative):
            cost_scale = max(1.0, np.max(np.abs(values[m])))
            residual = (rhs[:, m] - design[:, fixed] @ theta[fixed, m]) / cost_scale
            result = lsq_linear(design[:, free], residual, bounds=(0.0, np.inf), tol=1e-12)
            if not result.success:
                raise RuntimeError(f"Nonnegative Galerkin fit failed: {result.message}")
            theta[free, m] = result.x * cost_scale

    # Convert to local cubic coefficients for fast JAX evaluation.
    # PPoly coefficients are in descending powers of z-breaks[i].
    coeff = np.stack(
        [
            PPoly.from_spline((knots, theta[:, m], 3)).c[:, 3 : 3 + n_spans].T
            for m in range(len(values))
        ]
    )
    if y.ndim == 1:
        coeff = coeff[0]
    return np.asarray(origin), np.asarray(width), breaks, coeff


@lru_cache(maxsize=4)
def load_pi_tables(native_root):
    """Fit each PI table once, outside JAX and outside the MPC solve."""
    return {k: _fit_galerkin(x, y) for k, (x, y) in _load_raw_pi_tables(native_root).items()}


def _interp(level, table, month=None):
    """Evaluate the Galerkin spline using local cubic Horner evaluation."""
    origin, width, breaks, coeff = map(jnp.asarray, table)
    if month is not None:
        coeff = coeff[month - 1]
    z = jnp.clip((level - origin) / width, 0.0, 1.0)
    i = jnp.clip(jnp.searchsorted(breaks, z, side="right") - 1, 0, len(breaks) - 2)
    a, b, c, d = coeff[i]
    t = z - breaks[i]
    return ((a * t + b) * t + c) * t + d


def galerkin_diagnostics(native_root):
    """Compare each fit with its nearest-cell target; dense-grid diagnostics."""
    raw = _load_raw_pi_tables(native_root)
    fits = load_pi_tables(native_root)
    rows = []
    for key, (x, y) in raw.items():
        origin, width, breaks, coeff = fits[key]
        z = np.linspace(0.0, 1.0, max(4001, 40 * len(x)))
        grid = origin + width * z
        idx = np.searchsorted((x[:-1] + x[1:]) / 2.0, grid)
        for m, (values, cubic) in enumerate(
            zip(np.atleast_2d(y), coeff if y.ndim > 1 else coeff[None])
        ):
            prediction = PPoly(cubic.T, breaks)(z)
            error = prediction - values[idx]
            cost_range = float(np.ptp(values))
            monotone = np.all(np.diff(values) >= 0.0)
            rows.append(
                {
                    "table": key,
                    "month": m + 1 if y.ndim > 1 else 0,
                    "rmse": np.sqrt(np.mean(error**2)),
                    "max_abs_error": np.max(np.abs(error)),
                    "rmse_over_range": np.sqrt(np.mean(error**2)) / cost_range
                    if cost_range
                    else 0.0,
                    "min_fit": prediction.min(),
                    "min_native": values.min(),
                    "max_fit": prediction.max(),
                    "max_native": values.max(),
                    "monotone_native": monotone,
                    "max_decrease": max(0.0, -np.diff(prediction).min()),
                }
            )
    return pd.DataFrame(rows)


def upstream_coastal(levels, month, tables):
    static = sum(_interp(levels[k], tables["coastal_" + k]) for k, _ in UPSTREAM)
    return static + _interp(levels["ontLevel"], tables["dynamic_ontLevel"], month)


def downstream_coastal(levels, tables):
    return sum(_interp(levels[k], tables["coastal_" + k]) for k, _ in DOWNSTREAM)


def recreational_boating(levels, qm, month, tables):
    total = sum(_interp(levels[k], tables["boating_" + k], month) for k, _ in BOATING)
    return jnp.where((qm >= 15) & (qm <= 42), total, 0.0)


OPG_PRICE = (
    61.92,
    62.4,
    62.67,
    62.78,
    62.66,
    62.26,
    61.48,
    60.34,
    58.91,
    57.25,
    55.34,
    52.95,
    50.41,
    48.13,
    46.39,
    44.79,
    43.59,
    43.19,
    44.07,
    46.49,
    49.62,
    52.53,
    54.4,
    55.64,
    56.51,
    57.18,
    57.83,
    58.58,
    59.08,
    59.0,
    57.9,
    55.56,
    52.71,
    50.19,
    48.69,
    47.72,
    47.25,
    47.36,
    48.22,
    50.11,
    52.5,
    54.75,
    56.34,
    57.54,
    58.51,
    59.38,
    60.22,
    61.0,
)

NYPA_PRICE = (
    55.56,
    57.39,
    59.65,
    60.7,
    60.74,
    60.33,
    59.94,
    58.93,
    58.61,
    57.66,
    56.3,
    54.6,
    52.52,
    49.82,
    48.4,
    47.75,
    47.04,
    45.86,
    43.71,
    42.76,
    42.47,
    42.44,
    44.26,
    46.6,
    48.43,
    50.19,
    53.84,
    57.7,
    57.53,
    57.71,
    56.14,
    53.05,
    50.69,
    49.96,
    50.1,
    51.15,
    51.02,
    52.63,
    54.32,
    55.34,
    54.32,
    52.94,
    52.99,
    54.33,
    55.57,
    55.41,
    54.74,
    50.36,
)

NIAGARA_BASIN = (
    87.78,
    87.78,
    87.78,
    87.78,
    79.29,
    79.29,
    79.29,
    79.29,
    99.11,
    99.11,
    99.11,
    99.11,
    -8.5,
    -8.5,
    -8.5,
    -8.5,
    -116.1,
    -116.1,
    -116.1,
    -116.1,
    -127.43,
    -127.43,
    -127.43,
    -127.43,
    -124.59,
    -124.59,
    -124.59,
    -124.59,
    -127.43,
    -127.43,
    -127.43,
    -127.43,
    -118.93,
    -118.93,
    -118.93,
    -118.93,
    -116.1,
    -116.1,
    -116.1,
    -116.1,
    -96.28,
    -96.28,
    -96.28,
    -96.28,
    -33.98,
    -33.98,
    -33.98,
    -33.98,
)

SCENIC_FLOW = (
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2258.740463,
    2140.753602,
    2140.753602,
    2140.753602,
    2140.753602,
    2140.753602,
    2140.753602,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
    1432.832438,
)


def hydropower(qm, q, erie_out, h, headwater, tailwater):
    """Original energy-value equations in JAX; q in native flow units."""
    dtype = jnp.result_type(q, h)
    opg_price = jnp.asarray(OPG_PRICE, dtype=dtype)[qm - 1]
    nypa_price = jnp.asarray(NYPA_PRICE, dtype=dtype)[qm - 1]
    basin = jnp.asarray(NIAGARA_BASIN, dtype=dtype)[qm - 1]
    scenic = jnp.asarray(SCENIC_FLOW, dtype=dtype)[qm - 1]
    units = 16.0
    hours = 24.0 * 7.609
    flow = q * 10.0 / 2.0
    head = jnp.where(headwater - tailwater < 15.0, 0.0, headwater - tailwater)

    b = jnp.minimum(head, 26.9723842267373)
    best_flow = -0.200768589170985 * b**2 + 11.2212829453861 * b + 137.103100753584
    best_eff = -0.0000507474686395653 * b**2 + 0.0114091120517272 * b - 0.0358835196134448
    m = jnp.minimum(head, 25.8632227463708)
    max_flow = 0.0349958407611678 * m**2 + 1.81520817689294 * m + 248.145236417559
    max_eff = 0.0000476160776591079 * m**2 + 0.00547943539251766 * m + 0.0430730607896427
    class1, class2 = units * best_flow, units * max_flow
    # Protect the inactive interpolation branch at a degenerate capacity.
    denom = units * (max_flow - best_flow)
    denom = jnp.where(denom == 0, 1.0, denom)
    opg_mid = flow * (best_eff + (max_eff - best_eff) * (flow - class1) / denom)
    opg = jnp.where(
        flow < class1, best_eff * flow, jnp.where(flow > class2, max_eff * class2, opg_mid)
    )

    nypa_max = 73.3668 + 15.6074 * head - 0.235229 * head**2
    per_unit = flow / units
    nypa_low = 0.00981 * flow * head * (0.7231 + 0.0141374 * head - 0.000269745 * head**2)
    nypa_high = units * (-29.4562 + 4.10228 * head - 0.014773 * head**2)
    nypa_mid = 0.00981 * flow * head * (
        0.723104 + 0.0141374 * head - 0.000269745 * head**2
    ) + units * (
        -30.6239
        - 1.04109 * head
        + (0.380326 + 0.00415784 * head) * per_unit
        - 0.00103134 * per_unit**2
    )
    nypa = jnp.where(
        per_unit <= 250.0, nypa_low, jnp.where(per_unit > nypa_max, nypa_high, nypa_mid)
    )

    # Niagara River (same native seasonal flows and price schedules).
    nf = erie_out - basin - 195.39
    ft = 0.3048
    opg_share = 0.5 * (nf - scenic - 1900 * ft**3)
    nypa_share = 0.5 * (nf - scenic + 1900 * ft**3)
    p = nf / (1000 * ft**3) - 140
    t1 = 246.0663 + 0.0245372 * p + 0.0000845267 * p**2 + 0.000000209902 * p**3
    t2 = 247.7059 + 0.021292 * p + 0.0000855841 * p**2 + 0.00000021885 * p**3
    beck_tw = ft * (t1 + (t2 - t1) * ((h / ft - 244) / 2))
    opg_niagara = (
        jnp.minimum(opg_share, 2270) * (23 / ft**3) / 1000 * ((538 * ft) - beck_tw) / (290.9 * ft)
    )
    moses_tw = ft * (65.7001 + 0.000050985 * (nf * 35.3147) + 0.712332 * (h / ft))
    n = jnp.minimum(nypa_share, 2860) * 35.3147
    nypa_niagara = (
        n * 62.4 * ((561.5 - (n / 1000) ** 2 / 420) - moses_tw / ft) * 0.92 * 1.356 * 1e-6
    )
    peaking = jnp.clip(1.0 - (q - 708.0) / (793.0 - 708.0), 0.0, 1.0) * 7.609 * 50000
    return hours * ((opg + opg_niagara) * opg_price + (nypa + nypa_niagara) * nypa_price) + peaking


def stage_indicators(h, q, qm, erie_out, routing, tables):
    levels = {**routing, "ontLevel": h}
    month = (qm - 1) // 4 + 1
    return jnp.stack(
        (
            upstream_coastal(levels, month, tables),
            downstream_coastal(levels, tables),
            -hydropower(qm, q, erie_out, h, levels["saundershwLevel"], levels["saunderstwLevel"]),
            recreational_boating(levels, qm, month, tables),
        )
    )

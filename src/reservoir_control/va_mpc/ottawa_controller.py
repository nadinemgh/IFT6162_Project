"""Ottawa MPC using the native hard-constrained QP.

Uses reservoir_control.systems.ottawa for optimization and
JAX condensation for implicit differentiation of the optimal response.
"""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import nnls

from reservoir_control.systems.ottawa.hard_follower import (
    FollowerTolerances,
    HardFollowerResult,
    solve_hard_follower,
)
from reservoir_control.va_mpc.ottawa.constraints import Sensitivity, response_sensitivity
from reservoir_control.va_mpc.ottawa.objective import prepare, qp_arrays
from reservoir_control.va_mpc.utils import enable_x64


@dataclass(frozen=True)
class ShootingPlan:
    result: HardFollowerResult
    slon_m3_s: np.ndarray | None = None
    arrivals_m3_s: np.ndarray | None = None
    multipliers: np.ndarray | None = None
    sensitivity: Sensitivity | None = None

    @property
    def success(self):
        return self.result.success


class RecedingHorizonShooting:
    def __init__(self, tolerances=FollowerTolerances()):
        self.tolerances = tolerances
        self.last_audit = {}

    def plan(self, p, *, differentiate=True):
        # Solve the native Ottawa QP.
        result = solve_hard_follower(p, self.tolerances)

        self.last_audit = dict(status=result.status, residuals=result.residuals)

        if not result.success:
            return ShootingPlan(result)

        # Route optimal releases downstream.
        r = np.asarray(result.release_m3_s)
        arrivals = np.asarray(p.routing_matrix) @ r + p.in_transit_contribution_m3_s
        slon = arrivals + p.other_downstream_m3_s

        if not differentiate:
            self.last_audit["sensitivity_status"] = "disabled"
            return ShootingPlan(result, slon, arrivals)

        # Condense the same QP for differentiation.
        with enable_x64(True):
            H, g, A, b = map(np.asarray, qp_arrays(prepare(p)))

        x = r / p.flow_scale_m3_s
        slack = b - A @ x
        active = np.flatnonzero(slack <= 2e-6)
        dual = np.zeros(len(b))

        try:
            # Recover nonnegative active KKT multipliers.
            if len(active):
                dual[active], _ = nnls(A[active].T, -(H @ x + g))

            stationarity = np.max(np.abs(H @ x + g + A.T @ dual))
            complementarity = np.max(np.abs(dual * slack))

            self.last_audit.update(
                reconstructed_stationarity=float(stationarity),
                reconstructed_complementarity=float(complementarity),
            )

            if (
                not np.isfinite([stationarity, complementarity]).all()
                or max(stationarity, complementarity) > self.tolerances.normalized_kkt
            ):
                sens = Sensitivity(
                    None, None, tuple(map(int, active)), "Invalid reconstructed KKT point"
                )
            else:
                sens = response_sensitivity(p, H, A, b, x, dual)

        except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
            dual = None
            sens = Sensitivity(None, None, tuple(map(int, active)), str(exc))

        self.last_audit["sensitivity_status"] = sens.reason

        return ShootingPlan(result, slon, arrivals, dual, sens)

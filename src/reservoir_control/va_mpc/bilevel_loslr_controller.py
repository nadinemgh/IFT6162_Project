"""VA-MPC with an endogenous, native Ottawa best response."""

from dataclasses import replace
from functools import cache
from math import ceil

import numpy as np
from scipy.optimize import linprog

from reservoir_control.systems.loslr.physics import CONVERSION, FLOW_SCALE
from reservoir_control.va_mpc.loslr.constraints import N_CONSTRAINTS
from reservoir_control.va_mpc.loslr_controller import VAMPC, metrics, metrics_jacobian
from reservoir_control.va_mpc.ottawa.objective import prepare, qp_arrays
from reservoir_control.va_mpc.ottawa_controller import RecedingHorizonShooting
from reservoir_control.va_mpc.utils import enable_x64, objective_inputs, physics_inputs, with_slon


class CoupledInfeasible(RuntimeError):
    """No native-admissible coupled commitment was found."""


class BVAMPC(VAMPC):
    """Share the Ontario planner; only the downstream response is endogenous."""

    def __init__(self, model, learner, tolerance, *, settings=None, maxiter=100):
        super().__init__(model, learner, fallback_on_failure=True, settings=settings)
        self.ottawa = RecedingHorizonShooting(tolerance)
        self.tolerance = tolerance
        self.maxiter = maxiter
        self.selected = None

    def capped(self, base, problem, u):
        """Original native F ceiling (coupled_forecast.forecast_f_ceiling)."""
        schedule = np.asarray(base.ontario_executable_release_m3_s, float).copy()
        schedule[: len(u)] = (u / FLOW_SCALE) * FLOW_SCALE
        caps = np.asarray(base.downstream_capacity_m3_s, float).copy()
        h = problem.initial_state.level_m
        tiers = (
            (75.30, 22.10, 11523.848),
            (75.37, 22.20, 11885.486),
            (75.50, 22.33, 12362.610),
            (75.60, 22.40, 12622.784),
            (np.inf, 22.48, 12922.906),
        )
        for j, (d, _) in enumerate(problem.stages):
            q, r = schedule[j], d.pointe_claire_roughness
            _, stage, c = next(tier for tier in tiers if h < tier[0])
            stage_cap = 604.0 / r * (stage + 0.005 - 16.57) ** (1 / 0.58)
            release_cap = c / r + q - FLOW_SCALE * (ceil(q / FLOW_SCALE) - 0.5)
            caps[j] = min(caps[j], max(stage_cap, release_cap) - 1e-4)
            h += self.model.reference.utils.round_d(
                (d.forecast.nts_m3_s[0] / FLOW_SCALE - q / FLOW_SCALE) / CONVERSION, 6
            )
        return replace(
            base, ontario_executable_release_m3_s=tuple(schedule), downstream_capacity_m3_s=caps
        )

    @staticmethod
    def phase_margin(p):
        """Maximum common downstream slack; other Ottawa limits stay hard."""
        _, _, A, b = map(np.asarray, qp_arrays(prepare(p)))
        h = len(p.duration_seconds)
        col = np.r_[np.zeros(4 * h), np.ones(h)]
        fit = linprog(
            np.r_[np.zeros(h), -1.0],
            A_ub=np.column_stack((A, col)),
            b_ub=b,
            bounds=[(None, None)] * (h + 1),
            method="highs",
            options=dict(primal_feasibility_tolerance=1e-9, dual_feasibility_tolerance=1e-9),
        )
        if not fit.success:
            reason = (
                "Structural Ottawa infeasibility" if fit.status == 2 else "Ottawa domain LP failure"
            )
            raise CoupledInfeasible(f"{reason}: {fit.message}")
        return float(fit.x[-1]), -np.asarray(fit.ineqlin.marginals[4 * h :])

    def plan(self, initial, decision, start, *, follower_problem):
        self.selected = None
        self.last_audit = {}
        with enable_x64(True):
            n = min(4, len(follower_problem.duration_seconds))
            problem = self.prepare(initial, decision, start, horizon=n)
            # The same VA-MPC planner provides the first seed; no second reference planner.
            nominal = np.clip(
                follower_problem.net_inflow_m3_s,
                follower_problem.release_minimum_m3_s,
                follower_problem.release_maximum_m3_s,
            )
            slon = (
                follower_problem.routing_matrix @ nominal
                + follower_problem.in_transit_contribution_m3_s
                + follower_problem.other_downstream_m3_s
            )[:n]
            problem = with_slon(problem, slon)
            seed_plan = super().optimize(problem)
            return self.optimize_coupled(problem, follower_problem, seed_plan)

    def optimize_coupled(self, problem, base, seed_plan):
        n = len(problem.stages)
        scale, fac = self.scale, self.scale / FLOW_SCALE
        inputs = objective_inputs(self.model, self.settings, problem, physics_inputs(problem))
        room = (
            np.asarray(base.downstream_capacity_m3_s)[:n]
            - np.asarray(base.other_downstream_m3_s)[:n]
        )
        if np.any(room < 0):
            raise CoupledInfeasible("Background flow exceeds downstream capacity")
        upper = room / scale
        bounds = list(zip(np.zeros(n), upper))
        best = None
        backup = None
        calls = 0
        kkt_jacobians = 0
        fd_jacobians = 0

        def capped(z):
            return self.capped(base, problem, scale * np.asarray(z))

        @cache
        def trial(key):
            nonlocal best, backup, calls
            z = np.asarray(key)
            p = capped(z)
            margin, dual = self.phase_margin(p)
            response = self.ottawa.plan(p)
            calls += 1
            if not response.success:
                # A failed lower-level solve is never a candidate for execution.
                violation = max(1e-6, -margin)
                return (
                    np.r_[
                        1e4 + 1e4 * violation, margin + 1e-9, np.full(N_CONSTRAINTS * n, -violation)
                    ],
                    p,
                    response,
                    dual,
                )
            q = np.asarray(p.ontario_executable_release_m3_s)[:n]
            s = np.asarray(response.slon_m3_s)[:n]
            v = np.asarray(metrics(q, s, *inputs), float)
            values = np.r_[v[:2].sum(), margin + 1e-9, v[2:] / fac]
            if not np.isfinite(values).all():
                raise CoupledInfeasible("Nonfinite coupled Ontario metrics")
            # Native forecast execution must reproduce the commitment (no silent clipping).
            if values[0] < min(best[0] if best else np.inf, backup[0] if backup else np.inf) or (
                values[1:].min() >= -1e-7 and (best is None or values[0] < best[0])
            ):
                coupled = with_slon(problem, s)
                try:
                    plan = self.evaluate_sequence(q, coupled, direct=True)
                    self._check_finite_plan(plan)
                    executed = np.array([step.release_m3_s for step in plan.steps])
                    if np.max(np.abs(executed - q)) <= self.tolerance.flow_m3_s:
                        candidate = (values[0], plan, p, response)
                        if backup is None or candidate[0] < backup[0]:
                            backup = candidate
                        if values[1:].min() >= -1e-7 and (best is None or candidate[0] < best[0]):
                            best = candidate
                except (ValueError, ArithmeticError, RuntimeError):
                    pass
            return values, p, response, dual

        def get(z):
            return trial(tuple(np.asarray(z, float)))

        def finite_jac(z, value):
            nonlocal fd_jacobians
            fd_jacobians += 1
            D = np.zeros((len(value), n))
            for j in range(n):
                step = np.zeros(n)
                step[j] = 1e-4  # 0.1 m3/s
                plus = get(z + step) if z[j] + step[j] <= upper[j] else None
                minus = get(z - step) if z[j] - step[j] >= 0 else None
                if plus is not None and minus is not None and plus[2].success and minus[2].success:
                    D[:, j] = (plus[0] - minus[0]) / (2 * step[j])
                elif plus is not None and (minus is None or plus[2].success == get(z)[2].success):
                    D[:, j] = (plus[0] - value) / step[j]
                elif minus is not None:
                    D[:, j] = (value - minus[0]) / step[j]
            return D

        @cache
        def derivative(key):
            nonlocal kkt_jacobians
            z = np.asarray(key)
            v, p, response, dual = get(z)
            sens = response.sensitivity
            if not response.success or sens is None or not sens.valid:
                return finite_jac(z, v)
            # d(C-u)/dz, including candidate-dependent native F ceiling.
            C = np.asarray(p.downstream_capacity_m3_s)
            D = np.zeros((len(C), n))
            for j in range(n):
                step = np.zeros(n)
                step[j] = 1e-5
                if z[j] < step[j] or z[j] + step[j] > upper[j]:
                    return finite_jac(z, v)
                left = (C - np.asarray(capped(z - step).downstream_capacity_m3_s)) / step[j]
                right = (np.asarray(capped(z + step).downstream_capacity_m3_s) - C) / step[j]
                if not np.allclose(left, right, rtol=1e-4, atol=1e-3):
                    return finite_jac(z, v)
                D[:, j] = (left + right) / 2
            D[:n] -= scale * np.eye(n)
            ds = -sens.slon_jacobian[:n] @ D
            q = np.asarray(p.ontario_executable_release_m3_s)[:n]
            du, dslon = map(np.asarray, metrics_jacobian(q, response.slon_m3_s[:n], *inputs))
            total = du * scale + dslon @ ds
            jac = np.vstack((total[:2].sum(axis=0), dual @ D / p.flow_scale_m3_s, total[2:] / fac))
            if not np.isfinite(jac).all():
                return finite_jac(z, v)
            kkt_jacobians += 1
            return jac

        def jac(z):
            return derivative(tuple(np.asarray(z, float)))

        # Single VA seed plus a deterministic Plan 2014 backup if no native point is found.
        seed = np.clip(np.array([s.release_m3_s for s in seed_plan.steps]) / scale, 0, upper)
        get(seed)
        fit = self.solve_controls(
            lambda z: (get(z)[0][0], jac(z)[0]),
            lambda z: get(z)[0][1:],
            lambda z: jac(z)[1:],
            seed,
            bounds,
            self.maxiter,
        )
        if np.isfinite(fit.x).all():
            get(np.clip(fit.x, 0, upper))
        if best is None and backup is None:
            rule = self.evaluate_sequence(None, problem)
            get(np.clip(np.array([s.release_m3_s for s in rule.steps]) / scale, 0, upper))
        selected = best if best is not None else backup
        if selected is None:
            raise CoupledInfeasible("No native-admissible coupled schedule; no release executed")
        value, plan, p, response = selected
        self.selected = p, response
        self.last_audit = dict(
            solver_success=bool(fit.success),
            solver_message=str(fit.message),
            solver_iterations=int(fit.nit),
            follower_solves=calls,
            kkt_jacobians=kkt_jacobians,
            fd_jacobians=fd_jacobians,
            fallback_used=best is None,
            plan_source="native_backup" if best is None else "coupled_slsqp",
            surrogate_objective=value,
            projected_objective=plan.objective,
            sensitivity_status=response.sensitivity.reason if response.sensitivity else None,
        )
        return plan

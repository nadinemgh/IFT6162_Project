from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Protocol, Sequence

import jax
import jax.numpy as jnp
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from reservoir_control.controllers.mpc.kkt import (
    BV7_LIMIT_NAMES,
    CONSTRAINT_NAMES,
    N_CONSTRAINTS,
    constraint_jacobian,
    rollout_diagnostics,
)
from reservoir_control.controllers.mpc.kkt import constraints as analytical_constraints
from reservoir_control.systems.loslr.differentiable_objective import objective_value_and_grad


class PreparedProblem(Protocol):
    initial_plan: Any
    stages: Sequence[Any]


class PlanningAdapter(Protocol):
    def prepare(self, initial, decision, start) -> PreparedProblem: ...
    def expand(self, path, stage, *, final: bool, problem: PreparedProblem) -> Iterable[Any]: ...
    def rank(self, path) -> tuple: ...


class RecedingHorizonSearch:
    """Original beam search, unchanged."""

    def __init__(self, adapter: PlanningAdapter, *, beam_width: int = 12):
        if isinstance(beam_width, bool) or not isinstance(beam_width, int) or beam_width < 1:
            raise ValueError("Beam width must be a positive integer")
        self.adapter = adapter
        self.beam_width = beam_width

    def plan(self, initial, decision, start):
        problem = self.adapter.prepare(initial, decision, start)
        if not problem.stages:
            raise ValueError("At least one forecast stage is required")
        paths = [problem.initial_plan]
        for depth, stage in enumerate(problem.stages, start=1):
            candidates = [
                candidate
                for path in paths
                for candidate in self.adapter.expand(
                    path, stage, final=depth == len(problem.stages), problem=problem
                )
            ]
            if not candidates:
                raise RuntimeError("The planning adapter produced no candidate schedules")
            paths = sorted(candidates, key=self.adapter.rank)[: self.beam_width]
        return paths[0]


class RecedingHorizonShooting:
    """Optimize a piecewise-differentiable PI surrogate using exact branch derivatives."""

    def __init__(
        self,
        adapter,
        *,
        scale=100.0,
        constraint_buffer_native=0.0,
        audit_native=False,
        fallback_on_failure=False,
    ):
        self.adapter = adapter
        self.audit_native = bool(audit_native)
        self.fallback_on_failure = bool(fallback_on_failure)
        self.last_audit = {}
        self.scale = float(scale)
        self.constraint_buffer_native = float(constraint_buffer_native)
        if not np.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("scale must be positive and finite")
        if self.constraint_buffer_native != 0.0:
            raise ValueError(
                "Bv7 is now regulated in the transition; use constraint_buffer_native=0"
            )

    def _fallback_plan(self, problem):
        """Explicit reference-policy fallback; use only decision-time forecasts."""
        from reservoir_control.systems.loslr.planning import MPCPlan

        state = problem.initial_state
        actions, steps = [], []
        pi_cost, max_excess, total_excess = 0.0, 0.0, 0.0
        for estimate, time in problem.stages:
            action = self.adapter.rule.action(state, estimate.forecast, time)
            step = self.adapter.forecast_step(state, action, estimate, time, project=True)
            pi_cost += self.adapter.stage_cost(state, step, estimate, time)
            up = max(0.0, step.state.level_m - self.adapter.settings.ontario_max_m)
            down = max(0.0, step.pointe_claire_m - self.adapter.settings.pointe_claire_max_m)
            max_excess = max(max_excess, up, down)
            total_excess += up + down
            actions.append(action)
            steps.append(step)
            state = step.state
        return MPCPlan(
            tuple(actions),
            tuple(steps),
            0.0,
            self.adapter.terminal_cost(state, problem),
            max_excess,
            total_excess,
            pi_cost,
        )

    def plan(self, initial, decision, start):
        problem = self.adapter.prepare(initial, decision, start)
        horizon = len(problem.stages)
        if horizon == 0:
            raise ValueError("At least one forecast stage is required")

        self.last_audit = {}

        physics_inputs = self.adapter.physics_inputs(problem)
        objective_inputs = self.adapter.objective_inputs(problem, physics_inputs)
        scale = self.scale
        x0 = np.zeros(horizon, dtype=np.float64)

        # Only Q, S and P remain hard constraints. Bv7 resolves I/L/M/J/F
        # inside the rollout, so do not tighten or enforce their raw margins.
        buffer = np.zeros(N_CONSTRAINTS * horizon, dtype=np.float64)

        @lru_cache(maxsize=128)
        def evaluate_objective(adjustments):
            value, gradient = objective_value_and_grad(
                jnp.asarray(adjustments, dtype=jnp.float64), *objective_inputs
            )
            return float(value), np.asarray(gradient, dtype=np.float64)

        def objective(u):
            return evaluate_objective(tuple(u))[0]

        def objective_jac(u):
            return evaluate_objective(tuple(u))[1]

        def constraints(u):
            return np.asarray(analytical_constraints(jnp.asarray(u), *physics_inputs))

        def constraints_jac(u):
            return np.asarray(constraint_jacobian(jnp.asarray(u), *physics_inputs))

        with jax.experimental.enable_x64():
            initial_surrogate = objective(x0)
            initial_gradient = objective_jac(x0)
            jax_margins = constraints(x0)
            jax_jacobian = constraints_jac(x0)
            if (
                jax_margins.shape != (N_CONSTRAINTS * horizon,)
                or jax_jacobian.shape != (N_CONSTRAINTS * horizon, horizon)
                or not all(
                    np.all(np.isfinite(v))
                    for v in (initial_surrogate, initial_gradient, jax_margins, jax_jacobian)
                )
            ):
                raise ValueError("Invalid initial analytical objective or constraint derivatives")

            result = minimize(
                lambda z: objective(scale * z),
                x0=x0 / scale,
                jac=lambda z: scale * objective_jac(scale * z),
                constraints=[
                    {
                        "type": "ineq",
                        "fun": lambda z: constraints(scale * z) - buffer,
                        "jac": lambda z: scale * constraints_jac(scale * z),
                    }
                ],
                method="SLSQP",
                options={"maxiter": 200, "ftol": 1e-9},
            )
            optimized_u = scale * result.x
            optimized_surrogate = objective(optimized_u)
            grad_J = objective_jac(optimized_u)
            analytical_margins = constraints(optimized_u)
            Dg = constraints_jac(optimized_u)
            levels, releases, _, requests, raw_margins = rollout_diagnostics(
                jnp.asarray(optimized_u), *physics_inputs
            )
            lam = getattr(result, "multipliers", None)
            # Diagnostics only: SLSQP multipliers are QP approximations.
            stationarity = None if lam is None else grad_J - Dg.T @ lam
            complementarity = None if lam is None else lam * (analytical_margins - buffer)

        # Nonfinite results are not accepted, even in audit mode.
        if not all(
            np.all(np.isfinite(v))
            for v in (
                optimized_u,
                optimized_surrogate,
                analytical_margins,
                grad_J,
                Dg,
                levels,
                releases,
                requests,
                raw_margins,
            )
        ):
            raise RuntimeError("Nonfinite analytical optimization result")

        tightened = analytical_margins - buffer
        solver_ok = bool(result.success and np.min(tightened) >= -1e-5)
        self.last_audit = dict(
            solver_success=solver_ok,
            solver_message=str(result.message),
            solver_iterations=int(result.nit),
            min_tightened_margin=float(np.min(tightened)),
            analytical_failed_margins=None
            if solver_ok
            else {
                f"{lead + 1}:{name}": float(tightened[lead * N_CONSTRAINTS + c])
                for lead in range(horizon)
                for c, name in enumerate(CONSTRAINT_NAMES)
            },
            fallback_used=False,
            plan_source="optimized",
        )
        if not solver_ok:
            if not self.fallback_on_failure:
                raise RuntimeError(
                    f"Analytical optimization failed: {result.message}; "
                    f"min margin={np.min(tightened)}"
                )
            self.last_audit.update(fallback_used=True, plan_source="rule_curve_fallback")
            plan = self._fallback_plan(problem)
            self._check_finite_plan(plan)
            return plan

        # Execute the same controls through native Bv7 in BOTH controller modes.
        # Native simultaneous request margins are diagnostics, never feasibility tests.
        projected = self.adapter.evaluate_sequence(optimized_u, problem, constrained=False)
        self._check_finite_plan(projected)
        level_difference = np.array([s.state.level_m for s in projected.steps]) - np.asarray(levels)
        release_difference = (
            np.array([s.release_m3_s for s in projected.steps]) - np.asarray(releases) * 10
        )
        analytical = np.asarray(raw_margins)
        trace_dir = Path("results/debug/constraint_trace")
        trace_dir.mkdir(parents=True, exist_ok=True)
        records = []
        state = problem.initial_state
        native_raw = []
        for t, (estimate, time) in enumerate(problem.stages):
            action = projected.actions[t]
            step = projected.steps[t]
            limits = self.adapter.model.release_limits(state, action, time, decision=estimate)
            raw = self.adapter.model.constraint_margins(state, action, estimate, time)
            native_raw.extend(raw)
            # Validate against native regulation, NOT the raw simultaneous bounds.
            np.testing.assert_allclose(step.release_m3_s, limits["ontFlow"] * 10, atol=1e-4, rtol=0)
            for c, name in enumerate(BV7_LIMIT_NAMES):
                records.append(
                    {
                        "year": start.year,
                        "qm": start.period,
                        "forecast_year": time.year,
                        "forecast_qm": time.period,
                        "lead": t + 1,
                        "constraint": name,
                        "analytical": analytical[t, c],
                        "native": raw[c],
                        "difference": analytical[t, c] - raw[c],
                        # Legacy trace field: RAW request-limit shortfall, not an
                        # executed-flow violation. These limits are not enforced.
                        "native_violation": raw[c] < -1e-5,
                        "buffer": 0.0,
                        "tightened_margin": np.nan,
                        "active": abs(analytical[t, c]) < 1e-5,
                        "adjustment": optimized_u[t],
                        "level_start": state.level_m,
                        "level_end": step.state.level_m,
                        "previous_release": state.previous_release_m3_s,
                        "requested_release": action.m3_s,
                        "corrected_release": step.release_m3_s,
                        "regime": limits["ontRegime"],
                        "requested_regime": action.regime,
                        "ice": estimate.ice,
                        "previous_ice": state.previous_ice,
                        "forecast_nts": estimate.forecast.nts_m3_s[0],
                        "forecast_slon": estimate.forecast.slon_m3_s,
                        "level_error": level_difference[t],
                        "release_error": release_difference[t],
                        "surrogate_objective": optimized_surrogate,
                        "native_objective": projected.objective,
                        "solver_iterations": result.nit,
                    }
                )
            state = step.state

        trace_file = trace_dir / f"{start.year}.csv"
        pd.DataFrame(records).to_csv(
            trace_file, mode="a", header=not trace_file.exists(), index=False
        )
        native_raw = np.asarray(native_raw)
        if not np.all(np.isfinite(native_raw)):
            raise RuntimeError("Nonfinite native raw-limit diagnostics")
        corrections = [
            float(step.release_m3_s - action.m3_s)
            for action, step in zip(projected.actions, projected.steps)
        ]
        self.last_audit.update(
            plan_source="optimized_bv7_projected",
            # Retain legacy fields for existing benchmark CSV readers, with
            # explicitly changed semantics: raw REQUEST margins only.
            min_native_margin=float(np.min(native_raw)),
            native_violation_count=int(np.sum(native_raw < -1e-5)),
            native_margin_semantics="raw_request_limits_not_hard_constraints",
            raw_native_limit_shortfall_count=int(np.sum(native_raw < -1e-5)),
            forecast_projection_count=sum(abs(x) > 1e-4 for x in corrections),
            max_forecast_projection_m3_s=max(map(abs, corrections)),
            forecast_projection_m3_s=corrections,
            unprojected_objective=None,
            projected_objective=float(projected.objective),
            surrogate_objective=float(optimized_surrogate),
            max_surrogate_release_error_m3_s=float(np.max(np.abs(release_difference))),
            max_surrogate_level_error_m=float(np.max(np.abs(level_difference))),
        )
        return projected

    @staticmethod
    def _check_finite_plan(plan):
        values = [plan.objective, plan.max_excess_m, plan.total_excess_m]
        for action, step in zip(plan.actions, plan.steps):
            values.extend(
                (action.m3_s, step.release_m3_s, step.state.level_m, step.pointe_claire_m)
            )
            if action.m3_s < 0 or step.release_m3_s < 0:
                raise RuntimeError("Negative release in native projected plan")
        if not np.all(np.isfinite(values)):
            raise RuntimeError("Nonfinite native projected plan")

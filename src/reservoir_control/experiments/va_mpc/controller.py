from dataclasses import dataclass, replace
from functools import lru_cache

import jax
import jax.numpy as jnp
import numpy as np
from scipy.optimize import minimize, nnls

from reservoir_control.core.contracts import DecisionTime
from reservoir_control.experiments.bva_mpc.ottawa.cosntraints import (
    Sensitivity,
    response_sensitivity,
)
from reservoir_control.experiments.bva_mpc.ottawa.objective import prepare as prepare_ottawa
from reservoir_control.experiments.bva_mpc.ottawa.objective import qp_arrays as ottawa_qp_arrays
from reservoir_control.experiments.va_mpc.loslr.constraints import (
    CONSTRAINT_NAMES,
    N_CONSTRAINTS,
    constraint_jacobian,
)
from reservoir_control.experiments.va_mpc.loslr.constraints import (
    constraints as analytical_constraints,
)
from reservoir_control.experiments.va_mpc.loslr.differentiable_objective import (
    objective_value_and_grad,
)
from reservoir_control.experiments.va_mpc.loslr.dynamics import rollout
from reservoir_control.experiments.va_mpc.loslr.model import (
    DecisionInputs,
    OntarioModel,
    OntarioState,
    ReleaseRequest,
)
from reservoir_control.experiments.va_mpc.loslr.terminal_cost import (
    PI_WEIGHTS,
    ValueSnapshot,
    terminal_cost,
)
from reservoir_control.experiments.va_mpc.loslr.utils import objective_inputs, physics_inputs
from reservoir_control.systems.loslr.model import Plan2014
from reservoir_control.systems.loslr.operator import ontario_stage_costs
from reservoir_control.systems.ottawa.hard_follower import (
    FollowerTolerances,
    HardFollowerProblem,
    HardFollowerResult,
    solve_hard_follower,
)


@dataclass(frozen=True)
class MPCSettings:
    ontario_max_m: float = 75.50
    pointe_claire_max_m: float = 22.10
    terminal_weight: float = 1.0


@dataclass(frozen=True)
class ForecastStep:
    state: OntarioState
    release_m3_s: float
    pointe_claire_m: float


@dataclass(frozen=True)
class ShootingPlan:
    actions: tuple[ReleaseRequest, ...]
    steps: tuple[ForecastStep, ...]
    terminal_cost: float
    max_excess_m: float
    total_excess_m: float
    pi_cost: float = 0.0

    @property
    def objective(self) -> float:
        return self.pi_cost + self.terminal_cost

    @property
    def feasible(self) -> bool:
        return self.max_excess_m <= 1e-9


@dataclass(frozen=True)
class ShootingProblem:
    initial_state: OntarioState
    stages: tuple
    value_snapshot: ValueSnapshot


class VAMPC:
    """Optimize a piecewise-differentiable PI surrogate using exact branch derivatives."""

    def __init__(self, model: OntarioModel, learner, *, fallback_on_failure=False):
        self.model = model
        self.settings = MPCSettings()
        self.learner = learner
        self.rule = Plan2014(model.reference)
        self.fallback_on_failure = bool(fallback_on_failure)
        self.last_audit = {}
        self.scale = 1000.0  # Numerical scaling for SLSQP.

    def terminal_cost(self, state, problem):
        snapshot = problem.value_snapshot
        return float(
            terminal_cost(
                state.level_m,
                problem.stages[-1][1].period % 48 + 1,
                problem.initial_state.level_m,
                self.settings.terminal_weight,
                snapshot.coefficients,
            )
        )

    def forecast_step(self, state, action, decision, time):
        limits = self.model.release_limits(state, action, time, decision=decision)
        release = float(limits["ontFlow"]) * 10
        following = self.model.advance_storage(
            state, release, decision.forecast.nts_m3_s[0], decision.ice, time
        )
        # Same Pointe-Claire rating and rounding as the pinned stlaw routing.
        combined = release + decision.forecast.slon_m3_s
        stage = self.model.reference.utils.round_d(
            16.57 + (decision.pointe_claire_roughness * combined / 604.0) ** 0.58, 2
        )
        return ForecastStep(following, release, stage)

    def stage_cost(self, state, step, decision, time):
        level = (state.level_m + step.state.level_m) / 2
        flow = step.release_m3_s / 10

        inputs = {
            **decision.routing_metadata,
            "slonFlow": decision.forecast.slon_m3_s,
            "iceInd": decision.ice,
        }
        inputs["jetty1R"] = inputs["varennesR"]

        routing = self.model.reference.routing.stLawrenceRouting(level, flow, inputs)

        data = {
            **inputs,
            **routing,
            "ontLevel": level,
            "ontFlow": flow,
            "ontNTS": decision.forecast.nts_m3_s[0],
            "stlouisontOut": decision.forecast.slon_m3_s,
            "Year": time.year,
            "QM": time.period,
            "Month": (time.period - 1) // 4 + 1,
        }

        data = {k: np.asarray([v]) for k, v in data.items()}

        return float(ontario_stage_costs(data)[0] @ PI_WEIGHTS)

    def _rollout(self, problem, select_action):
        """Evaluate a control policy using the native Bv7 transition."""
        state = problem.initial_state
        pi_cost = 0.0

        actions = []
        steps = []
        max_excess = 0.0
        total_excess = 0.0

        for lead, (estimate, time) in enumerate(problem.stages):
            action = select_action(state, estimate, time, lead)

            step = self.forecast_step(state, action, estimate, time)

            pi_cost += self.stage_cost(state, step, estimate, time)

            upstream = max(0.0, step.state.level_m - self.settings.ontario_max_m)
            downstream = max(0.0, step.pointe_claire_m - self.settings.pointe_claire_max_m)

            max_excess = max(max_excess, upstream, downstream)
            total_excess += upstream + downstream

            actions.append(action)
            steps.append(step)

            state = step.state

        terminal = self.terminal_cost(state, problem)

        return ShootingPlan(
            actions=tuple(actions),
            steps=tuple(steps),
            terminal_cost=terminal,
            max_excess_m=max_excess,
            total_excess_m=total_excess,
            pi_cost=pi_cost,
        )

    def evaluate_sequence(self, controls, problem):
        if len(controls) != len(problem.stages):
            raise ValueError("Invalid control sequence length")

        return self._rollout(
            problem,
            lambda state, _, time, k: self.model.discharge_request(state, float(controls[k]), time),
        )

    def forecast_stages(self, decision: DecisionInputs, start: DecisionTime):
        forecast = decision.forecast

        for lead in range(len(forecast.nts_m3_s)):
            year_offset, period = divmod(start.period - 1 + lead, 48)

            time = DecisionTime(
                start.index + lead, start.year + year_offset, period + 1, start.duration_seconds
            )

            if lead == 0:
                estimate = decision
            else:
                remaining = forecast.nts_m3_s[lead:]

                estimate = replace(
                    decision,
                    forecast=replace(
                        forecast,
                        nts_m3_s=remaining + (remaining[-1],) * lead,
                        slon_m3_s=(
                            forecast.slon_leads_m3_s[lead]
                            if forecast.slon_leads_m3_s is not None
                            else forecast.slon_m3_s
                        ),
                    ),
                )

            yield estimate, time

    def prepare(self, initial: OntarioState, decision: DecisionInputs, start: DecisionTime):
        stages = tuple(self.forecast_stages(decision, start))
        if len(stages) != 4:
            raise RuntimeError("Expected four forecast QMs")
        snapshot = self.learner.snapshot(start, decision)
        return ShootingProblem(initial, stages, value_snapshot=snapshot)

    def _fallback_plan(self, problem):
        """Explicit reference-policy fallback; use only decision-time forecasts."""

        def select_action(state, estimate, time, lead):
            return self.rule.action(state, estimate.forecast, time)

        return self._rollout(problem, select_action)

    def initial_controls(self, state, horizon):
        """Seed requested discharge sequences in m³/s."""
        previous_m3_s = float(state.previous_release_m3_s) / 10.0 * 10.0
        offsets_m3_s = (0.0, 1000.0, -1000.0, 2500.0, -2500.0)
        return [
            np.full(horizon, max(0.0, previous_m3_s + offset), dtype=np.float64)
            for offset in offsets_m3_s
        ]

    def plan(self, initial, decision, start):
        problem = self.prepare(initial, decision, start)
        horizon = len(problem.stages)

        self.last_audit = {}

        physics = physics_inputs(problem)
        obj = objective_inputs(self.model, self.settings, problem, physics)
        scale = self.scale
        starts = self.initial_controls(initial, horizon)
        x0 = starts[0]

        @lru_cache(maxsize=128)
        def evaluate_objective(controls):
            value, gradient = objective_value_and_grad(
                jnp.asarray(controls, dtype=jnp.float64), *obj
            )
            return float(value), np.asarray(gradient, dtype=np.float64)

        def objective(u):
            return evaluate_objective(tuple(u))[0]

        def objective_jac(u):
            return evaluate_objective(tuple(u))[1]

        def constraints(u):
            return np.asarray(analytical_constraints(jnp.asarray(u), *physics))

        def constraints_jac(u):
            return np.asarray(constraint_jacobian(jnp.asarray(u), *physics))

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

            # Decision-time-only direct-discharge initial guesses.
            attempts = []
            for seed, start_vector in enumerate(starts):
                candidate = minimize(
                    lambda z: objective(scale * z),
                    x0=start_vector / scale,
                    bounds=[(0.0, None)] * horizon,
                    jac=lambda z: scale * objective_jac(scale * z),
                    constraints=[
                        {
                            "type": "ineq",
                            "fun": lambda z: constraints(scale * z),
                            "jac": lambda z: scale * constraints_jac(scale * z),
                        }
                    ],
                    method="SLSQP",
                    options={"maxiter": 200, "ftol": 1e-9},
                )
                u = scale * candidate.x
                cost = objective(u)
                margins = constraints(u)
                valid = bool(
                    np.isfinite(u).all()
                    and np.isfinite(cost)
                    and np.isfinite(margins).all()
                    and np.isfinite(objective_jac(u)).all()
                    and np.isfinite(constraints_jac(u)).all()
                    and margins.min() >= -1e-5
                )
                attempts.append((seed, candidate, cost, valid))
            accepted = [a for a in attempts if a[3] and a[1].success]
            # Preserve original success and feasibility requirements. If no
            # restart succeeds, the original fallback path remains in charge.
            if not accepted:
                result = attempts[0][1]
                self.last_audit = dict(
                    solver_success=False,
                    solver_message=str(result.message),
                    solver_iterations=int(result.nit),
                    fallback_used=self.fallback_on_failure,
                    plan_source="rule_curve_fallback" if self.fallback_on_failure else "failed",
                )
                if not self.fallback_on_failure:
                    raise RuntimeError(f"No valid analytical optimization: {result.message}")
                plan = self._fallback_plan(problem)
                self._check_finite_plan(plan)
                return plan
            _, result, optimized_surrogate, _ = min(accepted, key=lambda a: a[2])

            optimized_u = scale * result.x
            analytical_margins = constraints(optimized_u)
            levels = rollout(optimized_u, physics[0], physics[3])

            self.last_audit = dict(
                solver_success=True,
                solver_message=str(result.message),
                solver_iterations=int(result.nit),
                min_tightened_margin=float(analytical_margins.min()),
                analytical_failed_margins=None,
                fallback_used=False,
                plan_source="optimized",
            )

        # Execute the optimized controls through native Bv7.
        # Native simultaneous request margins are diagnostics, never feasibility tests.
        projected = self.evaluate_sequence(optimized_u, problem)
        self._check_finite_plan(projected)
        level_difference = np.array([s.state.level_m for s in projected.steps]) - np.asarray(levels)
        release_difference = np.array([s.release_m3_s for s in projected.steps]) - optimized_u
        state = problem.initial_state
        native_raw = []
        for action, step, (estimate, time) in zip(
            projected.actions, projected.steps, problem.stages
        ):
            limits = self.model.release_limits(state, action, time, decision=estimate)
            raw = self.model.constraint_margins(state, action, estimate, time)
            native_raw.extend(raw)
            # Validate against native regulation, NOT the raw simultaneous bounds.
            np.testing.assert_allclose(step.release_m3_s, limits["ontFlow"] * 10, atol=1e-4, rtol=0)
            state = step.state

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


@dataclass(frozen=True)
class OttawaShootingPlan:
    result: HardFollowerResult
    slon_m3_s: np.ndarray | None = None
    arrivals_m3_s: np.ndarray | None = None
    multipliers: np.ndarray | None = None
    sensitivity: Sensitivity | None = None

    @property
    def success(self):
        return self.result.success


class OttawaShooting:
    def __init__(self, tolerances=FollowerTolerances()):
        self.tolerances = tolerances
        self.last_audit = {}

    def plan(self, p: HardFollowerProblem, *, differentiate=True):
        """Use native solution and execution unchanged; differentiate its KKT system."""
        result = solve_hard_follower(p, self.tolerances)
        self.last_audit = dict(status=result.status, residuals=result.residuals)
        if not result.success:
            return OttawaShootingPlan(result)
        d = prepare_ottawa(p)
        r = np.asarray(result.release_m3_s)
        arrivals = np.asarray(p.routing_matrix) @ r + np.asarray(p.in_transit_contribution_m3_s)
        slon = arrivals + np.asarray(p.other_downstream_m3_s)
        dual = None
        sens = None
        if differentiate:
            H, g, A, b = map(lambda a: np.asarray(a, dtype=float), ottawa_qp_arrays(d))
            x = r / p.flow_scale_m3_s
            slack = b - A @ x
            active = np.flatnonzero(slack <= 2e-6)
            rows = tuple(int(i) for i in active)
            dual = np.zeros(len(b))
            try:
                if len(active):
                    dual[active], _ = nnls(A[active].T, -(H @ x + g))
                # Do not certify an implicit derivative of a non-KKT point.
                stationarity = np.max(np.abs(H @ x + g + A.T @ dual))
                complementarity = np.max(np.abs(dual * slack))
                tol = self.tolerances.normalized_kkt
                if (
                    not np.isfinite([stationarity, complementarity]).all()
                    or max(stationarity, complementarity) > tol
                ):
                    sens = Sensitivity(
                        None,
                        None,
                        rows,
                        "native solution: reconstructed KKT residual exceeds tolerance",
                    )
                else:
                    sens = response_sensitivity(p, H, A, b, x, dual)
                self.last_audit.update(
                    reconstructed_stationarity=float(stationarity),
                    reconstructed_complementarity=float(complementarity),
                )
            except (ValueError, RuntimeError, np.linalg.LinAlgError) as exc:
                dual = None
                sens = Sensitivity(
                    None, None, rows, f"native solution: dual recovery failed: {exc}"
                )
        self.last_audit["sensitivity_status"] = sens.reason if sens is not None else "disabled"
        return OttawaShootingPlan(result, slon, arrivals, dual, sens)

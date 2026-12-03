"""Value-approximated MPC for Lake Ontario and the Ottawa follower.

Native regulation, routing and PI scoring follow the pinned LOSLR reference:
https://github.com/ksemmendinger/loslr_regulation_optimization
The MPC objective and solver are defined here.
"""

from dataclasses import dataclass, replace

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
from reservoir_control.experiments.va_mpc.loslr.constraints import constraint_jacobian
from reservoir_control.experiments.va_mpc.loslr.constraints import (
    constraints as analytical_constraints,
)
from reservoir_control.experiments.va_mpc.loslr.dynamics import rollout
from reservoir_control.experiments.va_mpc.loslr.objectives import PI_WEIGHTS, stage_indicators
from reservoir_control.experiments.va_mpc.loslr.routing import st_lawrence_routing
from reservoir_control.experiments.va_mpc.loslr.terminal_cost import terminal_cost
from reservoir_control.experiments.va_mpc.loslr.utils import objective_inputs, physics_inputs
from reservoir_control.systems.loslr.model import (
    DecisionInputs,
    OntarioModel,
    OntarioState,
    Plan2014,
    ReleaseRequest,
)
from reservoir_control.systems.loslr.operator import ontario_stage_costs
from reservoir_control.systems.loslr.physics import FLOW_SCALE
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
        """Whether forecast water levels stay below the reporting thresholds."""
        return self.max_excess_m <= 1e-9


@dataclass(frozen=True)
class ShootingProblem:
    initial_state: OntarioState
    stages: tuple
    theta: np.ndarray


def objective(u, physics_inputs, routing_data, erie, tables, theta, beta):
    """Weighted stage costs plus learned terminal value."""
    h0, _, _, nts, _, _, qm, *_ = physics_inputs
    h = jnp.concatenate([jnp.atleast_1d(h0), rollout(u, h0, nts)])
    h_mean = (h[:-1] + h[1:]) / 2.0

    def stage(h, q, period, erie_out, data):
        routing = st_lawrence_routing(h, q, data)
        return stage_indicators(h, q, period, erie_out, routing, tables)

    pi = jax.vmap(stage)(h_mean, u / FLOW_SCALE, qm, erie, routing_data)
    terminal = terminal_cost(h[-1], qm[-1] % 48 + 1, theta, beta, xp=jnp)
    return jnp.sum(pi @ PI_WEIGHTS) + terminal


objective_value_and_grad = jax.jit(jax.value_and_grad(objective))


class VAMPC:
    """Single-start SLSQP with learned terminal value and native Bv7 execution."""

    def __init__(self, model: OntarioModel, learner, *, fallback_on_failure=False):
        self.model = model
        self.settings = MPCSettings()
        self.learner = learner
        self.rule = Plan2014(model.reference)
        self.fallback_on_failure = bool(fallback_on_failure)
        self.last_audit = {}
        self.scale = 1000.0  # Numerical scaling for SLSQP.

    def prepare(self, initial: OntarioState, decision: DecisionInputs, start: DecisionTime):
        """Build the four decision-time forecasts and freeze the terminal value."""
        forecast = decision.forecast
        if len(forecast.nts_m3_s) != 4:
            raise RuntimeError("Expected four forecast QMs")

        stages = []
        for k in range(4):
            year_offset, period = divmod(start.period - 1 + k, 48)
            time = DecisionTime(
                start.index + k, start.year + year_offset, period + 1, start.duration_seconds
            )
            estimate = decision
            if k:
                remaining = forecast.nts_m3_s[k:]
                estimate = replace(
                    decision,
                    forecast=replace(
                        forecast,
                        nts_m3_s=remaining + (remaining[-1],) * k,
                        slon_m3_s=(
                            forecast.slon_leads_m3_s[k]
                            if forecast.slon_leads_m3_s is not None
                            else forecast.slon_m3_s
                        ),
                    ),
                )
            stages.append((estimate, time))

        return ShootingProblem(initial, tuple(stages), self.learner.fit())

    def evaluate_sequence(self, controls, problem):
        """Native forecast rollout and PI scoring; None selects Plan 2014."""
        if controls is not None and len(controls) != len(problem.stages):
            raise ValueError("Invalid control sequence length")

        state = problem.initial_state
        actions, steps = [], []
        pi_cost = max_excess = total_excess = 0.0

        for k, (decision, time) in enumerate(problem.stages):
            forecast = decision.forecast
            if controls is None:
                action = self.rule.action(state, forecast, time)
            else:
                action = self.model.discharge_request(state, float(controls[k]), time)

            # Native regulation and storage transition.
            limits = self.model.release_limits(state, action, time, decision=decision)
            release = float(limits["ontFlow"]) * FLOW_SCALE
            following = self.model.advance_storage(
                state, release, forecast.nts_m3_s[0], decision.ice, time
            )
            pc = self.model.reference.utils.round_d(
                16.57
                + (decision.pointe_claire_roughness * (release + forecast.slon_m3_s) / 604.0)
                ** 0.58,
                2,
            )

            # Native routing and weighted performance indicators.
            level = (state.level_m + following.level_m) / 2
            flow = release / FLOW_SCALE
            inputs = {
                **decision.routing_metadata,
                "slonFlow": forecast.slon_m3_s,
                "iceInd": decision.ice,
            }
            inputs["jetty1R"] = inputs["varennesR"]
            routing = self.model.reference.routing.stLawrenceRouting(level, flow, inputs)
            data = {
                **inputs,
                **routing,
                "ontLevel": level,
                "ontFlow": flow,
                "ontNTS": forecast.nts_m3_s[0],
                "stlouisontOut": forecast.slon_m3_s,
                "Year": time.year,
                "QM": time.period,
                "Month": (time.period - 1) // 4 + 1,
            }
            pi_cost += float(
                ontario_stage_costs({key: np.asarray([value]) for key, value in data.items()})[0]
                @ PI_WEIGHTS
            )

            # Flood-level diagnostics (not additional hard constraints).
            upstream = max(0.0, following.level_m - self.settings.ontario_max_m)
            downstream = max(0.0, pc - self.settings.pointe_claire_max_m)
            max_excess = max(max_excess, upstream, downstream)
            total_excess += upstream + downstream
            actions.append(action)
            steps.append(ForecastStep(following, release, pc))
            state = following

        terminal = float(
            terminal_cost(
                state.level_m,
                problem.stages[-1][1].period % 48 + 1,
                problem.theta,
                self.settings.terminal_weight,
            )
        )
        return ShootingPlan(
            actions=tuple(actions),
            steps=tuple(steps),
            terminal_cost=terminal,
            max_excess_m=max_excess,
            total_excess_m=total_excess,
            pi_cost=pi_cost,
        )

    def _fallback_plan(self, problem):
        return self.evaluate_sequence(None, problem)

    def plan(self, initial, decision, start):
        """Solve the four-QM constrained problem, then evaluate native releases."""
        self.last_audit = {}

        with jax.experimental.enable_x64():
            problem = self.prepare(initial, decision, start)
            horizon = len(problem.stages)
            physics = physics_inputs(problem)
            obj = objective_inputs(self.model, self.settings, problem, physics)

            # Optimize z = u / scale; normalize constraint margins as well.
            scale = self.scale
            fac = scale / FLOW_SCALE
            z0 = np.full(horizon, initial.previous_release_m3_s / scale)

            def objective(z):
                value, grad = objective_value_and_grad(scale * z, *obj)
                return float(value), scale * np.asarray(grad)

            def margins(z):
                return np.asarray(analytical_constraints(scale * z, *physics)) / fac

            def jacobian(z):
                return np.asarray(constraint_jacobian(scale * z, *physics)) * scale / fac

            def finite(*values):
                return all(np.isfinite(v).all() for v in values)

            value, grad = objective(z0)
            if not finite(value, grad, margins(z0), jacobian(z0)):
                return self._failed_plan(problem, "Nonfinite initial model", 0)

            result = minimize(
                objective,
                z0,
                jac=True,
                method="SLSQP",
                bounds=[(0.0, None)] * horizon,
                constraints=[dict(type="ineq", fun=margins, jac=jacobian)],
                options=dict(ftol=1e-9, maxiter=200),
            )

            if not result.success or not finite(result.x, result.fun):
                return self._failed_plan(problem, str(result.message), int(result.nit))

            g = margins(result.x)
            _, grad = objective(result.x)
            if not finite(g, grad, jacobian(result.x)) or g.min() < -1e-7:
                return self._failed_plan(problem, "Invalid optimized controls", int(result.nit))

            u = scale * result.x
            levels = np.asarray(rollout(u, physics[0], physics[3]))

            # Evaluate the chosen requests using native Bv7 regulation.
            try:
                plan = self.evaluate_sequence(u, problem)
                self._check_finite_plan(plan)
            except (ValueError, RuntimeError, ArithmeticError) as exc:
                return self._failed_plan(problem, str(exc), int(result.nit))

            self.last_audit = dict(
                solver_success=True,
                solver_message=str(result.message),
                solver_iterations=int(result.nit),
                min_tightened_margin=float(g.min() * fac),
                fallback_used=False,
                plan_source="optimized_bv7_projected",
                surrogate_objective=float(result.fun),
                projected_objective=float(plan.objective),
            )
            releases = np.array([step.release_m3_s for step in plan.steps])
            native_levels = np.array([step.state.level_m for step in plan.steps])
            corrections = releases - np.array([action.m3_s for action in plan.actions])
            self.last_audit.update(
                forecast_projection_count=int(np.sum(np.abs(corrections) > 1e-4)),
                max_forecast_projection_m3_s=float(np.max(np.abs(corrections))),
                forecast_projection_m3_s=corrections.tolist(),
                max_surrogate_release_error_m3_s=float(np.max(np.abs(releases - u))),
                max_surrogate_level_error_m=float(np.max(np.abs(native_levels - levels))),
            )
            return plan

    def _failed_plan(self, problem, message, iterations):
        self.last_audit = dict(
            solver_success=False,
            solver_message=message,
            solver_iterations=iterations,
            fallback_used=self.fallback_on_failure,
            plan_source="rule_curve_fallback" if self.fallback_on_failure else "failed",
        )
        if not self.fallback_on_failure:
            raise RuntimeError(message)
        plan = self._fallback_plan(problem)
        self._check_finite_plan(plan)
        return plan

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

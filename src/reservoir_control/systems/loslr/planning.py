from dataclasses import dataclass, replace
from math import floor, isfinite

import jax
import jax.numpy as jnp
import numpy as np

from reservoir_control.core.contracts import DecisionTime
from reservoir_control.systems.loslr.data import BALANCE_CONVERSION
from reservoir_control.systems.loslr.differentiable_objective import routing_inputs
from reservoir_control.systems.loslr.differentiable_pi import load_pi_tables
from reservoir_control.systems.loslr.model import (
    DecisionInputs,
    OntarioModel,
    OntarioState,
    Plan2014,
    ReleaseRequest,
)
from reservoir_control.systems.loslr.operator import ontario_stage_costs
from reservoir_control.systems.loslr.terminal_value import ValueSnapshot, terminal_cost

PI_WEIGHTS = np.array([1.015735e-03, 1.627207e-02, 2.250492e-08, 5.480629e-06])


@dataclass(frozen=True)
class MPCSettings:
    ontario_max_m: float = 75.50
    pointe_claire_max_m: float = 22.10
    beam_width: int = 12
    tracking_weight: float = 1.0
    terminal_weight: float = 1.0
    adjustment_min: float = -700.0
    adjustment_max: float = 700.0


@dataclass(frozen=True)
class ForecastStep:
    state: OntarioState
    release_m3_s: float
    pointe_claire_m: float


@dataclass(frozen=True)
class MPCPlan:
    actions: tuple[ReleaseRequest, ...]
    steps: tuple[ForecastStep, ...]
    tracking_cost: float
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


class OntarioPlanningAdapter:
    """Translate Ontario forecasts and physical rules into a search problem."""

    def __init__(
        self, model: OntarioModel, settings: MPCSettings = MPCSettings(), *, value_learner=None
    ):
        numeric = (
            settings.ontario_max_m,
            settings.pointe_claire_max_m,
            settings.tracking_weight,
            settings.terminal_weight,
        )
        if (
            settings.beam_width < 1
            or not all(map(isfinite, numeric))
            or settings.pointe_claire_max_m <= 16.57
            or min(settings.tracking_weight, settings.terminal_weight) < 0
        ):
            raise ValueError("Invalid Ontario MPC settings")
        self.model = model
        self.settings = settings
        self.value_learner = value_learner
        self.rule = Plan2014(model.reference)
        self.nominal = (0.0,) * 4
        self.previous_adjustment = 0.0

    def physics_inputs(self, problem):
        """Inputs for the existing kkt.rollout, in its documented order."""
        state, stages = problem.initial_state, problem.stages
        with jax.experimental.enable_x64():
            return (
                jnp.asarray(state.level_m, dtype=jnp.float64),
                jnp.asarray(state.previous_release_m3_s / 10, dtype=jnp.float64),
                jnp.asarray(state.previous_ice, dtype=jnp.int32),
                jnp.asarray([d.forecast.nts_m3_s[0] for d, _ in stages], dtype=jnp.float64),
                jnp.asarray([d.forecast.slon_m3_s for d, _ in stages], dtype=jnp.float64),
                jnp.asarray([d.ice for d, _ in stages], dtype=jnp.int32),
                jnp.asarray([t.period for _, t in stages], dtype=jnp.int32),
                jnp.asarray([d.longsault_roughness for d, _ in stages], dtype=jnp.float64),
                jnp.asarray([d.pointe_claire_roughness for d, _ in stages], dtype=jnp.float64),
                jnp.asarray(state.september_level_m, dtype=jnp.float64),
                jnp.asarray(state.september_release_m3_s / 10, dtype=jnp.float64),
            )

    def objective_inputs(self, problem, physics_inputs):
        """Prepare fixed data for the analytical PI objective once per plan."""
        routing_data, erie = routing_inputs(problem)
        tables = load_pi_tables(str(self.model.reference.root))
        args = (
            physics_inputs,
            routing_data,
            erie,
            tables,
            PI_WEIGHTS,
            problem.target_state.level_m,
            self.settings.terminal_weight,
        )
        if problem.value_snapshot is not None:
            args += (problem.value_snapshot.coefficients,)
        return args

    def terminal_cost(self, state, problem):
        snapshot = problem.value_snapshot
        return float(
            terminal_cost(
                state.level_m,
                problem.stages[-1][1].period % 48 + 1,
                problem.target_state.level_m,
                self.settings.terminal_weight,
                None if snapshot is None else snapshot.coefficients,
            )
        )

    def forecast_step(self, state, action, decision, time, project: bool = True):
        if project:
            limits = self.model.release_limits(state, action, time, decision=decision)
            release = float(limits["ontFlow"]) * 10
        else:
            release = action.m3_s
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

    def evaluate_sequence(self, adjustments, problem, *, constrained=False):
        state = problem.initial_state
        pi_cost = 0.0
        margins = []

        actions = []
        steps = []
        max_excess = 0.0
        total_excess = 0.0

        if len(adjustments) != len(problem.stages):
            raise ValueError("Invalid control sequence length")

        for u, (estimate, time) in zip(adjustments, problem.stages):
            action = self.model.adjustment_request(
                state, float(u), estimate.forecast.nts_m3_s[0], time
            )

            if constrained:
                margins.extend(self.model.constraint_margins(state, action, estimate, time))

            step = self.forecast_step(state, action, estimate, time, project=not constrained)

            pi_cost += self.stage_cost(state, step, estimate, time)

            upstream = max(0.0, step.state.level_m - self.settings.ontario_max_m)
            downstream = max(0.0, step.pointe_claire_m - self.settings.pointe_claire_max_m)

            max_excess = max(max_excess, upstream, downstream)
            total_excess += upstream + downstream

            actions.append(action)
            steps.append(step)

            state = step.state

        terminal = self.terminal_cost(state, problem)

        plan = MPCPlan(
            actions=tuple(actions),
            steps=tuple(steps),
            tracking_cost=0.0,
            terminal_cost=terminal,
            max_excess_m=max_excess,
            total_excess_m=total_excess,
            pi_cost=pi_cost,
        )
        if constrained:
            return plan, np.asarray(margins)
        return plan

    def validate_constraints(self, plan, problem):
        state = problem.initial_state

        for action, step, (estimate, time) in zip(plan.actions, plan.steps, problem.stages):
            limits = self.model.release_limits(state, action, time, decision=estimate)

            requested = step.release_m3_s
            corrected = float(limits["ontFlow"]) * 10

            np.testing.assert_allclose(
                requested,
                corrected,
                atol=1e-4,
                rtol=0.0,
                err_msg=(
                    f"Bv7 violation at {time.year} QM{time.period}: "
                    f"requested={requested}, corrected={corrected}, "
                    f"regime={limits['ontRegime']}, limits={limits}"
                ),
            )

            state = step.state

    def evaluate_rule_curve(self, problem):
        state = problem.initial_state
        pi_cost = 0.0

        for estimate, time in problem.stages:
            action = self.rule.action(state, estimate.forecast, time)

            step = self.forecast_step(state, action, estimate, time)

            pi_cost += self.stage_cost(state, step, estimate, time)

            state = step.state

        return pi_cost + self.terminal_cost(state, problem)

    def _requests(self, state, path, decision, time):
        lead = len(path.actions)
        nominal = self.nominal[lead]

        previous_adjustment = (
            path.actions[-1].adjustment_native if path.actions else self.previous_adjustment
        )
        # TODO (nm) why lookup discreete action space ??? Also where are the constraints here ?
        offsets = np.array([-140.0, -70.0, -35.0, 0.0, 35.0, 70.0, 140.0])

        adjustments = np.unique(
            np.clip(
                np.concatenate(
                    [
                        nominal + offsets,
                        [
                            0.0,
                            previous_adjustment,
                            self.settings.adjustment_min,
                            self.settings.adjustment_max,
                        ],
                    ]
                ),
                self.settings.adjustment_min,
                self.settings.adjustment_max,
            )
        )

        for adjustment in adjustments:
            try:
                yield self.model.adjustment_request(
                    state, float(adjustment), decision.forecast.nts_m3_s[0], time
                )
            except (ValueError, FloatingPointError, OverflowError):
                continue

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
        target_state = initial
        snapshot = None
        if self.value_learner is None:
            for estimate, time in stages:
                rule_action = self.rule.action(target_state, estimate.forecast, time)
                target_state = self.forecast_step(target_state, rule_action, estimate, time).state
        else:
            if getattr(self.value_learner, "forecast_conditioned", False):
                snapshot = self.value_learner.snapshot(
                    start, annual_nts_m3_s=decision.forecast.annual_nts_m3_s
                )
            else:
                snapshot = self.value_learner.snapshot(start)
        return OntarioPlanningProblem(initial, stages, target_state, value_snapshot=snapshot)

    def expand(self, path, stage, *, final, problem):
        estimate, time = stage
        state = (
            path.steps[-1].state if path.steps else problem.initial_state
        )  # TODO (nadine) use original plan214 pickle not simulated (faster and reliable)
        rule_action = self.rule.action(
            state, estimate.forecast, time
        )  # TODO why is this needed ? should we apply a cost on traking the original rule curve ? isnt the whole point to see if we can outperform, regardless if close or no?
        reference = self.forecast_step(state, rule_action, estimate, time)
        seen = set()
        for action in self._requests(state, path, estimate, time):
            step = self.forecast_step(state, action, estimate, time)
            if step.release_m3_s in seen:
                continue
            seen.add(step.release_m3_s)
            upstream = max(0.0, step.state.level_m - self.settings.ontario_max_m)
            downstream = max(0.0, step.pointe_claire_m - self.settings.pointe_claire_max_m)
            tracking = (
                path.tracking_cost
                + self.settings.tracking_weight
                * ((step.release_m3_s - reference.release_m3_s) / 1000) ** 2
            )
            terminal = 0.0
            if final:
                terminal = self.terminal_cost(step.state, problem)
            yield MPCPlan(
                path.actions + (action,),
                path.steps + (step,),
                tracking,
                terminal,
                max(path.max_excess_m, upstream, downstream),
                path.total_excess_m + upstream + downstream,
                path.pi_cost + self.stage_cost(state, step, estimate, time),
            )

    @staticmethod
    def rank(path):
        return (path.objective,)


@dataclass(frozen=True)
class OntarioPlanningProblem:
    initial_state: OntarioState
    stages: tuple
    target_state: OntarioState
    initial_plan: MPCPlan = MPCPlan((), (), 0.0, 0.0, 0.0, 0.0)
    value_snapshot: ValueSnapshot | None = None

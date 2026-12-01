# IFT6162 Project
Course projects for IFT6162 from 
[pierrelucbacon.com/rlbook/interactive/projects.html](https://pierrelucbacon.com/rlbook/interactive/projects.html).

## Team Members: 
- Daniel Martineau
- Nadine Mohamed
- Vincent Dandenault


# Lake Ontario–Ottawa reservoir control

## Project brief from Pierre-Luc Bacon

- **Simulator and baseline.** Use the Plan 2014 rule curve as the operator baseline. Start from LOSLR’s 1900–2020 quarter-monthly supplies, release limits, and performance indicators. Use the Ottawa River Regulation Planning Board as a reference for Ottawa flows. [LOSLR repository](https://github.com/ksemmendinger/loslr_regulation_optimization) · [Ottawa River Regulation Planning Board](https://ottawariver.ca/)
- **Model predictive control.** Use supply forecasts to choose Lake Ontario releases, with hard flood constraints for the Ontario shoreline and Lake St. Louis.
- **Stackelberg control.** Treat Ontario as the leader and the aggregated Ottawa reservoirs as a follower with its own storage model and objective. Compare MPC that takes Ottawa flows as an external forecast with MPC that anticipates the follower’s optimized response. Include PPO as a supplementary comparison.
- **Evaluation.** Report flood exposure at both locations alongside the other operating objectives, with a close look at spring 2017 and 2019. Focus on a careful comparison of Plan 2014, MPC, Stackelberg MPC, and PPO.

## Simulator

Lake Ontario releases and Ottawa River flows meet at Lake St. Louis.
Plan 2014’s F limit uses the Pointe-Claire level to cap Ontario outflow.
We model decisions at a quarter-month step with historical Lake Ontario
supplies. In the physical-only benchmark, measured monthly discharge at
Carillon supplies the pooled Ottawa reservoir. Its inflow forecast averages
earlier years for the same month. The four policies share the same physical
limits, Ottawa storage and routing. Vincent’s original runs used synthetic
Ottawa inflows. [Benchmark assumptions](final_plots/README.md#carillon-storage-and-flow)

## Project layout

| Folder | What’s there |
| --- | --- |
| [`src/reservoir_control/systems/`](src/reservoir_control/systems/) | Ontario simulator and Plan 2014 rules in `loslr/`, Ottawa storage and the hard-constrained follower in `ottawa/` |
| [`src/reservoir_control/controllers/`](src/reservoir_control/controllers/) | Shared MPC and PPO algorithms |
| [`src/reservoir_control/experiments/`](src/reservoir_control/experiments/) | Coupled training and evaluation, Gymnasium environment, and forecast and replay code |
| [`configs/`](configs/) | Settings for coupled and Ontario-only runs |
| [`data/`](data/) and [`external/`](external/) | Local baseline settings and pinned LOSLR reference data |
| [`tests/`](tests/) and `results/` | Automated checks and locally generated outputs |

Use CSV for new local traces. The pinned LOSLR submodule supplies the
original tab-separated inputs and policy table.

## Controllers

Both MPC variants plan over the next few quarter-months, execute the first
release, and replan from the next state. They share a finite search over
Ontario release schedules and the same Ottawa feasibility checks.
Their ordinary search tries first releases from 4,000 m³/s below to 4,000 m³/s
above the current Plan 2014 rule-curve request, in 100 m³/s steps. Later
requests in each ordinary schedule return to the current rule-curve value.
Operating limits can reduce requested releases or make several requests identical.
[Course book: Receding-Horizon Control](https://pierrelucbacon.com/rlbook/receding-horizon-control/)

- **Filtered Plan 2014** is the operator baseline. It proposes Ontario releases using the rule curve.
- **External-ranked MPC** treats Ottawa releases as a fixed forecast when
  scoring Ontario schedules. It takes the highest-ranked schedule whose
  optimized Ottawa response passes the shared checks.
- **Stackelberg MPC** models Ontario as the leader and Ottawa as the follower.
  For each eligible Ontario schedule, it solves Ottawa’s constrained
  release problem and uses that best response in Ontario’s score. The
  leader’s search is limited to the schedules generated at each decision.
  [Stackelberg commitment and best response](https://users.cs.duke.edu/~conitzer/commitEC06.pdf)
- **PPO** learns a release adjustment to the Plan 2014 proposal. Its reward
  is negative operating cost, with an extra penalty for stopping early.
  [Course book: Policy Gradients and Actor-Critic](https://pierrelucbacon.com/rlbook/policy-gradients/)

[Shared MPC implementation](src/reservoir_control/experiments/coupled_planning.py)

## Results

The [17 final plots](final_plots/README.md) compare the Plan 2014 baseline with both MPCs enforcing Lake Ontario’s monthly H4 ceilings and Pointe-Claire’s quarter-month stage limit. All three policies share Ottawa's seasonal storage targets. Both MPCs chose identical releases over the 916 executed quarter-months, including the full 2017 and 2019 flood years. Both stopped on February 1 in 2020. The figures retain real releases and water levels where records are available. The website's published scorecard is the earlier benchmark with shoreline exposure in the cost.

### Vincent’s original benchmark

| Controller          | Annual cost | Ontario flood exposure (m·periods) |
| ------------------- | ----------: | ---------------------------------: |
| Filtered Plan 2014  |      0.4625 |                             0.8144 |
| External-ranked MPC |      0.4581 |                             0.8334 |
| Stackelberg MPC     |      0.4581 |                             0.8334 |
| PPO, five-seed mean |      0.4768 |                             0.8105 |

External-ranked and Stackelberg MPC executed identical Ontario and Ottawa
releases across all 18 matched years. Anticipating Ottawa changed predicted
Pointe-Claire levels, and all 2,307 eligible schedules in the audit stayed
at or below the modeled flood threshold under both forecasts, so the
downstream penalty was zero and the ranking stayed the same.

[Original spring 2017 replay](https://github.com/vdandenault/IFT6162_Project/blob/b2deee938e73642e9c8cc812a03bd9735c74cf3b/final_plots/spring_flood_replay_2017.png) ·
[Original spring 2019 replay](https://github.com/vdandenault/IFT6162_Project/blob/b2deee938e73642e9c8cc812a03bd9735c74cf3b/final_plots/spring_flood_replay_2019.png)

The spring replays show the shared benchmark alongside the hard-limit
MPC runs. Both MPCs took the same releases in the shared benchmark.
The hard-limit release paths diverged slightly in 2019, and both planners
stopped before the end of April.

Moving the early-release preference to January created 5.1 cm more Ontario
room in 2017 and about 1.5 cm in 2019. Both planners still stopped. In 2017,
an optimistic release bound allows only 12.4 cm of extra room before the
stop, below the 22.4 cm required by the issued forecast under the ice cap.
In 2019, changing Ontario releases alone fell short with Ottawa's releases
fixed and Ontario levels held at or below the archived path. A relaxed
joint-release search found candidates, all of which failed the native
checks applied in this diagnostic.

Across 18 matched annual replays, all four controllers completed every
run with zero modeled Lake St. Louis exposure and zero physical violations
above numerical tolerances. Both MPC variants lowered
average cost by about 1% and increased average Ontario exposure slightly.
In the separate 2017 and 2019
replays, both cost and Ontario exposure fell relative to Plan 2014.
Cost combines flood exposure, Ontario low water, release changes, and
end-of-year level. Gauge validation found about 11 cm of stage error
near the Pointe-Claire study threshold, enough to affect whether an
additional release appears feasible. External-ranked MPC is the
research reference.

### Evaluation years

The original protocol trained PPO on 1901–1980 and used 1981–2000
and the 2017 and 2019 flood cases for development. It reserved the
other 18 years from 2001–2020 for the annual comparison above.
The 20-year aggregate combines those 18 years with the two flood
cases, so the aggregates overlap.

The hard-limit MPC study froze the spring release search, Ottawa storage
target, and navigation-season check using cases through 2016. Both planners
then used the same five forecasts and hard limits. In the 2017 and 2019 flood
cases, both stopped after 12 and 15 periods, respectively, with zero modeled
exposure in the periods simulated. The four-controller benchmark above
uses the original shared execution rules, with Ontario flood exposure
scored as a penalty.

Across all 20 historical years under hard limits, Stackelberg completed
15 years and External-ranked MPC completed 14. Stackelberg completed
2011 and cost 1.9% more on the 14 years both finished. Both recorded zero
modeled flood exposure and physical violations over executed periods.

The later MPC work used both the original reserved years and the flood
cases. The 20-year aggregate describes historical coverage. An independent
performance claim needs a fresh evaluation set specified before further tuning.

## Runbook

From the repository root with [uv](https://docs.astral.sh/uv/) installed.
Use a fresh output directory for each run.

```sh
git submodule update --init --recursive
export UV_PROJECT_ENVIRONMENT=.venv-ontario
uv sync --locked --group ontario
```

**Plan 2014, external-ranked MPC, and Stackelberg MPC.** Run the two flood
years for all three, or keep just the controller you want in the loop.

```sh
for controller in rule_curve external_mpc stackelberg_mpc; do
  uv run --locked --group ontario python -m reservoir_control.experiments.final_coupled_study \
    --mode development --event-only --recovery peak_protected \
    --controller "$controller" --output "results/loslr/${controller}_events"
done
```

**Hard flood check experiment.** Both MPCs cap Lake Ontario's forecast calendar-month
mean at the IJC H4 elevation for that month. At each decision, the four-step horizon
reaches the end of the current month. The mean weights each quarter-month by its
number of days and includes levels already observed. H4 specifies levels for the
IJC's adjusted 1900–2008 supplies. Applying them to these flood years is a study choice.
The Pointe-Claire gauge is checked each quarter-month against its Plan 2014 F-limit
tier. The operating cost still penalizes Lake Ontario levels above 75.50 m.
[IJC Order, H4](https://ijc.org/sites/default/files/Docket_68_Order_Sup-RegulationOfLakeOntarioOutlfows-2016-12-08.pdf#page=7) · [Pointe-Claire tiers, Table B4](https://www.ijc.org/sites/default/files/Plan2014_CompendiumReport.pdf#page=30)

The seasonal Ottawa target completed 2017 and stopped on May 9, 2019. For the
hard-limit runs, the April 1 and May 1 storage targets are 1.5 and 3.5 billion m³
(previously 2.5 and 7.5). The other ten monthly targets follow the existing curve.
Both MPCs completed both years with these settings and met both realized stage
criteria. The Ottawa targets were selected using these two years. Check forecasts
and realized levels separately in the output.

Add `--wider-search` and use a fresh output directory to retry rejected
decisions with independent release options at each Ontario forecast lead.
This fallback uses the original issued forecast and the same hard checks.
Add `--early-release-buffer-m 0.15` to try the early-release experiment.
When the rule-curve forecast gets within the buffer of 75.50 m, MPC
prefers the largest feasible first release and uses the original cost
to break ties. The buffer is an alert distance.

```sh
uv run --locked --group ontario python -m reservoir_control.experiments.final_coupled_study \
  --mode development --event-only --recovery peak_protected --hard-flood-checks \
  --output results/loslr/hard_flood_events
```

**PPO.** Train five checkpoints once, or point `training_root` to an
existing directory containing the five saved seed runs and skip the loop.

```sh
training_root=results/loslr/ppo_training
for seed in 123 124 125 126 127; do
  uv run --locked --group ontario python -m reservoir_control.experiments.final_coupled_study \
    --mode train --seed "$seed" --output "$training_root/seed_$seed"
done

uv run --locked --group ontario python -m reservoir_control.experiments.final_coupled_study \
  --mode development --event-only --recovery peak_protected --controller ppo \
  --training-root "$training_root" --output results/loslr/ppo_events
```

Use `--mode reserved` in place of `--mode development --event-only`
for the 18-year evaluation. Each run writes `runs.csv` and
`trajectories.csv`. With a training root, omit `--controller` to evaluate
all four together.
